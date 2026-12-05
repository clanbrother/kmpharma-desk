"""Read-only reports. Each returns (columns, rows) so the UI/CSV/PDF export can share them."""
from .core import D, f2, fmt_date, fmt_expiry, month_end_iso, r2, today_iso
from .accounts import ageing, party_balance


def _rows(cur):
    return [list(r) for r in cur]


def _dated(cur):
    rows = [list(r) for r in cur]
    for r in rows:
        r[0] = fmt_date(r[0])
    return rows


def sales_register(conn, d1, d2, customer_id=None, salesman_id=None):
    q = ("SELECT s.date, s.inv_no, p.name, s.pay_mode, s.taxable, s.cgst+s.sgst+s.igst, s.round_off, s.total, s.status "
         "FROM sales_invoices s JOIN parties p ON p.id=s.customer_id WHERE s.date BETWEEN ? AND ? AND s.inv_no NOT LIKE '%~edited%'")
    a = [d1, d2]
    if customer_id:
        q += " AND s.customer_id=?"; a.append(customer_id)
    if salesman_id:
        q += " AND s.salesman_id=?"; a.append(salesman_id)
    rows = _rows(conn.execute(q + " ORDER BY s.date, s.id", a))
    for r in rows:
        r[0] = fmt_date(r[0]); r[8] = r[8].title()
    return ["Date", "Invoice", "Customer", "Mode", "Taxable", "GST", "Round off", "Total", "Status"], rows


def purchase_register(conn, d1, d2, supplier_id=None):
    q = ("SELECT b.date, b.entry_no, b.bill_no, p.name, b.taxable, b.cgst+b.sgst+b.igst, b.round_off, b.total, b.status "
         "FROM purchase_bills b JOIN parties p ON p.id=b.supplier_id WHERE b.date BETWEEN ? AND ? AND b.entry_no NOT LIKE '%~edited%'")
    a = [d1, d2]
    if supplier_id:
        q += " AND b.supplier_id=?"; a.append(supplier_id)
    rows = _rows(conn.execute(q + " ORDER BY b.date, b.id", a))
    for r in rows:
        r[0] = fmt_date(r[0]); r[8] = r[8].title()
    return ["Date", "Entry", "Supplier bill", "Supplier", "Taxable", "GST", "Round off", "Total", "Status"], rows


def gst_summary(conn, d1, d2):
    """Rate-wise output tax (sales less sales returns) and input tax (purchases less purchase returns)."""
    def agg(table, lines, key, date_col, status_col="status", extra=""):
        return conn.execute(
            f"SELECT l.gst_rate, SUM(l.taxable), SUM(l.cgst), SUM(l.sgst), SUM(l.igst) FROM {lines} l "
            f"JOIN {table} h ON h.id=l.{key} WHERE h.{date_col} BETWEEN ? AND ? AND h.{status_col}='ACTIVE' {extra} "
            "GROUP BY l.gst_rate", (d1, d2)).fetchall()
    out = {}
    def add(kind, rows, sign):
        for r in rows:
            e = out.setdefault((kind, r[0]), [0, 0, 0, 0])
            for i in range(4):
                e[i] += sign * (r[i + 1] or 0)
    add("Sales", agg("sales_invoices", "sales_lines", "invoice_id", "date"), 1)
    add("Sales", agg("returns", "return_lines", "return_id", "date", extra="AND h.kind='SR'"), -1)
    add("Purchase", agg("purchase_bills", "purchase_lines", "bill_id", "date"), 1)
    add("Purchase", agg("returns", "return_lines", "return_id", "date", extra="AND h.kind='PR'"), -1)
    rows = [[k[0], k[1], *[f2(x) for x in v]] for k, v in sorted(out.items(), key=lambda kv: (kv[0][0] != "Sales", kv[0][1]))]
    return ["Type", "GST %", "Taxable", "CGST", "SGST", "IGST"], rows


