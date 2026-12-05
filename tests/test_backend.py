import pytest
from pharmadesk import db, masters, trading, accounts, auth
from pharmadesk.core import BusinessError

@pytest.fixture
def conn(tmp_path):
    c = db.connect(str(tmp_path / "t.db"))
    db.init_db(c)
    return c

def mk(conn):
    cust = masters.save_party(conn, {"type": "C", "name": "Sri Medicals", "state_code": "33", "credit_limit": 50000})
    sup = masters.save_party(conn, {"type": "S", "name": "ABC Pharma", "state_code": "33"})
    item = masters.save_item(conn, {"name": "DOLO 650", "gst_rate": 12, "scheme_buy": 6, "scheme_free": 1})
    masters.save_item(conn, {"name": "Paradol 500", "gst_rate": 12})
    return cust, sup, item

def test_login(conn):
    auth.seed_admin(conn)
    assert auth.verify_login(conn, "KMPHARMA", "KM@2026")
    assert not auth.verify_login(conn, "KMPHARMA", "bad")

def test_flow(conn):
    cust, sup, item = mk(conn)
    trading.create_purchase(conn, sup, "B1", "2026-12-01", [dict(item_id=item, batch_no="a1", expiry="03/28", qty=100, free_qty=10, rate=20, mrp=40, sale_rate=25)])
    assert accounts.party_balance(conn, sup) > 0
    bs = trading.available_batches(conn, item, "2026-12-05")
    assert bs[0]["qty"] == 110
    r = trading.search_items(conn, "dol", "2026-12-05")
    assert {x["name"] for x in r} == {"DOLO 650", "PARADOL 500"} and r[0]["name"] == "DOLO 650" and r[0]["offer"] == "6+1"
    assert trading.scheme_free(6, 1, 20) == 3
    inv = trading.create_sale(conn, cust, "2026-12-05", [dict(item_id=item, batch_id=bs[0]["id"], qty=20, free_qty=0, rate=25)])
    assert trading.available_batches(conn, item)[0]["qty"] == 90
    tot = trading.get_invoice(conn, inv)["total"]
    assert accounts.party_balance(conn, cust) == tot
    accounts.save_receipt(conn, cust, "2026-12-06", tot)
    assert accounts.party_balance(conn, cust) == 0 and not accounts.pending_bills(conn, cust)
    with pytest.raises(BusinessError):
        trading.create_sale(conn, cust, "2026-12-05", [dict(item_id=item, batch_id=bs[0]["id"], qty=500, rate=25)])
    trading.cancel_sale(conn, inv)
    assert trading.available_batches(conn, item)[0]["qty"] == 110

def test_cash_sale_and_expired(conn):
    cust, sup, item = mk(conn)
    trading.add_opening_stock(conn, item, "x1", "01/26", 10, 40, 25, 20, "2026-12-01") if False else None
    trading.create_purchase(conn, sup, "B2", "2026-12-01", [dict(item_id=item, batch_no="b", expiry="12/26", qty=10, rate=20, mrp=40, sale_rate=25)])
    b = trading.available_batches(conn, item, "2026-12-05")[0]
    inv = trading.create_sale(conn, cust, "2026-12-05", [dict(item_id=item, batch_id=b["id"], qty=2, free_qty=1, rate=25)], pay_mode="CASH")
    assert accounts.party_balance(conn, cust) == 0
    with pytest.raises(BusinessError):
        trading.create_sale(conn, cust, "2027-01-05", [dict(item_id=item, batch_id=b["id"], qty=1, rate=25)])

def test_reports_backup(conn, tmp_path):
    from pharmadesk import reports, backup
    cust, sup, item = mk(conn)
    trading.create_purchase(conn, sup, "B3", "2026-12-01", [dict(item_id=item, batch_no="z", expiry="01/27", qty=50, rate=20, mrp=40, sale_rate=25)])
    b = trading.available_batches(conn, item, "2026-12-05")[0]
    trading.create_sale(conn, cust, "2026-12-05", [dict(item_id=item, batch_id=b["id"], qty=5, rate=25)])
    assert not backup.integrity_report(conn)
    assert reports.dashboard(conn, "2026-12-05")["today_bills"] == 1
    assert reports.gst_summary(conn, "2026-12-01", "2026-12-31")[1]
    assert reports.expiry_report(conn, 3, "2026-12-05")[1]
    assert reports.party_ledger(conn, cust)[1]
    f = backup.make_backup(conn, tmp_path / "bk")
    trading.adjust_stock(conn, b["id"], -3, "damaged")
    backup.restore_backup(conn, f)
    assert trading.available_batches(conn, item)[0]["qty"] == 45

