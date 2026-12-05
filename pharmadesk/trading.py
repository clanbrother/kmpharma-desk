"""Stock, purchases, sales, returns and adjustments. Every function is all-or-nothing."""
from decimal import Decimal

from .core import (
    BusinessError, D, audit, bill_totals, calc_line, eff_disc, f2, fmt_expiry, is_interstate, next_number, parse_expiry,
    r2, today_iso, totals_of,
)
from .db import transaction


def _company(conn):
    return conn.execute("SELECT * FROM company WHERE id=1").fetchone()


def _party(conn, party_id, ptype):
    row = conn.execute("SELECT * FROM parties WHERE id=? AND type=?", (party_id, ptype)).fetchone()
    if not row:
        raise BusinessError("Please choose a customer." if ptype == "C" else "Please choose a supplier.")
    return row


def post_ledger(conn, party_id, date, doc_type, doc_id, doc_no, debit=0, credit=0, narration=""):
    conn.execute(
        "INSERT INTO ledger(party_id,date,doc_type,doc_id,doc_no,debit,credit,narration) VALUES(?,?,?,?,?,?,?,?)",
        (party_id, date, doc_type, doc_id, doc_no, f2(debit), f2(credit), narration),
    )


def stock_move(conn, date, item_id, batch_id, qty_in, qty_out, doc_type, doc_id, doc_no, narration=""):
    conn.execute(
        "INSERT INTO stock_moves(date,item_id,batch_id,qty_in,qty_out,doc_type,doc_id,doc_no,narration) "
        "VALUES(?,?,?,?,?,?,?,?,?)",
        (date, item_id, batch_id, qty_in, qty_out, doc_type, doc_id, doc_no, narration),
    )


# ------------------------------------------------------------ lookups