def stock_report(conn, on_date=None, only_in_stock=True):
    on_date = on_date or today_iso()
    q = ("SELECT i.name, COALESCE(m.name,''), b.batch_no, b.expiry, b.qty, b.mrp, b.pur_rate, b.sale_rate, "
         "b.qty*b.pur_rate FROM batches b JOIN items i ON i.id=b.item_id LEFT JOIN manufacturers m ON m.id=i.mfr_id")
    if only_in_stock:
        q += " WHERE b.qty>0"
    rows = []
    for r in conn.execute(q + " ORDER BY i.name, b.expiry"):
        r = list(r); r[3] = fmt_expiry(r[3]); r[8] = f2(r[8]); rows.append(r)
    return ["Item", "Company", "Batch", "Expiry", "Qty", "MRP", "Purchase rate", "PTR", "Value at cost"], rows


def expiry_report(conn, months=3, on_date=None):
    """Already expired and expiring within `months`."""
    on_date = on_date or today_iso()
    y, m = int(on_date[:4]), int(on_date[5:7])
    m += months
    y += (m - 1) // 12
    m = (m - 1) % 12 + 1
    limit = month_end_iso(y, m)
    rows = []
    for r in conn.execute(
            "SELECT i.name, b.batch_no, b.expiry, b.qty, b.pur_rate*b.qty FROM batches b JOIN items i ON i.id=b.item_id "
            "WHERE b.qty>0 AND b.expiry<=? ORDER BY b.expiry, i.name", (limit,)):
        rows.append([r[0], r[1], fmt_expiry(r[2]), r[3], f2(r[4]), "EXPIRED" if r[2] < on_date else "Expiring"])
    return ["Item", "Batch", "Expiry", "Qty", "Value at cost", "Status"], rows


def low_stock(conn, on_date=None):
    on_date = on_date or today_iso()
    return ["Item", "Minimum", "In stock"], _rows(conn.execute(
        "SELECT i.name, i.min_stock, COALESCE((SELECT SUM(qty) FROM batches b WHERE b.item_id=i.id AND b.expiry>=?),0) s "
        "FROM items i WHERE i.active=1 AND i.min_stock>0 AND s<i.min_stock ORDER BY i.name", (on_date,)))


def outstanding(conn, party_type="C", as_on=None):
    cols = ["Party", "Phone", "0-30", "31-60", "61-90", "90+", "On account", "Balance"]
    rows = [[a["name"], a["phone"] or "", a["0-30"], a["31-60"], a["61-90"], a["90+"], a["on_account"], a["balance"]]
            for a in ageing(conn, party_type, as_on)]
    return cols, rows


def party_ledger(conn, party_id, d1="1900-01-01", d2="2999-12-31"):
    ptype = conn.execute("SELECT type FROM parties WHERE id=?", (party_id,)).fetchone()["type"]
    sign = 1 if ptype == "C" else -1
    op = conn.execute("SELECT COALESCE(SUM(debit-credit),0) FROM ledger WHERE party_id=? AND date<?", (party_id, d1)).fetchone()[0] * sign
    rows, bal = [["", "", "Opening balance", 0, 0, f2(op)]], op
    for r in conn.execute("SELECT date, doc_no, narration, debit, credit FROM ledger WHERE party_id=? AND date BETWEEN ? AND ? "
                          "ORDER BY date, id", (party_id, d1, d2)):
        bal += sign * (r["debit"] - r["credit"])
        rows.append([fmt_date(r["date"]), r["doc_no"], r["narration"] or "", r["debit"], r["credit"], f2(bal)])
    return ["Date", "Doc no", "Details", "Debit", "Credit", "Balance"], rows


def item_ledger(conn, item_id, d1="1900-01-01", d2="2999-12-31"):
    rows = []
    for r in conn.execute(
            "SELECT m.date, m.doc_no, m.doc_type, b.batch_no, m.qty_in, m.qty_out FROM stock_moves m "
            "JOIN batches b ON b.id=m.batch_id WHERE m.item_id=? AND m.date BETWEEN ? AND ? ORDER BY m.date, m.id",
            (item_id, d1, d2)):
        rows.append([fmt_date(r[0]), r[1], r[2], r[3], r[4], r[5]])
    return ["Date", "Doc no", "Type", "Batch", "In", "Out"], rows


