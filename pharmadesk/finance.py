"""Banks, cash book, bank book, expenses, cheque returns, day book, profit & loss, deposit / NEFT slips."""
from decimal import Decimal

from .core import BusinessError, D, audit, f2, fmt_date, indian, next_number, r2, today_iso
from .db import transaction

CASH = "CASH"


# ------------------------------------------------------------ banks

def list_banks(conn, active_only=True):
    q = "SELECT * FROM banks" + (" WHERE active=1" if active_only else "") + " ORDER BY name"
    return [dict(r) for r in conn.execute(q)]


def save_bank(conn, d: dict) -> int:
    name = (d.get("name") or "").strip()
    if not name:
        raise BusinessError("Enter the bank name.")
    vals = (name, d.get("branch") or "", d.get("account_no") or "", d.get("ifsc") or "", f2(d.get("opening") or 0), int(bool(d.get("active", 1))))
    with transaction(conn):
        if d.get("id"):
            conn.execute("UPDATE banks SET name=?,branch=?,account_no=?,ifsc=?,opening=?,active=? WHERE id=?", vals + (d["id"],))
            return d["id"]
        if conn.execute("SELECT 1 FROM banks WHERE name=?", (name,)).fetchone():
            raise BusinessError("A bank with this name already exists.")
        return conn.execute("INSERT INTO banks(name,branch,account_no,ifsc,opening,active) VALUES(?,?,?,?,?,?)", vals).lastrowid


def cash_opening(conn) -> float:
    r = conn.execute("SELECT value FROM settings WHERE key='cash_opening'").fetchone()
    return float(r["value"]) if r and r["value"] not in (None, "") else 0.0