def scheme_free(buy: int, free: int, qty: int) -> int:
    """Buy 6 get 1 free: qty 20 -> 3 free."""
    if buy and free and qty > 0:
        return (qty // buy) * free
    return 0


def best_scheme(conn, item_id: int, date: str = None):
    """The scheme to apply today: a dated scheme from the scheme master if one is running (best one wins),
    otherwise the plain offer saved on the medicine. Returns (buy, free)."""
    date = date or today_iso()
    rows = conn.execute(
        "SELECT buy, free FROM schemes WHERE item_id=? AND active=1 AND (from_date IS NULL OR from_date='' OR from_date<=?) "
        "AND (to_date IS NULL OR to_date='' OR to_date>=?)", (item_id, date, date)).fetchall()
    if rows:
        b = max(rows, key=lambda r: r["free"] / r["buy"] if r["buy"] else 0)
        return b["buy"], b["free"]
    it = conn.execute("SELECT scheme_buy, scheme_free FROM items WHERE id=?", (item_id,)).fetchone()
    return (it["scheme_buy"], it["scheme_free"]) if it else (0, 0)


def search_items(conn, text: str, on_date: str = None, limit: int = 40):
    """Pop-up list: every item whose name contains all the typed words. Names that start with the
    text come first, then items in stock."""
    on_date = on_date or today_iso()
    words = [w for w in (text or "").replace(",", " ").split() if w]
    if not words:
        return []
    where = " AND ".join(["i.name LIKE ?"] * len(words))
    rows = conn.execute(
        f"""SELECT i.id, i.name, i.pack, i.gst_rate, i.schedule, i.rack, i.scheme_buy, i.scheme_free,
                   i.sale_rate AS item_ptr, i.mrp AS item_mrp, m.name AS mfr,
                   COALESCE((SELECT SUM(b.qty) FROM batches b WHERE b.item_id=i.id AND b.expiry>=?),0) AS stock,
                   (SELECT MIN(b.expiry) FROM batches b WHERE b.item_id=i.id AND b.qty>0 AND b.expiry>=?) AS exp,
                   (SELECT b.sale_rate FROM batches b WHERE b.item_id=i.id AND b.qty>0 AND b.expiry>=?
                       ORDER BY b.expiry, b.id LIMIT 1) AS batch_ptr
            FROM items i LEFT JOIN manufacturers m ON m.id=i.mfr_id
            WHERE i.active=1 AND {where}
            ORDER BY (i.name LIKE ?) DESC, (stock>0) DESC, i.name LIMIT ?""",
        [on_date, on_date, on_date] + [f"%{w}%" for w in words] + [f"{words[0]}%", limit],
    ).fetchall()
    out = []
    for r in rows:
        d = dict(r)
        d["ptr"] = d["batch_ptr"] if d["batch_ptr"] else d["item_ptr"]
        d["offer"] = f"{d['scheme_buy']}+{d['scheme_free']}" if d["scheme_buy"] and d["scheme_free"] else ""
        out.append(d)
    return out


def available_batches(conn, item_id: int, on_date: str = None, include_empty=False, include_expired=False):
    """Batches of one item, nearest expiry first (the one to sell first)."""
    on_date = on_date or today_iso()
    q = "SELECT * FROM batches WHERE item_id=?"
    args = [item_id]
    if not include_empty:
        q += " AND qty>0"
    if not include_expired:
        q += " AND expiry>=?"
        args.append(on_date)
    q += " ORDER BY expiry, id"
    return [dict(r) for r in conn.execute(q, args)]


def last_purchase_rate(conn, item_id: int):
    row = conn.execute(
        "SELECT l.rate FROM purchase_lines l JOIN purchase_bills b ON b.id=l.bill_id "
        "WHERE l.item_id=? AND b.status='ACTIVE' ORDER BY b.date DESC, l.id DESC LIMIT 1", (item_id,)
    ).fetchone()
    if row:
        return row["rate"]
    row = conn.execute("SELECT pur_rate FROM items WHERE id=?", (item_id,)).fetchone()
    return row["pur_rate"] if row and row["pur_rate"] else None


# ------------------------------------------------------------ stock


def _get_or_make_batch(conn, item_id, batch_no, expiry_iso, mrp, pur_rate, sale_rate):
    batch_no = (batch_no or "").strip().upper()
    if not batch_no:
        raise BusinessError("Batch number is required.")
    row = conn.execute("SELECT * FROM batches WHERE item_id=? AND batch_no=?", (item_id, batch_no)).fetchone()
    if row:
        if row["expiry"] != expiry_iso:
            raise BusinessError(
                f"Batch {batch_no} already exists with expiry {fmt_expiry(row['expiry'])}, "
                f"but you entered {fmt_expiry(expiry_iso)}. Check the expiry."
            )
        conn.execute(
            "UPDATE batches SET mrp=?, pur_rate=?, sale_rate=CASE WHEN ?>0 THEN ? ELSE sale_rate END WHERE id=?",
            (f2(mrp), f2(pur_rate), f2(sale_rate), f2(sale_rate), row["id"]),
        )
        return row["id"]
    return conn.execute(
        "INSERT INTO batches(item_id,batch_no,expiry,mrp,pur_rate,sale_rate,qty) VALUES(?,?,?,?,?,?,0)",
        (item_id, batch_no, expiry_iso, f2(mrp), f2(pur_rate), f2(sale_rate)),
    ).lastrowid


def _add_stock(conn, batch_id, qty):
    conn.execute("UPDATE batches SET qty=qty+? WHERE id=?", (qty, batch_id))


def _take_stock(conn, batch_id, qty, what=""):
    row = conn.execute(
        "SELECT b.qty, b.batch_no, i.name FROM batches b JOIN items i ON i.id=b.item_id WHERE b.id=?", (batch_id,)
    ).fetchone()
    if not row:
        raise BusinessError("Batch not found.")
    if row["qty"] < qty:
        raise BusinessError(f"Only {row['qty']} of {row['name']} batch {row['batch_no']} left; you asked for {qty}.")
    conn.execute("UPDATE batches SET qty=qty-? WHERE id=?", (qty, batch_id))


def add_opening_stock(conn, item_id, batch_no, expiry_text, qty, mrp, sale_rate, pur_rate, date):
    qty = int(qty)
    if qty <= 0:
        raise BusinessError("Quantity must be more than zero.")
    exp = parse_expiry(expiry_text)
    with transaction(conn):
        existing = conn.execute("SELECT 1 FROM batches WHERE item_id=? AND batch_no=?",
                                (item_id, (batch_no or "").strip().upper())).fetchone()
        bid = _get_or_make_batch(conn, item_id, batch_no, exp, mrp, pur_rate, sale_rate)
        _add_stock(conn, bid, qty)
        stock_move(conn, date, item_id, bid, qty, 0, "OPEN", 0, "OPENING", "Opening stock")
        audit(conn, "opening_stock", f"item {item_id} batch {batch_no} qty {qty}")
    return bid


def adjust_stock(conn, batch_id: int, delta: int, reason: str, date: str = None):
    """Damage, breakage, count correction (negative) or found stock (positive)."""
    delta = int(delta)
    if delta == 0:
        raise BusinessError("Enter how many to add or remove.")
    if not (reason or "").strip():
        raise BusinessError("Please give a reason.")
    date = date or today_iso()
    with transaction(conn):
        b = conn.execute("SELECT * FROM batches WHERE id=?", (batch_id,)).fetchone()
        if not b:
            raise BusinessError("Batch not found.")
        if delta > 0:
            _add_stock(conn, batch_id, delta)
        else:
            _take_stock(conn, batch_id, -delta)
        stock_move(conn, date, b["item_id"], batch_id, max(delta, 0), max(-delta, 0), "ADJ", 0, "ADJ", reason)
        audit(conn, "stock_adjust", f"batch {batch_id} {delta:+d} {reason}")


# ------------------------------------------------------------ purchase


def create_purchase(conn, supplier_id, bill_no, date, lines, narration="", number=None, ignore_id=None, td_pct=0, cd_pct=0, freight=0):
    """lines: item_id, batch_no, expiry (MM/YY text or ISO), qty, free_qty, rate, mrp, sale_rate, disc_pct, gst_rate"""
    if not lines:
        raise BusinessError("Add at least one item.")
    if not (bill_no or "").strip():
        raise BusinessError("Enter the supplier's bill number.")
    with transaction(conn):
        sup = _party(conn, supplier_id, "S")
        dup = conn.execute(
            "SELECT entry_no FROM purchase_bills WHERE supplier_id=? AND bill_no=? AND status='ACTIVE' AND id<>?",
            (supplier_id, bill_no.strip(), ignore_id or 0)).fetchone()
        if dup:
            raise BusinessError(f"Bill {bill_no} from this supplier is already entered as {dup['entry_no']}.")
        inter = is_interstate(_company(conn)["state_code"], sup["state_code"])
        entry_no = number or next_number(conn, "P", date)
        bid = conn.execute(
            "INSERT INTO purchase_bills(entry_no,bill_no,date,supplier_id,interstate,narration) VALUES(?,?,?,?,?,?)",
            (entry_no, bill_no.strip(), date, supplier_id, int(inter), narration)).lastrowid
        calcs = []
        for ln in lines:
            qty, free = int(ln["qty"]), int(ln.get("free_qty") or 0)
            if qty <= 0:
                raise BusinessError("Quantity must be more than zero.")
            item = conn.execute("SELECT * FROM items WHERE id=?", (ln["item_id"],)).fetchone()
            if not item:
                raise BusinessError("Item not found.")
            exp = ln["expiry"] if len(str(ln["expiry"])) == 10 and "-" in str(ln["expiry"]) else parse_expiry(str(ln["expiry"]))
            if exp < date:
                raise BusinessError(f"{item['name']} batch {ln['batch_no']} is already expired ({fmt_expiry(exp)}).")
            gst = ln.get("gst_rate", item["gst_rate"])
            c = calc_line(qty, ln["rate"], eff_disc(ln.get("disc_pct") or 0, td_pct), gst, inter)
            batch_id = _get_or_make_batch(conn, item["id"], ln["batch_no"], exp, ln.get("mrp") or 0,
                                          ln["rate"], ln.get("sale_rate") or 0)
            _add_stock(conn, batch_id, qty + free)
            conn.execute(
                "INSERT INTO purchase_lines(bill_id,item_id,batch_id,qty,free_qty,rate,mrp,disc_pct,gst_rate,"
                "taxable,cgst,sgst,igst,amount) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (bid, item["id"], batch_id, qty, free, f2(ln["rate"]), f2(ln.get("mrp") or 0),
                 f2(ln.get("disc_pct") or 0), float(gst), f2(c["taxable"]), f2(c["cgst"]), f2(c["sgst"]),
                 f2(c["igst"]), f2(c["amount"])))
            stock_move(conn, date, item["id"], batch_id, qty + free, 0, "PB", bid, entry_no)
            conn.execute("UPDATE items SET pur_rate=?, mrp=CASE WHEN ?>0 THEN ? ELSE mrp END, "
                         "sale_rate=CASE WHEN ?>0 THEN ? ELSE sale_rate END WHERE id=?",
                         (f2(ln["rate"]), f2(ln.get("mrp") or 0), f2(ln.get("mrp") or 0),
                          f2(ln.get("sale_rate") or 0), f2(ln.get("sale_rate") or 0), item["id"]))
            calcs.append(c)
        t = bill_totals(calcs, cd_pct, freight)
        conn.execute(
            "UPDATE purchase_bills SET taxable=?,cgst=?,sgst=?,igst=?,round_off=?,total=?,td_pct=?,cd_pct=?,cd_amt=?,freight=? WHERE id=?",
            (f2(t["taxable"]), f2(t["cgst"]), f2(t["sgst"]), f2(t["igst"]), f2(t["round_off"]), f2(t["total"]),
             f2(td_pct or 0), f2(cd_pct or 0), f2(t["cd_amt"]), f2(t["freight"]), bid))
        post_ledger(conn, supplier_id, date, "PB", bid, entry_no, credit=t["total"], narration=f"Bill {bill_no}")
        audit(conn, "purchase", f"{entry_no} total {t['total']}")
    return bid