def salesman_sales(conn, d1, d2):
    return ["Salesman", "Invoices", "Sales"], _rows(conn.execute(
        "SELECT COALESCE(sm.name,'(none)'), COUNT(*), SUM(s.total) FROM sales_invoices s LEFT JOIN salesmen sm ON sm.id=s.salesman_id "
        "WHERE s.status='ACTIVE' AND s.date BETWEEN ? AND ? GROUP BY sm.id ORDER BY 3 DESC", (d1, d2)))


def scheduled_register(conn, d1, d2):
    """Schedule H / H1 / X drugs sold, for the drug inspector."""
    return ["Date", "Invoice", "Customer", "DL no", "Drug", "Sch", "Batch", "Qty"], _dated(conn.execute(
        "SELECT s.date, s.inv_no, p.name, COALESCE(p.dl_no,''), i.name, i.schedule, b.batch_no, l.qty+l.free_qty "
        "FROM sales_lines l JOIN sales_invoices s ON s.id=l.invoice_id JOIN parties p ON p.id=s.customer_id "
        "JOIN items i ON i.id=l.item_id JOIN batches b ON b.id=l.batch_id "
        "WHERE i.schedule<>'' AND s.status='ACTIVE' AND s.date BETWEEN ? AND ? ORDER BY s.date, s.id", (d1, d2)))


def top_items(conn, d1, d2, limit=20):
    return ["Item", "Qty sold", "Amount"], _rows(conn.execute(
        "SELECT i.name, SUM(l.qty), SUM(l.amount) FROM sales_lines l JOIN sales_invoices s ON s.id=l.invoice_id "
        "JOIN items i ON i.id=l.item_id WHERE s.status='ACTIVE' AND s.date BETWEEN ? AND ? GROUP BY i.id ORDER BY 3 DESC LIMIT ?",
        (d1, d2, limit)))


def follow_up(conn, as_on=None, limit=8):
    """Customers whose oldest unpaid bill is past their credit days (30 if none set). Biggest overdue first."""
    from .accounts import pending_bills
    as_on = as_on or today_iso()
    out = []
    for p in conn.execute("SELECT p.id, p.name, p.credit_days, COALESCE(s.name,'') sm FROM parties p LEFT JOIN salesmen s ON s.id=p.salesman_id "
                          "WHERE p.type='C' AND p.active=1"):
        lim = p["credit_days"] or 30
        over = [b for b in pending_bills(conn, p["id"], as_on) if b["age_days"] > lim]
        if over:
            out.append({"name": p["name"], "overdue": f2(sum(b["pending"] for b in over)), "days": max(b["age_days"] for b in over), "salesman": p["sm"]})
    out.sort(key=lambda x: -x["overdue"])
    return out[:limit]


def sales_last_days(conn, days=7, on_date=None):
    from datetime import date, timedelta
    d0 = date.fromisoformat(on_date or today_iso())
    res = []
    for k in range(days - 1, -1, -1):
        d = (d0 - timedelta(days=k)).isoformat()
        v = conn.execute("SELECT COALESCE(SUM(total),0) FROM sales_invoices WHERE date=? AND status='ACTIVE'", (d,)).fetchone()[0]
        res.append((d, f2(v)))
    return res


def dashboard(conn, on_date=None):
    on_date = on_date or today_iso()
    one = lambda q, a=(): conn.execute(q, a).fetchone()[0] or 0
    y, m = int(on_date[:4]), int(on_date[5:7])
    m3 = m + 3; y3 = y + (m3 - 1) // 12; m3 = (m3 - 1) % 12 + 1
    lim90 = month_end_iso(y3, m3)
    cust, sup = ageing(conn, "C", on_date), ageing(conn, "S", on_date)
    return {
        "today_sales": f2(one("SELECT SUM(total) FROM sales_invoices WHERE date=? AND status='ACTIVE'", (on_date,))),
        "today_bills": one("SELECT COUNT(*) FROM sales_invoices WHERE date=? AND status='ACTIVE'", (on_date,)),
        "month_sales": f2(one("SELECT SUM(total) FROM sales_invoices WHERE substr(date,1,7)=? AND status='ACTIVE'", (on_date[:7],))),
        "month_bills": one("SELECT COUNT(*) FROM sales_invoices WHERE substr(date,1,7)=? AND status='ACTIVE'", (on_date[:7],)),
        "receivable": f2(sum(a["balance"] for a in cust)),
        "receivable_parties": sum(1 for a in cust if a["balance"] > 0.5),
        "payable": f2(sum(a["balance"] for a in sup)),
        "payable_parties": sum(1 for a in sup if a["balance"] > 0.5),
        "stock_value": f2(one("SELECT SUM(qty*pur_rate) FROM batches WHERE qty>0 AND expiry>=?", (on_date,))),
        "expired_value": f2(one("SELECT SUM(qty*pur_rate) FROM batches WHERE qty>0 AND expiry<?", (on_date,))),
        "expired_count": one("SELECT COUNT(*) FROM batches WHERE qty>0 AND expiry<?", (on_date,)),
        "expiring_3m": one("SELECT COUNT(*) FROM batches WHERE qty>0 AND expiry>=? AND expiry<=?", (on_date, lim90)),
        "expiring_value": f2(one("SELECT SUM(qty*pur_rate) FROM batches WHERE qty>0 AND expiry>=? AND expiry<=?", (on_date, lim90))),
        "low_stock": len(low_stock(conn, on_date)[1]),
        "overdue60_count": sum(1 for a in cust if a["61-90"] + a["90+"] > 0.5),
        "overdue60_amount": f2(sum(a["61-90"] + a["90+"] for a in cust)),
    }


