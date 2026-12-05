"""Sales orders (SO), purchase orders (PO), delivery challans (DC) and pro-forma invoices (PF).

SO, PO and PF do not touch stock or accounts – they are promises that turn into a bill later.
A delivery challan sends goods out now (stock goes down) and is billed later; converting it to an
invoice puts the stock back and lets the invoice take it again, all in one step."""
from . import trading
from .core import BusinessError, audit, calc_line, f2, is_interstate, next_number, totals_of
from .db import transaction

KINDS = {"SO": "Sales order", "PO": "Purchase order", "DC": "Delivery challan", "PF": "Pro-forma invoice"}


def _party_type(kind):
    return "S" if kind == "PO" else "C"


def create_order(conn, kind, party_id, date, lines, narration=""):
    """lines: item_id, qty, free_qty, rate, disc_pct, gst_rate, batch_id (batch_id required for a delivery challan)."""
    if kind not in KINDS:
        raise BusinessError("Unknown document type.")
    if not lines:
        raise BusinessError("Add at least one item.")
    with transaction(conn):
        party = trading._party(conn, party_id, _party_type(kind))
        inter = is_interstate(trading._company(conn)["state_code"], party["state_code"])
        doc_no = next_number(conn, kind, date)
        oid = conn.execute("INSERT INTO orders(kind,doc_no,date,party_id,narration,interstate) VALUES(?,?,?,?,?,?)",
                           (kind, doc_no, date, party_id, narration, int(inter))).lastrowid
        calcs = []
        for ln in lines:
            qty, free = int(ln["qty"]), int(ln.get("free_qty") or 0)
            if qty <= 0:
                raise BusinessError("Quantity must be more than zero.")
            item = conn.execute("SELECT * FROM items WHERE id=?", (ln["item_id"],)).fetchone()
            if not item:
                raise BusinessError("Item not found.")
            gst = ln.get("gst_rate", item["gst_rate"])
            c = calc_line(qty, ln.get("rate") or 0, ln.get("disc_pct") or 0, gst, inter)
            batch_id = ln.get("batch_id")
            if kind == "DC":
                if not batch_id:
                    raise BusinessError("Choose the batch for each item on a delivery challan.")
                b = conn.execute("SELECT * FROM batches WHERE id=?", (batch_id,)).fetchone()
                if b["expiry"] < date:
                    raise BusinessError(f"{item['name']} batch {b['batch_no']} is expired and cannot be sent out.")
                trading._take_stock(conn, batch_id, qty + free)
                trading.stock_move(conn, date, item["id"], batch_id, 0, qty + free, "DC", oid, doc_no)
            conn.execute(
                "INSERT INTO order_lines(order_id,item_id,batch_id,qty,free_qty,rate,disc_pct,gst_rate,taxable,cgst,sgst,igst,amount) "
                "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (oid, item["id"], batch_id, qty, free, f2(ln.get("rate") or 0), f2(ln.get("disc_pct") or 0), float(gst),
                 f2(c["taxable"]), f2(c["cgst"]), f2(c["sgst"]), f2(c["igst"]), f2(c["amount"])))
            calcs.append(c)
        t = totals_of(calcs)
        conn.execute("UPDATE orders SET taxable=?,cgst=?,sgst=?,igst=?,round_off=?,total=? WHERE id=?",
                     (f2(t["taxable"]), f2(t["cgst"]), f2(t["sgst"]), f2(t["igst"]), f2(t["round_off"]), f2(t["total"]), oid))
        audit(conn, "order_" + kind.lower(), f"{doc_no} total {t['total']}")
    return oid


def get_order(conn, order_id):
    o = conn.execute("SELECT o.*, p.name AS party_name FROM orders o JOIN parties p ON p.id=o.party_id WHERE o.id=?", (order_id,)).fetchone()
    if not o:
        raise BusinessError("Document not found.")
    d = dict(o)
    d["lines"] = [dict(x) for x in conn.execute(
        "SELECT l.*, i.name AS item, i.pack, b.batch_no, b.expiry FROM order_lines l JOIN items i ON i.id=l.item_id "
        "LEFT JOIN batches b ON b.id=l.batch_id WHERE l.order_id=? ORDER BY l.id", (order_id,))]
    return d


def list_orders(conn, kind, d1, d2, text="", status=None):
    q = ("SELECT o.id, o.date, o.doc_no, p.name, o.total, o.status, COALESCE(o.converted_to,'') FROM orders o JOIN parties p ON p.id=o.party_id "
         "WHERE o.kind=? AND o.date BETWEEN ? AND ? AND (o.doc_no LIKE ? OR p.name LIKE ?)")
    a = [kind, d1, d2, f"%{text}%", f"%{text}%"]
    if status:
        q += " AND o.status=?"; a.append(status)
    return conn.execute(q + " ORDER BY o.date DESC, o.id DESC LIMIT 1500", a).fetchall()


def _release_dc(conn, o):
    from .core import today_iso
    for l in conn.execute("SELECT * FROM order_lines WHERE order_id=?", (o["id"],)).fetchall():
        trading._add_stock(conn, l["batch_id"], l["qty"] + l["free_qty"])
        trading.stock_move(conn, today_iso(), l["item_id"], l["batch_id"], l["qty"] + l["free_qty"], 0, "DC-CANCEL", o["id"], o["doc_no"])


def cancel_order(conn, order_id):
    with transaction(conn):
        o = conn.execute("SELECT * FROM orders WHERE id=?", (order_id,)).fetchone()
        if not o or o["status"] != "OPEN":
            raise BusinessError("Only an open document can be cancelled.")
        if o["kind"] == "DC":
            _release_dc(conn, o)
        conn.execute("UPDATE orders SET status='CANCELLED' WHERE id=?", (order_id,))
        audit(conn, "order_cancel", o["doc_no"])


def close_order(conn, order_id, billed_as):
    """Mark an order as fulfilled by bill `billed_as`."""
    conn.execute("UPDATE orders SET status='CLOSED', converted_to=? WHERE id=? AND status='OPEN'", (billed_as, order_id))


def challan_to_sale(conn, order_id, customer_id, date, lines, salesman_id=None, pay_mode="CREDIT", narration="", td_pct=0, cd_pct=0, freight=0, tcs_pct=0):
    """Bill a delivery challan: its stock goes back, the invoice takes it again, the challan closes."""
    with transaction(conn):
        o = conn.execute("SELECT * FROM orders WHERE id=? AND kind='DC'", (order_id,)).fetchone()
        if not o or o["status"] != "OPEN":
            raise BusinessError("This challan is not open.")
        _release_dc(conn, o)
        inv_id = trading.create_sale(conn, customer_id, date, lines, salesman_id, pay_mode, narration, None, td_pct, cd_pct, freight, tcs_pct)
        inv_no = conn.execute("SELECT inv_no FROM sales_invoices WHERE id=?", (inv_id,)).fetchone()[0]
        close_order(conn, order_id, inv_no)
    return inv_id