def preview_totals(lines, interstate=False, td_pct=0, cd_pct=0, freight=0, tcs_pct=0):
    """Totals for the on-screen summary (lines: qty, rate, disc_pct, gst_rate)."""
    return bill_totals([calc_line(l["qty"], l["rate"], eff_disc(l.get("disc_pct") or 0, td_pct), l["gst_rate"], interstate) for l in lines], cd_pct, freight, tcs_pct)


def cancel_purchase(conn, bill_id: int, reason: str = ""):
    with transaction(conn):
        b = conn.execute("SELECT * FROM purchase_bills WHERE id=?", (bill_id,)).fetchone()
        if not b or b["status"] != "ACTIVE":
            raise BusinessError("This purchase is not active.")
        today = today_iso()
        for l in conn.execute("SELECT * FROM purchase_lines WHERE bill_id=?", (bill_id,)).fetchall():
            _take_stock(conn, l["batch_id"], l["qty"] + l["free_qty"])
            stock_move(conn, today, l["item_id"], l["batch_id"], 0, l["qty"] + l["free_qty"], "PB-CANCEL", bill_id, b["entry_no"])
        conn.execute("DELETE FROM ledger WHERE doc_type='PB' AND doc_id=?", (bill_id,))
        conn.execute("DELETE FROM alloc WHERE doc_type='PB' AND doc_id=?", (bill_id,))
        conn.execute("UPDATE purchase_bills SET status='CANCELLED', cancel_reason=? WHERE id=?", (reason, bill_id))
        audit(conn, "purchase_cancel", f"{b['entry_no']} {reason}")


