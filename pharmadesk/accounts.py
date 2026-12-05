"""Party balances, outstanding bills, receipts and payments."""
from .core import BusinessError, D, audit, days_between, f2, next_number, r2, today_iso
from .db import transaction


def _ptype(conn, party_id):
    p = conn.execute("SELECT type FROM parties WHERE id=?", (party_id,)).fetchone()
    if not p:
        raise BusinessError("Party not found.")
    return p["type"]


def party_balance(conn, party_id: int) -> float:
    """Customer: amount they owe us. Supplier: amount we owe them. Negative = advance / credit."""
    row = conn.execute(
        "SELECT COALESCE(SUM(debit),0) d, COALESCE(SUM(credit),0) c FROM ledger WHERE party_id=?", (party_id,)
    ).fetchone()
    net = D(row["d"]) - D(row["c"])
    if _ptype(conn, party_id) == "S":
        net = -net
    return float(r2(net))


def add_opening_bill(conn, party_id: int, bill_no: str, date: str, amount: float):
    """Bill-wise opening balance (migrated from the old software)."""
    amount = f2(amount)
    if amount <= 0:
        raise BusinessError("Opening bill amount must be more than zero.")
    with transaction(conn):
        oid = conn.execute("INSERT INTO opening_bills(party_id,bill_no,date,amount) VALUES(?,?,?,?)",
                           (party_id, bill_no, date, amount)).lastrowid
        if _ptype(conn, party_id) == "C":
            conn.execute("INSERT INTO ledger(party_id,date,doc_type,doc_id,doc_no,debit,credit,narration) "
                         "VALUES(?,?,?,?,?,?,?,?)", (party_id, date, "OB", oid, bill_no, amount, 0, "Opening balance"))
        else:
            conn.execute("INSERT INTO ledger(party_id,date,doc_type,doc_id,doc_no,debit,credit,narration) "
                         "VALUES(?,?,?,?,?,?,?,?)", (party_id, date, "OB", oid, bill_no, 0, amount, "Opening balance"))
        audit(conn, "opening_bill", f"party {party_id} {bill_no} {amount}")
    return oid


def pending_bills(conn, party_id: int, as_on: str = None):
    """Unpaid bills, oldest first: [{doc_type, doc_id, doc_no, date, total, paid, pending, age_days}]"""
    as_on = as_on or today_iso()
    ptype = _ptype(conn, party_id)
    rows = []
    if ptype == "C":
        q = conn.execute("SELECT id, inv_no AS no, date, total FROM sales_invoices WHERE customer_id=? AND status='ACTIVE'", (party_id,))
        rows += [("SI", r) for r in q]
    else:
        q = conn.execute("SELECT id, bill_no AS no, date, total FROM purchase_bills WHERE supplier_id=? AND status='ACTIVE'", (party_id,))
        rows += [("PB", r) for r in q]
    q = conn.execute("SELECT id, COALESCE(bill_no,'OPENING') AS no, date, amount AS total FROM opening_bills WHERE party_id=?", (party_id,))
    rows += [("OB", r) for r in q]
    out = []
    paid_map = {(r[0], r[1]): r[2] for r in conn.execute(
        "SELECT a.doc_type, a.doc_id, SUM(a.amount) FROM alloc a JOIN receipts rc ON rc.id=a.receipt_id "
        "WHERE rc.party_id=? AND rc.status='ACTIVE' GROUP BY a.doc_type, a.doc_id", (party_id,))}
    for dt, r in rows:
        paid = paid_map.get((dt, r["id"]), 0)
        pend = float(r2(D(r["total"]) - D(paid)))
        if pend > 0.004:
            out.append({"doc_type": dt, "doc_id": r["id"], "doc_no": r["no"], "date": r["date"],
                        "total": r["total"], "paid": float(r2(D(paid))), "pending": pend,
                        "age_days": days_between(r["date"], as_on)})
    out.sort(key=lambda x: (x["date"], x["doc_id"]))
    return out