def set_cash_opening(conn, amount):
    conn.execute("INSERT INTO settings(key,value) VALUES('cash_opening',?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (str(f2(amount)),))


# ------------------------------------------------------------ vouchers (expenses, other income, cash <-> bank)

def _acc_ok(conn, acc):
    if acc == CASH:
        return
    if not acc or not str(acc).startswith("BANK:") or not conn.execute("SELECT 1 FROM banks WHERE id=?", (int(str(acc)[5:]),)).fetchone():
        raise BusinessError("Choose Cash or one of your banks.")


def add_voucher(conn, kind, date, amount, head="", from_acc=None, to_acc=None, narration=""):
    """EXP: money paid out for an expense head. INC: other money received. CONTRA: cash <-> bank (deposit / withdrawal)."""
    amount = f2(amount)
    if amount <= 0:
        raise BusinessError("Amount must be more than zero.")
    if kind == "EXP":
        if not head.strip():
            raise BusinessError("Enter what the expense is for (e.g. Rent, Salary, Freight).")
        _acc_ok(conn, from_acc); to_acc = None
    elif kind == "INC":
        if not head.strip():
            raise BusinessError("Enter what the income is for (e.g. Interest, Discount received).")
        _acc_ok(conn, to_acc); from_acc = None
    elif kind == "CONTRA":
        _acc_ok(conn, from_acc); _acc_ok(conn, to_acc)
        if from_acc == to_acc:
            raise BusinessError("From and To cannot be the same.")
        head = head or "Cash / bank transfer"
    else:
        raise BusinessError("Unknown voucher type.")
    with transaction(conn):
        no = next_number(conn, "V", date)
        vid = conn.execute("INSERT INTO vouchers(doc_no,date,kind,head,from_acc,to_acc,amount,narration) VALUES(?,?,?,?,?,?,?,?)",
                           (no, date, kind, head.strip(), from_acc, to_acc, amount, narration)).lastrowid
        audit(conn, "voucher", f"{no} {kind} {amount}")
    return vid


def cancel_voucher(conn, vid):
    with transaction(conn):
        v = conn.execute("SELECT * FROM vouchers WHERE id=?", (vid,)).fetchone()
        if not v or v["status"] != "ACTIVE":
            raise BusinessError("This voucher is not active.")
        conn.execute("UPDATE vouchers SET status='CANCELLED' WHERE id=?", (vid,))
        audit(conn, "voucher_cancel", v["doc_no"])


def list_vouchers(conn, d1, d2, kind=None):
    q, a = "SELECT * FROM vouchers WHERE date BETWEEN ? AND ?", [d1, d2]
    if kind:
        q += " AND kind=?"; a.append(kind)
    return [dict(r) for r in conn.execute(q + " ORDER BY date, id", a)]


def acc_name(conn, acc):
    if acc == CASH:
        return "Cash"
    if acc and str(acc).startswith("BANK:"):
        r = conn.execute("SELECT name FROM banks WHERE id=?", (int(str(acc)[5:]),)).fetchone()
        return r["name"] if r else "Bank"
    return ""


# ------------------------------------------------------------ cash book / bank book

def _is_cash_mode(mode):
    return (mode or "").strip().upper() in ("CASH", "")


def _receipt_acc(r):
    if _is_cash_mode(r["mode"]):
        return CASH
    return f"BANK:{r['bank_id']}" if r["bank_id"] else "BANK:0"


def _match(acc_filter, acc):
    """acc_filter: 'CASH', 'BANK' (every bank and unassigned), or 'BANK:<id>'."""
    if acc_filter == "BANK":
        return acc.startswith("BANK")
    return acc == acc_filter


def _entries(conn, acc_filter):
    """Every money movement for the account as (date, sort, ref, particulars, money_in, money_out)."""
    out = []
    for r in conn.execute("SELECT r.*, p.name AS party FROM receipts r JOIN parties p ON p.id=r.party_id WHERE r.status IN ('ACTIVE','RETURNED')"):
        if not _match(acc_filter, _receipt_acc(r)):
            continue
        what = f"{r['party']}" + (f"  ({r['mode']} {r['ref']})" if not _is_cash_mode(r["mode"]) and r["ref"] else f"  ({r['mode']})")
        a, b = (r["amount"], 0) if r["kind"] == "RC" else (0, r["amount"])
        out.append((r["date"], 1, r["doc_no"], what, a, b))
        if r["status"] == "RETURNED" and r["returned_on"]:
            out.append((r["returned_on"], 2, r["doc_no"], f"Cheque returned – {r['party']}", 0, r["amount"]))
    for v in conn.execute("SELECT * FROM vouchers WHERE status='ACTIVE'"):
        a = b = 0
        if v["kind"] == "EXP" and _match(acc_filter, v["from_acc"] or ""):
            b = v["amount"]
        elif v["kind"] == "INC" and _match(acc_filter, v["to_acc"] or ""):
            a = v["amount"]
        elif v["kind"] == "CONTRA":
            if _match(acc_filter, v["from_acc"] or ""):
                b = v["amount"]
            if _match(acc_filter, v["to_acc"] or ""):
                a = v["amount"]
            if a and b:    # both sides are inside the same filter (e.g. bank to bank) - net zero
                a = b = 0
        if a or b:
            out.append((v["date"], 3, v["doc_no"], v["head"] + (f" – {v['narration']}" if v["narration"] else ""), a, b))
    return out


def book_opening(conn, acc_filter):
    if acc_filter == CASH:
        return cash_opening(conn)
    if acc_filter == "BANK":
        return float(sum(b["opening"] for b in list_banks(conn, False)))
    r = conn.execute("SELECT opening FROM banks WHERE id=?", (int(acc_filter[5:]),)).fetchone()
    return float(r["opening"]) if r else 0.0


def cash_book(conn, d1, d2, acc_filter=CASH):
    """-> (opening, rows [date, ref, particulars, in, out, balance], closing)"""
    ents = sorted(_entries(conn, acc_filter), key=lambda e: (e[0], e[1]))
    bal = D(book_opening(conn, acc_filter))
    for e in ents:
        if e[0] < d1:
            bal += D(e[4]) - D(e[5])
    opening = float(r2(bal))
    rows = []
    for e in ents:
        if d1 <= e[0] <= d2:
            bal += D(e[4]) - D(e[5])
            rows.append([fmt_date(e[0]), e[2], e[3], e[4] or "", e[5] or "", float(r2(bal))])
    return opening, rows, float(r2(bal))


# ------------------------------------------------------------ cheque return

def return_cheque(conn, receipt_id, date, charge=0, note=""):
    """A customer's cheque bounced: the money comes off the books, the bills it settled are pending again,
    and an optional bank charge is added to what the customer owes."""
    from .accounts import add_opening_bill
    with transaction(conn):
        r = conn.execute("SELECT * FROM receipts WHERE id=?", (receipt_id,)).fetchone()
        if not r or r["status"] != "ACTIVE":
            raise BusinessError("This receipt is not active.")
        if r["kind"] != "RC":
            raise BusinessError("Only a receipt from a customer can be marked as a returned cheque.")
        if _is_cash_mode(r["mode"]):
            raise BusinessError("Cash cannot bounce. Use Cancel on the receipt if it was a mistake.")
        if date < r["date"]:
            raise BusinessError("Return date cannot be before the receipt date.")
        conn.execute("DELETE FROM alloc WHERE receipt_id=?", (receipt_id,))
        conn.execute("INSERT INTO ledger(party_id,date,doc_type,doc_id,doc_no,debit,credit,narration) VALUES(?,?,?,?,?,?,?,?)",
                     (r["party_id"], date, "CR", receipt_id, r["doc_no"], r["amount"], 0, note or "Cheque returned"))
        conn.execute("UPDATE receipts SET status='RETURNED', returned_on=? WHERE id=?", (date, receipt_id))
        if f2(charge) > 0:
            add_opening_bill(conn, r["party_id"], f"CHQ-RET {r['doc_no']}", date, charge)
        audit(conn, "cheque_return", f"{r['doc_no']} {r['amount']} charge {charge}")


def bank_receipts(conn, d1, d2):
    """Cheque / bank receipts that can be marked as returned."""
    return [dict(r) for r in conn.execute(
        "SELECT r.*, p.name AS party FROM receipts r JOIN parties p ON p.id=r.party_id "
        "WHERE r.kind='RC' AND r.status IN ('ACTIVE','RETURNED') AND UPPER(COALESCE(r.mode,'')) NOT IN ('CASH','') "
        "AND r.date BETWEEN ? AND ? ORDER BY r.date DESC, r.id DESC", (d1, d2))]


# ------------------------------------------------------------ day book / profit & loss

def day_book(conn, d1, d2):
    cols = ["Date", "Type", "No", "Particulars", "Amount"]
    rows = []
    for r in conn.execute("SELECT s.date, s.inv_no, p.name, s.total FROM sales_invoices s JOIN parties p ON p.id=s.customer_id "
                          "WHERE s.status='ACTIVE' AND s.inv_no NOT LIKE '%~edited%' AND s.date BETWEEN ? AND ?", (d1, d2)):
        rows.append((r[0], 1, "Sale", r[1], r[2], r[3]))
    for r in conn.execute("SELECT b.date, b.entry_no, p.name, b.total FROM purchase_bills b JOIN parties p ON p.id=b.supplier_id "
                          "WHERE b.status='ACTIVE' AND b.entry_no NOT LIKE '%~edited%' AND b.date BETWEEN ? AND ?", (d1, d2)):
        rows.append((r[0], 2, "Purchase", r[1], r[2], r[3]))
    for r in conn.execute("SELECT x.date, x.kind, x.doc_no, p.name, x.total FROM returns x JOIN parties p ON p.id=x.party_id "
                          "WHERE x.status='ACTIVE' AND x.doc_no NOT LIKE '%~edited%' AND x.date BETWEEN ? AND ?", (d1, d2)):
        rows.append((r[0], 3, "Sales return" if r[1] == "SR" else "Purchase return", r[2], r[3], r[4]))
    for r in conn.execute("SELECT r.date, r.kind, r.doc_no, p.name, r.amount, r.mode FROM receipts r JOIN parties p ON p.id=r.party_id "
                          "WHERE r.status IN ('ACTIVE','RETURNED') AND r.auto_invoice_id IS NULL AND r.date BETWEEN ? AND ?", (d1, d2)):
        rows.append((r[0], 4, "Receipt" if r[1] == "RC" else "Payment", r[2], f"{r[3]} ({r[5]})", r[4]))
    for v in conn.execute("SELECT date, kind, doc_no, head, amount FROM vouchers WHERE status='ACTIVE' AND date BETWEEN ? AND ?", (d1, d2)):
        rows.append((v[0], 5, {"EXP": "Expense", "INC": "Other income", "CONTRA": "Cash/bank transfer"}[v[1]], v[2], v[3], v[4]))
    rows.sort(key=lambda x: (x[0], x[1]))
    return cols, [[fmt_date(x[0]), x[2], x[3], x[4], x[5]] for x in rows]


def profit_and_loss(conn, d1, d2):
    """Estimated profit: net sales less the cost of what was sold (at each batch's purchase rate), plus other income, less expenses."""
    sales = D(conn.execute("SELECT COALESCE(SUM(taxable),0) FROM sales_invoices WHERE status='ACTIVE' AND inv_no NOT LIKE '%~edited%' AND date BETWEEN ? AND ?", (d1, d2)).fetchone()[0])
    sret = D(conn.execute("SELECT COALESCE(SUM(taxable),0) FROM returns WHERE kind='SR' AND status='ACTIVE' AND doc_no NOT LIKE '%~edited%' AND date BETWEEN ? AND ?", (d1, d2)).fetchone()[0])
    cogs = D(conn.execute(
        "SELECT COALESCE(SUM((l.qty+l.free_qty)*b.pur_rate),0) FROM sales_lines l JOIN sales_invoices s ON s.id=l.invoice_id "
        "JOIN batches b ON b.id=l.batch_id WHERE s.status='ACTIVE' AND s.inv_no NOT LIKE '%~edited%' AND s.date BETWEEN ? AND ?", (d1, d2)).fetchone()[0])
    cogs_back = D(conn.execute(
        "SELECT COALESCE(SUM(l.qty*b.pur_rate),0) FROM return_lines l JOIN returns r ON r.id=l.return_id JOIN batches b ON b.id=l.batch_id "
        "WHERE r.kind='SR' AND r.restock=1 AND r.status='ACTIVE' AND r.doc_no NOT LIKE '%~edited%' AND r.date BETWEEN ? AND ?", (d1, d2)).fetchone()[0])
    net_sales = sales - sret
    cost = cogs - cogs_back
    gp = net_sales - cost
    inc = conn.execute("SELECT head, SUM(amount) FROM vouchers WHERE kind='INC' AND status='ACTIVE' AND date BETWEEN ? AND ? GROUP BY head ORDER BY 2 DESC", (d1, d2)).fetchall()
    exp = conn.execute("SELECT head, SUM(amount) FROM vouchers WHERE kind='EXP' AND status='ACTIVE' AND date BETWEEN ? AND ? GROUP BY head ORDER BY 2 DESC", (d1, d2)).fetchall()
    ti = sum((D(x[1]) for x in inc), D(0)); te = sum((D(x[1]) for x in exp), D(0))
    rows = [["Net sales (before GST, after returns)", float(r2(net_sales)), ""],
            ["Less: cost of goods sold (at batch purchase rate)", float(r2(cost)), ""],
            ["GROSS PROFIT", "", float(r2(gp))]]
    rows += [[f"Add: {h}", float(r2(D(a))), ""] for h, a in inc]
    rows += [[f"Less: {h}", float(r2(D(a))), ""] for h, a in exp]
    rows.append(["NET PROFIT (estimate)", "", float(r2(gp + ti - te))])
    return ["Particulars", "Amount", "Total"], rows


# ------------------------------------------------------------ bank slips (PDF)

def _pdf(path, title, sub, head, rows, total_label, total):
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.lib.units import mm
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
    ss = getSampleStyleSheet()
    doc = SimpleDocTemplate(str(path), pagesize=A4, leftMargin=14 * mm, rightMargin=14 * mm, topMargin=14 * mm, bottomMargin=14 * mm)
    t = Table([head] + rows + [[""] * (len(head) - 2) + [total_label, indian(total)]], repeatRows=1)
    t.setStyle(TableStyle([("FONTSIZE", (0, 0), (-1, -1), 8.5), ("GRID", (0, 0), (-1, -1), .3, colors.grey),
                           ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#e8efec")), ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                           ("FONTNAME", (0, -1), (-1, -1), "Helvetica-Bold"), ("ALIGN", (-1, 0), (-1, -1), "RIGHT")]))
    doc.build([Paragraph(f"<b>{title}</b>", ss["Title"]), Paragraph(sub, ss["Normal"]), Spacer(1, 8), t])
    return path


def deposit_slip(conn, path, date, bank_id=None):
    """Cheques / bank receipts of one day, ready to take to the bank."""
    co = conn.execute("SELECT name FROM company WHERE id=1").fetchone()
    b = conn.execute("SELECT * FROM banks WHERE id=?", (bank_id,)).fetchone() if bank_id else None
    rows = [r for r in bank_receipts(conn, date, date) if r["status"] == "ACTIVE" and (not bank_id or r["bank_id"] in (bank_id, None))]
    if not rows:
        raise BusinessError("No cheque or bank receipts on this date.")
    data = [[i + 1, r["party"], r["mode"], r["ref"] or "", fmt_date(r["date"]), indian(r["amount"])] for i, r in enumerate(rows)]
    total = float(sum((D(r["amount"]) for r in rows), D(0)))
    sub = f"{co['name'] if co else ''} &nbsp;|&nbsp; Date {fmt_date(date)}" + (f" &nbsp;|&nbsp; {b['name']} A/c {b['account_no'] or ''}" if b else "")
    return _pdf(path, "Bank deposit slip", sub, ["#", "Drawn by / party", "Mode", "Cheque / ref no", "Date", "Amount"], data, "TOTAL", total)


def neft_slip(conn, path, date):
    """Supplier payments of one day that went by bank, with each supplier's account details."""
    rows = [dict(r) for r in conn.execute(
        "SELECT r.*, p.name AS party, p.bank_name, p.bank_acc, p.bank_ifsc FROM receipts r JOIN parties p ON p.id=r.party_id "
        "WHERE r.kind='PY' AND r.status='ACTIVE' AND r.date=? AND UPPER(COALESCE(r.mode,'')) NOT IN ('CASH','')", (date,))]
    if not rows:
        raise BusinessError("No bank payments to suppliers on this date.")
    data = [[i + 1, r["party"], r["bank_name"] or "", r["bank_acc"] or "", r["bank_ifsc"] or "", indian(r["amount"])] for i, r in enumerate(rows)]
    total = float(sum((D(r["amount"]) for r in rows), D(0)))
    co = conn.execute("SELECT name FROM company WHERE id=1").fetchone()
    return _pdf(path, "NEFT / RTGS payment slip", f"{co['name'] if co else ''} &nbsp;|&nbsp; Date {fmt_date(date)}",
                ["#", "Pay to", "Bank", "Account no", "IFSC", "Amount"], data, "TOTAL", total)