# ------------------------------------------------------------ sales


def credit_check(conn, customer_id: int, new_amount) -> dict:
    from .accounts import party_balance
    p = conn.execute("SELECT credit_limit FROM parties WHERE id=?", (customer_id,)).fetchone()
    bal = party_balance(conn, customer_id)
    limit = p["credit_limit"] or 0
    after = float(r2(D(bal) + D(new_amount)))
    return {"balance": bal, "limit": limit, "after": after, "exceeded": bool(limit and after > limit)}


def create_sale(conn, customer_id, date, lines, salesman_id=None, pay_mode="CREDIT", narration="", number=None, td_pct=0, cd_pct=0, freight=0, tcs_pct=0):
    """lines: item_id, batch_id, qty, free_qty, rate, mrp, disc_pct, gst_rate (optional)"""
    if not lines:
        raise BusinessError("Add at least one item.")
    with transaction(conn):
        cust = _party(conn, customer_id, "C")
        inter = is_interstate(_company(conn)["state_code"], cust["state_code"])
        inv_no = number or next_number(conn, "S", date)
        inv_id = conn.execute(
            "INSERT INTO sales_invoices(inv_no,date,customer_id,salesman_id,pay_mode,interstate,narration) "
            "VALUES(?,?,?,?,?,?,?)",
            (inv_no, date, customer_id, salesman_id or cust["salesman_id"], pay_mode, int(inter), narration)).lastrowid
        calcs = []
        for ln in lines:
            qty, free = int(ln["qty"]), int(ln.get("free_qty") or 0)
            if qty <= 0 or free < 0:
                raise BusinessError("Quantity must be more than zero, and free quantity cannot be negative.")
            b = conn.execute(
                "SELECT b.*, i.name, i.gst_rate AS item_gst FROM batches b JOIN items i ON i.id=b.item_id WHERE b.id=?",
                (ln["batch_id"],)).fetchone()
            if not b:
                raise BusinessError("Batch not found.")
            if b["expiry"] < date:
                raise BusinessError(f"{b['name']} batch {b['batch_no']} expired on {fmt_expiry(b['expiry'])} and cannot be sold.")
            _take_stock(conn, b["id"], qty + free)
            gst = ln.get("gst_rate", b["item_gst"])
            rate = ln.get("rate") if ln.get("rate") not in (None, "") else b["sale_rate"]
            c = calc_line(qty, rate, eff_disc(ln.get("disc_pct") or 0, td_pct), gst, inter)
            conn.execute(
                "INSERT INTO sales_lines(invoice_id,item_id,batch_id,qty,free_qty,rate,mrp,disc_pct,gst_rate,"
                "taxable,cgst,sgst,igst,amount) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (inv_id, b["item_id"], b["id"], qty, free, f2(rate), f2(ln.get("mrp") or b["mrp"]),
                 f2(ln.get("disc_pct") or 0), float(gst), f2(c["taxable"]), f2(c["cgst"]), f2(c["sgst"]),
                 f2(c["igst"]), f2(c["amount"])))
            stock_move(conn, date, b["item_id"], b["id"], 0, qty + free, "SI", inv_id, inv_no)
            calcs.append(c)
        t = bill_totals(calcs, cd_pct, freight, tcs_pct)
        conn.execute(
            "UPDATE sales_invoices SET taxable=?,cgst=?,sgst=?,igst=?,round_off=?,total=?,td_pct=?,cd_pct=?,cd_amt=?,freight=?,tcs_pct=?,tcs_amt=? WHERE id=?",
            (f2(t["taxable"]), f2(t["cgst"]), f2(t["sgst"]), f2(t["igst"]), f2(t["round_off"]), f2(t["total"]),
             f2(td_pct or 0), f2(cd_pct or 0), f2(t["cd_amt"]), f2(t["freight"]), f2(tcs_pct or 0), f2(t["tcs_amt"]), inv_id))
        post_ledger(conn, customer_id, date, "SI", inv_id, inv_no, debit=t["total"], narration=narration)
        if pay_mode != "CREDIT":
            from .accounts import save_receipt
            save_receipt(conn, customer_id, date, t["total"], pay_mode, "", f"Against {inv_no}",
                         allocations=[("SI", inv_id, t["total"])], auto_invoice_id=inv_id)
        audit(conn, "sale", f"{inv_no} total {t['total']}")
    return inv_id