def save_receipt(conn, party_id, date, amount, mode="CASH", ref="", narration="",
                 allocations=None, auto_invoice_id=None, bank_id=None):
    """Money in from a customer (RC) or out to a supplier (PY).
    allocations: [(doc_type, doc_id, amount)]. If None, settles the oldest bills first;
    any extra stays as an advance on the party's account."""
    amount = f2(amount)
    if amount <= 0:
        raise BusinessError("Amount must be more than zero.")
    with transaction(conn):
        kind = "RC" if _ptype(conn, party_id) == "C" else "PY"
        pend = {(b["doc_type"], b["doc_id"]): b for b in pending_bills(conn, party_id, date)}
        if allocations is None:
            allocations, left = [], D(amount)
            for b in pend.values():
                if left <= 0:
                    break
                take = min(left, D(b["pending"]))
                allocations.append((b["doc_type"], b["doc_id"], float(take)))
                left -= take
        total_alloc = sum((D(a[2]) for a in allocations), D(0))
        if total_alloc > D(amount) + D("0.004"):
            raise BusinessError("Amounts adjusted against bills are more than the amount received.")
        for dt, did, amt in allocations:
            b = pend.get((dt, did))
            if auto_invoice_id and dt == "SI" and did == auto_invoice_id:
                continue  # the invoice was posted in this same transaction
            if not b or D(amt) > D(b["pending"]) + D("0.004"):
                raise BusinessError("You are settling more than a bill's pending amount.")
        doc_no = next_number(conn, kind, date)
        rid = conn.execute(
            "INSERT INTO receipts(kind,doc_no,date,party_id,amount,mode,ref,narration,auto_invoice_id,bank_id) "
            "VALUES(?,?,?,?,?,?,?,?,?,?)", (kind, doc_no, date, party_id, amount, mode, ref, narration, auto_invoice_id, bank_id)
        ).lastrowid
        for dt, did, amt in allocations:
            if D(amt) > 0:
                conn.execute("INSERT INTO alloc(receipt_id,doc_type,doc_id,amount) VALUES(?,?,?,?)",
                             (rid, dt, did, f2(amt)))
        deb, cre = (0, amount) if kind == "RC" else (amount, 0)
        conn.execute("INSERT INTO ledger(party_id,date,doc_type,doc_id,doc_no,debit,credit,narration) "
                     "VALUES(?,?,?,?,?,?,?,?)", (party_id, date, kind, rid, doc_no, deb, cre, narration or mode))
        audit(conn, "receipt" if kind == "RC" else "payment", f"{doc_no} {amount}")
    return rid


def cancel_receipt(conn, receipt_id: int):
    with transaction(conn):
        r = conn.execute("SELECT * FROM receipts WHERE id=?", (receipt_id,)).fetchone()
        if not r or r["status"] != "ACTIVE":
            raise BusinessError("This entry is not active.")
        if r["auto_invoice_id"]:
            raise BusinessError("This was collected with the invoice. Cancel the invoice instead.")
        conn.execute("DELETE FROM alloc WHERE receipt_id=?", (receipt_id,))
        conn.execute("DELETE FROM ledger WHERE doc_type=? AND doc_id=?", (r["kind"], receipt_id))
        conn.execute("UPDATE receipts SET status='CANCELLED' WHERE id=?", (receipt_id,))
        audit(conn, "receipt_cancel", r["doc_no"])


def ageing(conn, party_type="C", as_on=None):
    """Outstanding by age bucket per party."""
    as_on = as_on or today_iso()
    out = []
    for p in conn.execute("SELECT id, name, phone, credit_days FROM parties WHERE type=? AND active=1 ORDER BY name", (party_type,)):
        b = {"0-30": 0.0, "31-60": 0.0, "61-90": 0.0, "90+": 0.0}
        for x in pending_bills(conn, p["id"], as_on):
            a = x["age_days"]
            k = "0-30" if a <= 30 else "31-60" if a <= 60 else "61-90" if a <= 90 else "90+"
            b[k] += x["pending"]
        bal = party_balance(conn, p["id"])
        billed = sum(b.values())
        if abs(bal) < 0.005 and billed < 0.005:
            continue
        out.append({"party_id": p["id"], "name": p["name"], "phone": p["phone"], **{k: float(r2(v)) for k, v in b.items()},
                    "billed": float(r2(billed)), "on_account": float(r2(D(bal) - D(billed))), "balance": bal})
    return out


def save_receipts_batch(conn, date, mode, rows):
    """Several customers paying at once (e.g. a salesman's day collection). rows: [(party_id, amount, ref)].
    Each becomes its own receipt that settles that customer's oldest bills first. All-or-nothing."""
    if not rows:
        raise BusinessError("Add at least one customer.")
    ids = []
    with transaction(conn):
        for party_id, amount, ref in rows:
            ids.append(save_receipt(conn, party_id, date, amount, mode, ref or "", "Multi-customer receipt"))
    return ids