# ---------------------------------------------------------------- more GST / register reports


def _hsn(conn, d1, d2, sales=True):
    if sales:
        q = ("SELECT COALESCE(NULLIF(i.hsn,''),'(no HSN)'), l.gst_rate, SUM(l.qty+l.free_qty), SUM(l.taxable), SUM(l.cgst), SUM(l.sgst), SUM(l.igst), SUM(l.amount) "
             "FROM sales_lines l JOIN sales_invoices h ON h.id=l.invoice_id JOIN items i ON i.id=l.item_id "
             "WHERE h.status='ACTIVE' AND h.date BETWEEN ? AND ? GROUP BY 1, 2 ORDER BY 1, 2")
    else:
        q = ("SELECT COALESCE(NULLIF(i.hsn,''),'(no HSN)'), l.gst_rate, SUM(l.qty+l.free_qty), SUM(l.taxable), SUM(l.cgst), SUM(l.sgst), SUM(l.igst), SUM(l.amount) "
             "FROM purchase_lines l JOIN purchase_bills h ON h.id=l.bill_id JOIN items i ON i.id=l.item_id "
             "WHERE h.status='ACTIVE' AND h.date BETWEEN ? AND ? GROUP BY 1, 2 ORDER BY 1, 2")
    rows = [[r[0], r[1], r[2], f2(r[3]), f2(r[4]), f2(r[5]), f2(r[6]), f2(r[7])] for r in conn.execute(q, (d1, d2))]
    return ["HSN", "GST %", "Qty", "Taxable", "CGST", "SGST", "IGST", "Total"], rows


def hsn_sales(conn, d1, d2):
    return _hsn(conn, d1, d2, True)


def hsn_purchase(conn, d1, d2):
    return _hsn(conn, d1, d2, False)


def gst_daywise(conn, d1, d2):
    rows = _dated(conn.execute(
        "SELECT date, COUNT(*), SUM(taxable), SUM(cgst), SUM(sgst), SUM(igst), SUM(total) FROM sales_invoices "
        "WHERE status='ACTIVE' AND date BETWEEN ? AND ? GROUP BY date ORDER BY date", (d1, d2)))
    return ["Date", "Bills", "Taxable", "CGST", "SGST", "IGST", "Total"], rows


def gst_net_payable(conn, d1, d2):
    """Output tax (sales less returns) against input tax credit (purchases less returns) = what you pay / carry forward."""
    _, rows = gst_summary(conn, d1, d2)
    def tot(kind):
        c = s = ig = 0.0
        for r in rows:
            if r[0] == kind:
                c += float(r[3]); s += float(r[4]); ig += float(r[5])
        return c, s, ig
    oc, os_, oi = tot("Sales"); ic, is_, ii = tot("Purchase")
    data = [["Output tax (sales less returns)", f2(oc), f2(os_), f2(oi), f2(oc + os_ + oi)],
            ["Input tax credit (purchases less returns)", f2(ic), f2(is_), f2(ii), f2(ic + is_ + ii)],
            ["Net payable (+) / carry forward (–)", f2(oc - ic), f2(os_ - is_), f2(oi - ii), f2((oc + os_ + oi) - (ic + is_ + ii))]]
    return ["", "CGST", "SGST", "IGST", "Total"], data