def cancel_sale(conn, inv_id: int, reason: str = ""):
    with transaction(conn):
        inv = conn.execute("SELECT * FROM sales_invoices WHERE id=?", (inv_id,)).fetchone()
        if not inv or inv["status"] != "ACTIVE":
            raise BusinessError("This invoice is not active.")
        today = today_iso()
        for l in conn.execute("SELECT * FROM sales_lines WHERE invoice_id=?", (inv_id,)).fetchall():
            _add_stock(conn, l["batch_id"], l["qty"] + l["free_qty"])
            stock_move(conn, today, l["item_id"], l["batch_id"], l["qty"] + l["free_qty"], 0, "SI-CANCEL", inv_id, inv["inv_no"])
        for r in conn.execute("SELECT id FROM receipts WHERE auto_invoice_id=?", (inv_id,)).fetchall():
            conn.execute("DELETE FROM alloc WHERE receipt_id=?", (r["id"],))
            conn.execute("DELETE FROM ledger WHERE doc_type IN ('RC','PY') AND doc_id=?", (r["id"],))
            conn.execute("UPDATE receipts SET status='CANCELLED' WHERE id=?", (r["id"],))
        conn.execute("DELETE FROM ledger WHERE doc_type='SI' AND doc_id=?", (inv_id,))
        conn.execute("DELETE FROM alloc WHERE doc_type='SI' AND doc_id=?", (inv_id,))
        conn.execute("UPDATE sales_invoices SET status='CANCELLED', cancel_reason=? WHERE id=?", (reason, inv_id))
        audit(conn, "sale_cancel", f"{inv['inv_no']} {reason}")