def test_import(conn, tmp_path):
    import csv
    from pharmadesk import importer
    f = tmp_path / "items.csv"
    with open(f, "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["Product Name", "Packing", "GST %", "MRP", "PTR", "Scheme", "Company"])
        w.writerow(["Dolo 650", "15TAB", 12, 30.91, 24.5, "6+1", "Micro Labs"])
        w.writerow(["Crocin", "15TAB", 7, 20, 15, "", "GSK"])
    h, rows = importer.read_table(f)
    m = importer.auto_map(h, "items")
    assert set(m) >= {"name", "pack", "gst_rate", "mrp", "sale_rate", "scheme", "company"}
    a = importer.analyze(conn, "items", h, rows, m)
    assert a["total"] == 2 and a["warn"] == 1
    r = importer.apply(conn, "items", rows, m)
    assert r["imported"] == 1 and len(r["failed"]) == 1
    assert trading.search_items(conn, "dolo")[0]["offer"] == "6+1"
    s = tmp_path / "stock.csv"
    s.write_text("Item,Batch,Exp,Qty,MRP\nDOLO 650,AB12,03/28,100,30.91\n")
    h, rows = importer.read_table(s)
    m = importer.auto_map(h, "stock")
    assert importer.apply(conn, "stock", rows, m)["imported"] == 1
    assert not __import__("pharmadesk.backup", fromlist=["x"]).integrity_report(conn)

def test_pdf_export(conn, tmp_path):
    from pharmadesk import invoice_pdf, exporter, reports
    cust, sup, item = mk(conn)
    trading.create_purchase(conn, sup, "B9", "2026-12-01", [dict(item_id=item, batch_no="z", expiry="01/28", qty=50, rate=20, mrp=40, sale_rate=25)])
    b = trading.available_batches(conn, item, "2026-12-05")[0]
    inv = trading.create_sale(conn, cust, "2026-12-05", [dict(item_id=item, batch_id=b["id"], qty=5, free_qty=1, rate=25)])
    p = invoice_pdf.invoice_pdf(conn, inv, tmp_path / "i.pdf")
    assert p.stat().st_size > 1500
    invoice_pdf.table_pdf("Stock", *reports.stock_report(conn), tmp_path / "s.pdf")
    exporter.export_everything(conn, tmp_path / "all.xlsx")
    exporter.write_table(tmp_path / "x.csv", *reports.stock_report(conn))

def test_updater_and_migration(tmp_path, monkeypatch):
    from pharmadesk import updater
    assert updater.is_newer("v1.0.1", "1.0.0") and updater.is_newer("1.10.0", "1.9.9")
    assert not updater.is_newer("1.0.0", "1.0.0") and not updater.is_newer("0.9", "1.0.0")
    rel = {"tag_name": "v1.2.0", "body": "New: x", "assets": [{"name": "KMPharmaDesk-windows.zip", "browser_download_url": "http://x/z.zip"}]}
    assert updater._pick(rel, "1.0.0")["url"] == "http://x/z.zip"
    assert updater._pick({"tag_name": "v1.2.0", "assets": []}, "1.0.0") is None
    # a future migration is applied once, after a safety backup
    monkeypatch.setenv("PHARMADESK_HOME", str(tmp_path))
    c = db.connect(str(tmp_path / "m.db"))
    base = 1 + len(db.MIGRATIONS)
    assert c.execute("PRAGMA user_version").fetchone()[0] == base
    monkeypatch.setattr(db, "MIGRATIONS", db.MIGRATIONS + ["ALTER TABLE items ADD COLUMN zz_future TEXT"])
    db.init_db(c)
    assert c.execute("PRAGMA user_version").fetchone()[0] == base + 1
    c.execute("SELECT zz_future FROM items")
    db.init_db(c)  # idempotent
    assert list((tmp_path / "backups").glob("*before_upgrade*"))


def test_old_database_gets_new_columns(tmp_path):
    import sqlite3
    f = tmp_path / "old.db"
    c = sqlite3.connect(f); c.row_factory = sqlite3.Row; c.isolation_level = None
    c.executescript(db.SCHEMA)          # what version 1.0.x created (no area/email, user_version 0)
    c.execute("INSERT INTO parties(type,name) VALUES('C','OLD SHOP')")
    c.close()
    c = db.connect(str(f))
    assert c.execute("SELECT area, email FROM parties").fetchone()["area"] is None
    pid = masters.save_party(c, {"type": "C", "name": "VIJAY MEDICALS", "area": "Manali", "city": "Chennai", "email": "v@x.com"})
    assert masters.party_label(masters.get_party(c, pid)) == "VIJAY MEDICALS - Manali"
    with pytest.raises(BusinessError):
        masters.save_party(c, {"type": "C", "name": "BAD", "email": "nope"})


def test_new_fields_and_archive(tmp_path):
    conn = db.connect(tmp_path / "t.db")
    pid = masters.save_party(conn, {"type": "C", "name": "X MEDICALS", "area": "Manali", "pincode": "600068", "pan": "ABCDE1234F", "mobile": "9999999999",
                                    "contact_person": "Ravi", "cd_percent": 2})
    row = conn.execute("SELECT * FROM parties WHERE id=?", (pid,)).fetchone()
    assert row["pincode"] == "600068" and row["contact_person"] == "Ravi" and row["cd_percent"] == 2
    iid = masters.save_item(conn, {"name": "TEST TAB", "gst_rate": 5, "generic_name": "Paracetamol", "barcode": "123", "max_stock": 50})
    r = conn.execute("SELECT * FROM items WHERE id=?", (iid,)).fetchone()
    assert r["generic_name"] == "Paracetamol" and r["max_stock"] == 50
    conn.execute("INSERT INTO shakthi_archive(tbl,fy,data) VALUES('PO_MST_TBL','2026-27','{\"A\":1}')")
    assert conn.execute("SELECT COUNT(*) FROM shakthi_archive").fetchone()[0] == 1
    from pharmadesk import shakthi_import
    assert shakthi_import.has_business_data(conn)
    shakthi_import.reset_business_data(conn)
    assert not shakthi_import.has_business_data(conn)

def test_edit_documents(conn):
    from pharmadesk import backup
    cust, sup, item = mk(conn)
    pb = trading.create_purchase(conn, sup, "B9", "2026-12-01", [dict(item_id=item, batch_no="e1", expiry="03/28", qty=100, rate=20, mrp=40, sale_rate=25)])
    b = trading.available_batches(conn, item, "2026-12-05")[0]
    inv = trading.create_sale(conn, cust, "2026-12-05", [dict(item_id=item, batch_id=b["id"], qty=10, rate=25)], pay_mode="CASH")
    no = trading.get_invoice(conn, inv)["inv_no"]
    inv2 = trading.edit_sale(conn, inv, cust, "2026-12-05", [dict(item_id=item, batch_id=b["id"], qty=30, rate=25)], pay_mode="CREDIT")
    i2 = trading.get_invoice(conn, inv2)
    assert i2["inv_no"] == no and i2["lines"][0]["qty"] == 30
    assert trading.available_batches(conn, item)[0]["qty"] == 70
    assert accounts.party_balance(conn, cust) == i2["total"]
    with pytest.raises(BusinessError):   # 30 already sold, cannot cut to 10
        trading.edit_purchase(conn, pb, sup, "B9", "2026-12-01", [dict(item_id=item, batch_no="e1", expiry="03/28", qty=10, rate=20, mrp=40, sale_rate=25)])
    assert trading.available_batches(conn, item)[0]["qty"] == 70
    trading.edit_purchase(conn, pb, sup, "B9", "2026-12-01", [dict(item_id=item, batch_no="e1", expiry="03/28", qty=120, rate=20, mrp=40, sale_rate=25)])
    assert trading.available_batches(conn, item)[0]["qty"] == 90
    pbx = trading.create_purchase(conn, sup, "B10", "2026-12-02", [dict(item_id=item, batch_no="e2", expiry="03/28", qty=20, rate=20, mrp=40, sale_rate=25)])
    trading.edit_purchase(conn, pbx, sup, "B10", "2026-12-02", [dict(item_id=item, batch_no="e2", expiry="03/28", qty=40, rate=20, mrp=40, sale_rate=25)])
    assert sum(x["qty"] for x in trading.available_batches(conn, item)) == 130
    r = trading.create_return(conn, "SR", cust, "2026-12-06", [dict(item_id=item, batch_id=b["id"], qty=2, rate=25)])
    rno = conn.execute("SELECT doc_no FROM returns WHERE id=?", (r,)).fetchone()[0]
    r2 = trading.edit_return(conn, r, cust, "2026-12-06", [dict(item_id=item, batch_id=b["id"], qty=5, rate=25)])
    assert conn.execute("SELECT doc_no FROM returns WHERE id=?", (r2,)).fetchone()[0] == rno
    assert sum(x["qty"] for x in trading.available_batches(conn, item)) == 135
    assert not backup.integrity_report(conn)
    conn.execute("UPDATE sales_invoices SET historical=1 WHERE id=?", (inv2,))
    with pytest.raises(BusinessError):
        trading.edit_sale(conn, inv2, cust, "2026-12-05", [dict(item_id=item, batch_id=b["id"], qty=1, rate=25)])


def test_discounts_freight(conn):
    from pharmadesk import backup
    cust, sup, item = mk(conn)
    trading.create_purchase(conn, sup, "D1", "2026-12-01", [dict(item_id=item, batch_no="d1", expiry="03/28", qty=100, rate=20, mrp=40, sale_rate=25)], td_pct=2, cd_pct=1, freight=50)
    b = trading.available_batches(conn, item, "2026-12-05")[0]
    inv = trading.create_sale(conn, cust, "2026-12-05", [dict(item_id=item, batch_id=b["id"], qty=10, rate=100, disc_pct=10)], td_pct=5, cd_pct=2, freight=30)
    i = trading.get_invoice(conn, inv)
    assert i["taxable"] == 855.0 and i["cd_amt"] == 19.15 and i["total"] == 968.0 and i["td_pct"] == 5
    assert accounts.party_balance(conn, cust) == 968.0
    pv = trading.preview_totals([dict(qty=10, rate=100, disc_pct=10, gst_rate=12)], False, 5, 2, 30)
    assert float(pv["total"]) == 968.0
    inv2 = trading.edit_sale(conn, inv, cust, "2026-12-05", [dict(item_id=item, batch_id=b["id"], qty=10, rate=100, disc_pct=10)], td_pct=0, cd_pct=0, freight=0)
    assert trading.get_invoice(conn, inv2)["total"] == 1008.0
    assert not backup.integrity_report(conn)


def test_orders_and_challan(conn):
    from pharmadesk import orders, backup
    cust, sup, item = mk(conn)
    trading.create_purchase(conn, sup, "O1", "2026-12-01", [dict(item_id=item, batch_no="o1", expiry="03/28", qty=100, rate=20, mrp=40, sale_rate=25)])
    b = trading.available_batches(conn, item, "2026-12-05")[0]
    so = orders.create_order(conn, "SO", cust, "2026-12-05", [dict(item_id=item, qty=10, rate=25)])
    po = orders.create_order(conn, "PO", sup, "2026-12-05", [dict(item_id=item, qty=50, rate=20)])
    assert trading.available_batches(conn, item)[0]["qty"] == 100 and accounts.party_balance(conn, cust) == 0
    assert orders.get_order(conn, so)["doc_no"].startswith("SO/") and orders.get_order(conn, po)["doc_no"].startswith("PO/")
    with pytest.raises(BusinessError):
        orders.create_order(conn, "DC", cust, "2026-12-05", [dict(item_id=item, qty=5, rate=25)])
    dc = orders.create_order(conn, "DC", cust, "2026-12-05", [dict(item_id=item, qty=30, rate=25, batch_id=b["id"])])
    assert trading.available_batches(conn, item)[0]["qty"] == 70 and accounts.party_balance(conn, cust) == 0
    inv = orders.challan_to_sale(conn, dc, cust, "2026-12-06", [dict(item_id=item, batch_id=b["id"], qty=30, rate=25)])
    assert trading.available_batches(conn, item)[0]["qty"] == 70 and accounts.party_balance(conn, cust) > 0
    assert orders.get_order(conn, dc)["status"] == "CLOSED"
    dc2 = orders.create_order(conn, "DC", cust, "2026-12-06", [dict(item_id=item, qty=10, rate=25, batch_id=b["id"])])
    orders.cancel_order(conn, dc2)
    assert trading.available_batches(conn, item)[0]["qty"] == 70
    orders.cancel_order(conn, so)
    assert not backup.integrity_report(conn)


def test_tcs_schemes_finance(conn, tmp_path):
    from pharmadesk import finance, backup, govjson
    cust, sup, item = mk(conn)
    trading.create_purchase(conn, sup, "F1", "2026-12-01", [dict(item_id=item, batch_no="f1", expiry="03/28", qty=100, rate=20, mrp=40, sale_rate=25)])
    b = trading.available_batches(conn, item, "2026-12-05")[0]
    # TCS adds to the bill and the ledger
    inv = trading.create_sale(conn, cust, "2026-12-05", [dict(item_id=item, batch_id=b["id"], qty=10, rate=100)], tcs_pct=1)
    d = trading.get_invoice(conn, inv)
    assert d["tcs_amt"] == 11.2 and d["total"] == 1131 and accounts.party_balance(conn, cust) == 1131
    # dated scheme beats the plain offer only inside its dates
    masters.save_scheme(conn, dict(item_id=item, buy=10, free=3, from_date="2026-12-01", to_date="2026-12-31"))
    assert trading.best_scheme(conn, item, "2026-12-10") == (10, 3)
    assert trading.best_scheme(conn, item, "2027-01-10") == (6, 1)
    # cash book: cash sale shows, expense and contra move money
    finance.set_cash_opening(conn, 1000)
    trading.create_sale(conn, cust, "2026-12-06", [dict(item_id=item, batch_id=b["id"], qty=1, rate=100)], pay_mode="CASH")
    bank = finance.save_bank(conn, dict(name="HDFC", opening=5000))
    finance.add_voucher(conn, "EXP", "2026-12-06", 100, "Rent", from_acc="CASH")
    finance.add_voucher(conn, "CONTRA", "2026-12-06", 300, from_acc="CASH", to_acc=f"BANK:{bank}")
    op, rows, cl = finance.cash_book(conn, "2026-12-01", "2026-12-31", "CASH")
    assert op == 1000 and cl == 1000 + 112 - 100 - 300
    assert finance.cash_book(conn, "2026-12-01", "2026-12-31", f"BANK:{bank}")[2] == 5300
    # cheque return puts the bill back and adds the bank charge
    rc = accounts.save_receipt(conn, cust, "2026-12-07", 1131, "Cheque", "123", bank_id=bank)
    assert not accounts.pending_bills(conn, cust)
    finance.return_cheque(conn, rc, "2026-12-09", charge=250)
    assert accounts.party_balance(conn, cust) == 1131 + 250
    assert [p["pending"] for p in accounts.pending_bills(conn, cust)].count(1131) == 1
    with pytest.raises(BusinessError):
        finance.return_cheque(conn, rc, "2026-12-09")
    assert finance.cash_book(conn, "2026-12-01", "2026-12-31", f"BANK:{bank}")[2] == 5300
    assert finance.profit_and_loss(conn, "2026-12-01", "2026-12-31")[1][-1][0].startswith("NET PROFIT")
    finance.day_book(conn, "2026-12-01", "2026-12-31"); finance.deposit_slip  # callable
    # bulk edit
    ids = [r["id"] for r in masters.list_items(conn)]
    masters.bulk_update(conn, "items", ids, "sale_rate", "set", 50)
    masters.bulk_update(conn, "items", ids, "sale_rate", "pct_up", 10)
    assert all(abs(masters.get_item(conn, i)["sale_rate"] - 55) < 0.01 for i in ids)
    with pytest.raises(BusinessError):
        masters.bulk_update(conn, "items", ids, "name", "set", "x")
    # government files need pincode / GSTIN: they must explain what is missing, not crash
    with pytest.raises(BusinessError):
        govjson.einvoice_json(conn, "2026-12-01", "2026-12-31")
    assert not backup.integrity_report(conn)


def test_gov_files(conn, tmp_path):
    import json
    from pharmadesk import govjson
    cust, sup, item = mk(conn)
    conn.execute("UPDATE company SET gstin='33ABCDE1234F1Z5', address='12 Main St, Chennai 600001' WHERE id=1")
    conn.execute("UPDATE parties SET gstin='33PQRST5678G1Z2', pincode='600002' WHERE id=?", (cust,))
    conn.execute("UPDATE parties SET gstin='33LMNOP1111A1Z9' WHERE id=?", (sup,))
    conn.execute("UPDATE items SET hsn='3004' WHERE id=?", (item,))
    trading.create_purchase(conn, sup, "INV-007", "2026-12-01", [dict(item_id=item, batch_no="g1", expiry="03/28", qty=100, rate=20, mrp=40, sale_rate=25)])
    b = trading.available_batches(conn, item, "2026-12-05")[0]
    trading.create_sale(conn, cust, "2026-12-05", [dict(item_id=item, batch_id=b["id"], qty=20, rate=3000, disc_pct=0)], freight=50, tcs_pct=1)
    inv, skipped = govjson.einvoice_json(conn, "2026-12-01", "2026-12-31")
    assert not skipped and len(inv) == 1
    v = inv[0]["ValDtls"]; i = inv[0]["ItemList"][0]
    assert abs(v["AssVal"] + v["CgstVal"] + v["SgstVal"] + v["IgstVal"] - v["Discount"] + v["OthChrg"] + v["RndOffAmt"] - v["TotInvVal"]) < 0.011
    assert i["AssAmt"] == v["AssVal"] and inv[0]["BuyerDtls"]["Pin"] == 600002
    ew, sk = govjson.ewaybill_json(conn, "2026-12-01", "2026-12-31", vehicle_no="TN 01 AB 1234", distance=10)
    assert len(ew["billLists"]) == 1 and ew["billLists"][0]["vehicleNo"] == "TN01AB1234"
    f = tmp_path / "2b.json"
    f.write_text(json.dumps({"data": {"docdata": {"b2b": [{"ctin": "33LMNOP1111A1Z9", "trdnm": "ABC", "inv": [
        {"inum": "inv-007", "dt": "01-12-2026", "val": 2240, "txval": 2000, "igst": 0, "cgst": 120, "sgst": 120},
        {"inum": "X9", "dt": "02-12-2026", "val": 100, "txval": 90, "igst": 10, "cgst": 0, "sgst": 0}]}]}}}))
    cols, rows = govjson.compare_gstr2b(conn, str(f), "2026-12-01", "2026-12-31")
    st = sorted(r[0] for r in rows)
    assert st == ["Matched", "On portal only"], st


def test_purchase_import(conn, tmp_path):
    import openpyxl
    from pharmadesk import importer
    cust, sup, item = mk(conn)
    wb = openpyxl.Workbook(); ws = wb.active
    ws.append(["Product", "Batch No", "Exp", "Qty", "Free", "Rate", "MRP", "PTR", "Disc", "GST"])
    ws.append(["DOLO 650", "a9", "03/28", 100, 10, 18.5, 30, 22, 0, 12])
    ws.append(["Brand New Syrup", "n1", "11/27", 20, 0, 55, 90, 70, 5, 18])
    ws.append(["DOLO 650", "bad", "13/28", 10, 0, 18, 30, 22, 0, 12])
    ws.append(["Paradol 500", "p1", "01/28", 0, 0, 10, 20, 15, 0, 12])
    f = tmp_path / "bill.xlsx"; wb.save(f)
    headers, rows = importer.read_table(f)
    m = importer.auto_map(headers, "purchase")
    assert m["pur_rate"] == 5 and m["free_qty"] == 4 and m["sale_rate"] == 7 and m["item"] == 0
    prep = importer.prepare_purchase(conn, rows, m)
    assert [p[0] for p in prep] == ["ok", "new", "error", "error"]
    lines = importer.purchase_lines(conn, prep, True)
    assert len(lines) == 2 and lines[1]["item_id"]
    pid = trading.create_purchase(conn, sup, "XL-1", "2026-12-05", lines)
    assert trading.get_purchase(conn, pid)["total"] > 0
    assert len(trading.available_batches(conn, lines[1]["item_id"], "2026-12-05")) == 1