def gstr1_b2b(conn, d1, d2):
    """Invoice-wise sales to GST-registered customers (rate-wise lines) – the data for GSTR-1 B2B."""
    rows = []
    for r in conn.execute(
            "SELECT p.gstin, p.name, s.inv_no, s.date, s.total, l.gst_rate, SUM(l.taxable), SUM(l.igst), SUM(l.cgst), SUM(l.sgst) "
            "FROM sales_invoices s JOIN sales_lines l ON l.invoice_id=s.id JOIN parties p ON p.id=s.customer_id "
            "WHERE s.status='ACTIVE' AND s.date BETWEEN ? AND ? AND COALESCE(p.gstin,'')<>'' GROUP BY s.id, l.gst_rate ORDER BY s.date, s.id, l.gst_rate", (d1, d2)):
        rows.append([r[0], r[1], r[2], fmt_date(r[3]), f2(r[4]), r[5], f2(r[6]), f2(r[7]), f2(r[8]), f2(r[9])])
    return ["GSTIN", "Customer", "Invoice", "Date", "Invoice value", "GST %", "Taxable", "IGST", "CGST", "SGST"], rows


def gstr1_b2c(conn, d1, d2):
    """Sales to customers without GSTIN, summarised by rate."""
    rows = [[r[0], f2(r[1]), f2(r[2]), f2(r[3]), f2(r[4])] for r in conn.execute(
        "SELECT l.gst_rate, SUM(l.taxable), SUM(l.igst), SUM(l.cgst), SUM(l.sgst) FROM sales_lines l JOIN sales_invoices s ON s.id=l.invoice_id "
        "JOIN parties p ON p.id=s.customer_id WHERE s.status='ACTIVE' AND s.date BETWEEN ? AND ? AND COALESCE(p.gstin,'')='' GROUP BY l.gst_rate ORDER BY 1", (d1, d2))]
    return ["GST %", "Taxable", "IGST", "CGST", "SGST"], rows


def sales_return_register(conn, d1, d2):
    return ["Date", "Credit note", "Customer", "Reason", "Taxable", "GST", "Total", "Status"], _dated(conn.execute(
        "SELECT r.date, r.doc_no, p.name, COALESCE(r.reason,''), r.taxable, r.cgst+r.sgst+r.igst, r.total, r.status FROM returns r JOIN parties p ON p.id=r.party_id "
        "WHERE r.kind='SR' AND r.doc_no NOT LIKE '%~edited%' AND r.date BETWEEN ? AND ? ORDER BY r.date, r.id", (d1, d2)))


def purchase_return_register(conn, d1, d2):
    return ["Date", "Debit note", "Supplier", "Reason", "Taxable", "GST", "Total", "Status"], _dated(conn.execute(
        "SELECT r.date, r.doc_no, p.name, COALESCE(r.reason,''), r.taxable, r.cgst+r.sgst+r.igst, r.total, r.status FROM returns r JOIN parties p ON p.id=r.party_id "
        "WHERE r.kind='PR' AND r.doc_no NOT LIKE '%~edited%' AND r.date BETWEEN ? AND ? ORDER BY r.date, r.id", (d1, d2)))


def customerwise_sales(conn, d1, d2):
    return ["Customer", "Area", "Bills", "Taxable", "GST", "Total"], _rows(conn.execute(
        "SELECT p.name, COALESCE(p.area,''), COUNT(*), SUM(s.taxable), SUM(s.cgst+s.sgst+s.igst), SUM(s.total) FROM sales_invoices s "
        "JOIN parties p ON p.id=s.customer_id WHERE s.status='ACTIVE' AND s.date BETWEEN ? AND ? GROUP BY p.id ORDER BY 6 DESC", (d1, d2)))