# ------------------------------------------------------------ returns


def create_return(conn, kind: str, party_id, date, lines, reason="", restock=True, number=None):
    """kind SR = customer returns goods to us; PR = we return goods to a supplier.
    lines: item_id, batch_id, qty, rate, disc_pct, gst_rate (optional)"""
    if kind not in ("SR", "PR"):
        raise BusinessError("Unknown return type.")
    if not lines:
        raise BusinessError("Add at least one item.")
    with transaction(conn):
        party = _party(conn, party_id, "C" if kind == "SR" else "S")
        inter = is_interstate(_company(conn)["state_code"], party["state_code"])
        doc_no = number or next_number(conn, kind, date)
        rid = conn.execute(
            "INSERT INTO returns(kind,doc_no,date,party_id,interstate,restock,reason) VALUES(?,?,?,?,?,?,?)",
            (kind, doc_no, date, party_id, int(inter), int(bool(restock)), reason)).lastrowid
        calcs = []
        for ln in lines:
            qty = int(ln["qty"])
            if qty <= 0:
                raise BusinessError("Quantity must be more than zero.")
            b = conn.execute(
                "SELECT b.*, i.name, i.gst_rate AS item_gst FROM batches b JOIN items i ON i.id=b.item_id WHERE b.id=?",
                (ln["batch_id"],)).fetchone()
            if not b:
                raise BusinessError("Batch not found.")
            gst = ln.get("gst_rate", b["item_gst"])
            c = calc_line(qty, ln["rate"], ln.get("disc_pct") or 0, gst, inter)
            conn.execute(
                "INSERT INTO return_lines(return_id,item_id,batch_id,qty,rate,disc_pct,gst_rate,taxable,cgst,sgst,igst,amount,mrp) "
                "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (rid, b["item_id"], b["id"], qty, f2(ln["rate"]), f2(ln.get("disc_pct") or 0), float(gst),
                 f2(c["taxable"]), f2(c["cgst"]), f2(c["sgst"]), f2(c["igst"]), f2(c["amount"]), f2(ln.get("mrp") or b["mrp"] or 0)))
            if kind == "SR" and restock:
                if b["expiry"] < date:
                    raise BusinessError(f"{b['name']} batch {b['batch_no']} is expired. Untick 'put back in stock'.")
                _add_stock(conn, b["id"], qty)
                stock_move(conn, date, b["item_id"], b["id"], qty, 0, "SR", rid, doc_no)
            elif kind == "PR":
                _take_stock(conn, b["id"], qty)
                stock_move(conn, date, b["item_id"], b["id"], 0, qty, "PR", rid, doc_no)
            calcs.append(c)
        t = totals_of(calcs)
        conn.execute(
            "UPDATE returns SET taxable=?,cgst=?,sgst=?,igst=?,round_off=?,total=? WHERE id=?",
            (f2(t["taxable"]), f2(t["cgst"]), f2(t["sgst"]), f2(t["igst"]), f2(t["round_off"]), f2(t["total"]), rid))
        if kind == "SR":
            post_ledger(conn, party_id, date, "SR", rid, doc_no, credit=t["total"], narration=reason)
        else:
            post_ledger(conn, party_id, date, "PR", rid, doc_no, debit=t["total"], narration=reason)
        audit(conn, "return_" + kind.lower(), f"{doc_no} total {t['total']}")
    return rid


def cancel_return(conn, return_id: int):
    with transaction(conn):
        r = conn.execute("SELECT * FROM returns WHERE id=?", (return_id,)).fetchone()
        if not r or r["status"] != "ACTIVE":
            raise BusinessError("This return is not active.")
        today = today_iso()
        for l in conn.execute("SELECT * FROM return_lines WHERE return_id=?", (return_id,)).fetchall():
            if r["kind"] == "SR" and r["restock"]:
                _take_stock(conn, l["batch_id"], l["qty"])
                stock_move(conn, today, l["item_id"], l["batch_id"], 0, l["qty"], "SR-CANCEL", return_id, r["doc_no"])
            elif r["kind"] == "PR":
                _add_stock(conn, l["batch_id"], l["qty"])
                stock_move(conn, today, l["item_id"], l["batch_id"], l["qty"], 0, "PR-CANCEL", return_id, r["doc_no"])
        conn.execute("DELETE FROM ledger WHERE doc_type=? AND doc_id=?", (r["kind"], return_id))
        conn.execute("UPDATE returns SET status='CANCELLED' WHERE id=?", (return_id,))
        audit(conn, "return_cancel", r["doc_no"])


def get_invoice(conn, inv_id: int) -> dict:
    inv = conn.execute(
        "SELECT s.*, p.name AS cust_name, p.address AS cust_address, p.city AS cust_city, p.area AS cust_area, p.email AS cust_email, p.gstin AS cust_gstin, "
        "p.state_code AS cust_state, p.dl_no AS cust_dl, p.phone AS cust_phone, sm.name AS salesman "
        "FROM sales_invoices s JOIN parties p ON p.id=s.customer_id LEFT JOIN salesmen sm ON sm.id=s.salesman_id "
        "WHERE s.id=?", (inv_id,)).fetchone()
    if not inv:
        raise BusinessError("Invoice not found.")
    lines = conn.execute(
        "SELECT l.*, i.name AS item, i.pack, i.hsn, b.batch_no, b.expiry FROM sales_lines l "
        "JOIN items i ON i.id=l.item_id JOIN batches b ON b.id=l.batch_id WHERE l.invoice_id=? ORDER BY l.id",
        (inv_id,)).fetchall()
    d = dict(inv)
    d["lines"] = [dict(x) for x in lines]
    return d


def get_purchase(conn, bill_id: int) -> dict:
    b = conn.execute("SELECT b.*, p.name AS party_name FROM purchase_bills b JOIN parties p ON p.id=b.supplier_id WHERE b.id=?", (bill_id,)).fetchone()
    if not b:
        raise BusinessError("Purchase not found.")
    d = dict(b)
    d["lines"] = [dict(x) for x in conn.execute(
        "SELECT l.*, i.name AS item, i.pack, bt.batch_no, bt.expiry, bt.sale_rate FROM purchase_lines l JOIN items i ON i.id=l.item_id "
        "JOIN batches bt ON bt.id=l.batch_id WHERE l.bill_id=? ORDER BY l.id", (bill_id,))]
    return d