def supplierwise_purchase(conn, d1, d2):
    return ["Supplier", "Bills", "Taxable", "GST", "Total"], _rows(conn.execute(
        "SELECT p.name, COUNT(*), SUM(b.taxable), SUM(b.cgst+b.sgst+b.igst), SUM(b.total) FROM purchase_bills b "
        "JOIN parties p ON p.id=b.supplier_id WHERE b.status='ACTIVE' AND b.date BETWEEN ? AND ? GROUP BY p.id ORDER BY 5 DESC", (d1, d2)))


def areawise_sales(conn, d1, d2):
    return ["Area", "Customers", "Bills", "Sales"], _rows(conn.execute(
        "SELECT COALESCE(NULLIF(p.area,''),'(no area)'), COUNT(DISTINCT p.id), COUNT(*), SUM(s.total) FROM sales_invoices s "
        "JOIN parties p ON p.id=s.customer_id WHERE s.status='ACTIVE' AND s.date BETWEEN ? AND ? GROUP BY 1 ORDER BY 4 DESC", (d1, d2)))


def collection_register(conn, d1, d2, kind="RC"):
    cols = ["Date", "Receipt no" if kind == "RC" else "Payment no", "Party", "Mode", "Reference", "Amount", "Status"]
    return cols, _dated(conn.execute(
        "SELECT r.date, r.doc_no, p.name, r.mode, COALESCE(r.ref,''), r.amount, r.status FROM receipts r JOIN parties p ON p.id=r.party_id "
        "WHERE r.kind=? AND r.date BETWEEN ? AND ? ORDER BY r.date, r.id", (kind, d1, d2)))


def trial_balance(conn, as_on=None):
    """Closing balance of every party from the ledger, in Debit / Credit columns, with totals."""
    as_on = as_on or today_iso()
    rows, td, tc = [], 0.0, 0.0
    for r in conn.execute(
            "SELECT p.name, p.type, SUM(l.debit) - SUM(l.credit) AS bal FROM ledger l JOIN parties p ON p.id=l.party_id "
            "WHERE l.date<=? GROUP BY p.id HAVING ABS(bal)>0.004 ORDER BY p.type, p.name", (as_on,)):
        dr = r["bal"] if r["bal"] > 0 else 0.0
        cr = -r["bal"] if r["bal"] < 0 else 0.0
        td += dr; tc += cr
        rows.append(["Customer" if r["type"] == "C" else "Supplier", r["name"], f2(dr) if dr else "", f2(cr) if cr else ""])
    rows.append(["", "TOTAL", f2(td), f2(tc)])
    return ["Group", "Account", "Debit", "Credit"], rows


def offer_list(conn):
    return ["Medicine", "Company", "Scheme", "MRP", "PTR", "Stock"], _rows(conn.execute(
        "SELECT i.name, COALESCE(m.name,''), i.scheme_buy || ' + ' || i.scheme_free, i.mrp, i.sale_rate, "
        "COALESCE((SELECT SUM(qty) FROM batches b WHERE b.item_id=i.id),0) FROM items i LEFT JOIN manufacturers m ON m.id=i.mfr_id "
        "WHERE i.scheme_buy>0 AND i.scheme_free>0 ORDER BY i.name"))


def masters_listing(conn, kind):
    if kind == "items":
        return ["Medicine", "Pack", "Company", "HSN", "GST %", "MRP", "PTR", "Purchase rate", "Min stock", "Rack", "Schedule"], _rows(conn.execute(
            "SELECT i.name, COALESCE(i.pack,''), COALESCE(m.name,''), COALESCE(i.hsn,''), i.gst_rate, i.mrp, i.sale_rate, i.pur_rate, i.min_stock, COALESCE(i.rack,''), COALESCE(i.schedule,'') "
            "FROM items i LEFT JOIN manufacturers m ON m.id=i.mfr_id ORDER BY i.name"))
    t = "C" if kind == "customers" else "S"
    return ["Name", "Area", "City", "GSTIN", "Phone", "Email", "DL no", "Credit limit", "Credit days"], _rows(conn.execute(
        "SELECT name, COALESCE(area,''), COALESCE(city,''), COALESCE(gstin,''), COALESCE(phone,''), COALESCE(email,''), COALESCE(dl_no,''), "
        "COALESCE(credit_limit,0), COALESCE(credit_days,0) FROM parties WHERE type=? AND COALESCE(active,1)=1 ORDER BY name", (t,)))