def get_return(conn, return_id: int) -> dict:
    r = conn.execute("SELECT r.*, p.name AS party_name FROM returns r JOIN parties p ON p.id=r.party_id WHERE r.id=?", (return_id,)).fetchone()
    if not r:
        raise BusinessError("Return not found.")
    d = dict(r)
    d["lines"] = [dict(x) for x in conn.execute(
        "SELECT l.*, i.name AS item, bt.batch_no, bt.expiry FROM return_lines l JOIN items i ON i.id=l.item_id "
        "JOIN batches bt ON bt.id=l.batch_id WHERE l.return_id=? ORDER BY l.id", (return_id,))]
    return d


# ------------------------------------------------------------ editing saved documents


def _editable(conn, table, doc_id, label):
    r = conn.execute(f"SELECT * FROM {table} WHERE id=?", (doc_id,)).fetchone()
    if not r:
        raise BusinessError(f"{label} not found.")
    if r["status"] != "ACTIVE":
        raise BusinessError(f"This {label.lower()} is cancelled and cannot be edited.")
    if r["historical"]:
        raise BusinessError(f"This {label.lower()} was imported from Shakthi and is view-only. "
                            "Make a correction with a return or a new entry instead.")
    return r


def edit_sale(conn, inv_id, customer_id, date, lines, salesman_id=None, pay_mode="CREDIT", narration="", td_pct=0, cd_pct=0, freight=0, tcs_pct=0):
    """Replace a saved invoice: old one is cancelled (stock restored), a new one is saved under the SAME number."""
    with transaction(conn):
        old = _editable(conn, "sales_invoices", inv_id, "Invoice")
        cancel_sale(conn, inv_id, "Edited")
        conn.execute("UPDATE sales_invoices SET inv_no=? WHERE id=?", (f"{old['inv_no']}~edited{inv_id}", inv_id))
        new_id = create_sale(conn, customer_id, date, lines, salesman_id, pay_mode, narration, number=old["inv_no"], td_pct=td_pct, cd_pct=cd_pct, freight=freight, tcs_pct=tcs_pct)
        audit(conn, "sale_edit", old["inv_no"])
    return new_id


def edit_purchase(conn, bill_id, supplier_id, bill_no, date, lines, narration="", td_pct=0, cd_pct=0, freight=0):
    with transaction(conn):
        old = _editable(conn, "purchase_bills", bill_id, "Purchase")
        batch_ids = [r[0] for r in conn.execute("SELECT DISTINCT batch_id FROM purchase_lines WHERE bill_id=?", (bill_id,))]
        pad = 10 ** 7   # stock may dip while the old lines come out and the new ones go in; settle up at the end
        for b in batch_ids:
            _add_stock(conn, b, pad)
        cancel_purchase(conn, bill_id, "Edited")
        conn.execute("UPDATE purchase_bills SET entry_no=? WHERE id=?", (f"{old['entry_no']}~edited{bill_id}", bill_id))
        new_id = create_purchase(conn, supplier_id, bill_no, date, lines, narration, number=old["entry_no"], ignore_id=bill_id, td_pct=td_pct, cd_pct=cd_pct, freight=freight)
        for b in batch_ids:
            row = conn.execute("SELECT b.qty, b.batch_no, i.name FROM batches b JOIN items i ON i.id=b.item_id WHERE b.id=?", (b,)).fetchone()
            if row["qty"] < pad:
                raise BusinessError(f"Some of {row['name']} (batch {row['batch_no']}) has already been sold, so this purchase cannot be "
                                    f"reduced that far (short by {pad - row['qty']}). Keep at least the quantity already sold.")
            _take_stock(conn, b, pad)
        audit(conn, "purchase_edit", old["entry_no"])
    return new_id


def edit_return(conn, return_id, party_id, date, lines, reason="", restock=True):
    with transaction(conn):
        old = _editable(conn, "returns", return_id, "Return")
        cancel_return(conn, return_id)
        conn.execute("UPDATE returns SET doc_no=? WHERE id=?", (f"{old['doc_no']}~edited{return_id}", return_id))
        new_id = create_return(conn, old["kind"], party_id, date, lines, reason, restock, number=old["doc_no"])
        audit(conn, "return_edit", old["doc_no"])
    return new_id
