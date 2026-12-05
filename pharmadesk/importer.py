"""Bring data in from Shakthi G-Sales (or any software) via Excel / CSV / DBF files."""
import csv
import re
from datetime import date, datetime
from pathlib import Path

from .core import BusinessError, f2, parse_expiry, today_iso
from .db import transaction

KINDS = {
    "items": "Items / medicines",
    "customers": "Customers",
    "suppliers": "Suppliers",
    "stock": "Batch-wise stock",
    "outstanding_c": "Customer outstanding bills",
    "outstanding_s": "Supplier outstanding bills",
}

FIELDS = {
    "items": [("name", "Item name", True), ("pack", "Pack", False), ("hsn", "HSN", False), ("gst_rate", "GST %", False),
              ("mrp", "MRP", False), ("sale_rate", "PTR / Sale rate", False), ("pur_rate", "Purchase rate", False),
              ("scheme", "Scheme (e.g. 6+1)", False), ("company", "Company", False), ("schedule", "Schedule", False),
              ("min_stock", "Minimum stock", False), ("rack", "Rack", False)],
    "party": [("name", "Name", True), ("address", "Address", False), ("area", "Area", False), ("city", "City", False), ("gstin", "GSTIN", False),
              ("phone", "Phone", False), ("email", "Email", False), ("dl_no", "Drug licence no", False), ("credit_limit", "Credit limit", False),
              ("credit_days", "Credit days", False), ("state_code", "State code", False)],
    "stock": [("item", "Item name", True), ("batch_no", "Batch", True), ("expiry", "Expiry", True), ("qty", "Quantity", True),
              ("mrp", "MRP", False), ("sale_rate", "PTR / Sale rate", False), ("pur_rate", "Purchase rate", False),
              ("gst_rate", "GST %", False)],
    "purchase": [("item", "Medicine name", True), ("batch_no", "Batch", True), ("expiry", "Expiry", True), ("qty", "Quantity", True),
                 ("pur_rate", "Purchase rate", True), ("free_qty", "Free qty", False), ("mrp", "MRP", False), ("sale_rate", "PTR / Sale rate", False),
                 ("disc", "Discount %", False), ("gst_rate", "GST %", False), ("hsn", "HSN", False), ("pack", "Pack", False),
                 ("repl", "Replacement qty (added to free)", False),
                 ("inv_no", "Supplier bill no (whole bill)", False), ("inv_date", "Bill date (whole bill)", False), ("cd_pct", "Cash discount % (whole bill)", False)],
    "outstanding": [("party", "Party name", True), ("bill_no", "Bill no", False), ("date", "Bill date", False),
                    ("amount", "Pending amount", True)],
}
SYN = {
    "name": ["name", "item name", "itemname", "product", "product name", "description", "party name", "customer name", "supplier name", "customer", "supplier", "particulars", "ledger name"],
    "item": ["item", "item name", "itemname", "product", "product name", "description", "medicine"],
    "pack": ["pack", "packing", "unit", "pack size"], "hsn": ["hsn", "hsn code", "hsn/sac"],
    "gst_rate": ["gst", "gst %", "gst%", "gst rate", "tax", "tax %", "igst"],
    "mrp": ["mrp", "m.r.p", "m.r.p."], "sale_rate": ["ptr", "sale rate", "selling rate", "srate", "s.rate", "rate", "sales rate", "ptr rate"],
    "pur_rate": ["pur rate", "purchase rate", "prate", "p.rate", "cost", "ptd", "purchase price"],
    "scheme": ["scheme", "offer", "free scheme"], "company": ["company", "mfr", "manufacturer", "mfg", "make"],
    "schedule": ["schedule", "sch", "drug schedule"], "min_stock": ["min stock", "minimum", "min qty", "reorder", "min"],
    "rack": ["rack", "location", "shelf"], "address": ["address", "addr", "address1", "address 1"],
    "city": ["city", "place", "town"], "area": ["area", "locality", "location", "area name"], "email": ["email", "e-mail", "email id", "mail id", "emailid"], "gstin": ["gstin", "gst no", "gst number", "gstin/uin", "gst in"],
    "phone": ["phone", "mobile", "mobile no", "contact", "phone no", "cell"], "dl_no": ["dl no", "dl", "drug licence", "drug license", "dl number", "licence no"],
    "credit_limit": ["credit limit", "limit", "cr limit"], "credit_days": ["credit days", "days", "cr days"],
    "state_code": ["state code", "state", "statecode"],
    "batch_no": ["batch", "batch no", "batchno", "batch number"], "expiry": ["expiry", "exp", "exp date", "expiry date", "exp."],
    "qty": ["qty", "quantity", "stock", "closing", "closing stock", "balance", "cl stock", "bal qty"],
    "party": ["party", "party name", "customer", "customer name", "supplier", "supplier name", "name", "account", "particulars"],
    "bill_no": ["bill no", "bill", "invoice", "invoice no", "inv no", "bill number", "ref no", "voucher no"],
    "date": ["date", "bill date", "invoice date", "inv date", "dt"],
    "amount": ["amount", "pending", "outstanding", "balance", "pending amount", "bal", "due", "net amount", "bill amount"],
}


SYN_PURCHASE = {
    "pur_rate": ["pur rate", "purchase rate", "rate", "prate", "p.rate", "cost", "ptd", "net rate", "purchase price"],
    "sale_rate": ["ptr", "sale rate", "selling rate", "s.rate", "srate"],
    "free_qty": ["free", "free qty", "fq", "free quantity", "scheme qty", "bonus"],
    "disc": ["disc", "disc %", "discount", "disc%", "dis", "dis %", "discount %"],
    "qty": ["qty", "quantity", "billed qty", "pack qty", "bill qty"],
    "expiry": ["expiry", "exp", "exp date", "expdate", "expiry date", "exp."],
    "repl": ["repl", "replacement", "repl qty", "replacement qty"],
    "inv_no": ["invno", "inv no", "invoice no", "invoice number", "bill no", "bill number", "inv.no"],
    "inv_date": ["date", "inv date", "invoice date", "bill date", "invdate"],
    "cd_pct": ["cd%", "cd %", "cd", "cash discount", "cash disc", "cd per"],
}


def fields_for(kind):
    return FIELDS["party" if kind in ("customers", "suppliers") else "outstanding" if kind.startswith("outstanding") else kind]


def _norm(s):
    return re.sub(r"[^a-z0-9%.+/ ]", "", str(s or "").lower()).strip()


def read_table(path):
    """Returns (headers, rows) where rows are lists of plain Python values."""
    path = Path(path)
    ext = path.suffix.lower()
    try:    # trust what is inside the file, not its extension (suppliers often save .xlsx data as .xls)
        with open(path, "rb") as fh:
            magic = fh.read(8)
        if magic[:2] == b"PK":
            ext = ".xlsx"
        elif magic[:4] == b"\xd0\xcf\x11\xe0":
            ext = ".xls"
        elif ext in (".xls", ".xlsx", ".xlsm"):
            head = path.read_bytes()[:2000].lower()
            ext = ".html" if b"<table" in head or b"<html" in head else ".csv"
    except OSError:
        raise BusinessError("Cannot open the file. Is it open in Excel? Close it and try again.")
    if ext == ".html":
        import pandas as pd
        df = pd.read_html(str(path))[0]
        data = [list(df.columns)] + df.values.tolist()
        data = [[("" if (isinstance(c, float) and c != c) else c) for c in r] for r in data]
    elif ext in (".csv", ".txt", ".tsv"):
        for enc in ("utf-8-sig", "cp1252", "latin-1"):
            try:
                text = path.read_text(encoding=enc)
                break
            except UnicodeDecodeError:
                continue
        dialect = csv.Sniffer().sniff(text[:4000], delimiters=",;\t|") if text.strip() else csv.excel
        data = list(csv.reader(text.splitlines(), dialect))
    elif ext in (".xlsx", ".xlsm"):
        import openpyxl
        try:
            import io
            wb = openpyxl.load_workbook(io.BytesIO(path.read_bytes()), read_only=True, data_only=True)   # bytes, so the file name's extension is ignored
        except Exception:
            raise BusinessError("This Excel file cannot be read. Open it in Excel and use Save As .xlsx, then try again.")
        data = [list(r) for r in wb.worksheets[0].iter_rows(values_only=True)]
    elif ext == ".xls":
        import xlrd
        sh = xlrd.open_workbook(str(path)).sheet_by_index(0)
        data = [[sh.cell_value(r, c) for c in range(sh.ncols)] for r in range(sh.nrows)]
    elif ext == ".dbf":
        from dbfread import DBF
        t = DBF(str(path), load=True, ignore_missing_memofile=True, encoding="latin-1")
        data = [list(t.field_names)] + [[rec.get(f) for f in t.field_names] for rec in t]
    else:
        raise BusinessError("Unsupported file. Please use Excel (.xlsx / .xls), CSV or DBF.")
    data = [r for r in data if any(str(c).strip() not in ("", "None") for c in r)]
    if not data:
        raise BusinessError("The file is empty.")
    # header row = first row with at least 2 text cells
    hi = next((i for i, r in enumerate(data[:10]) if sum(isinstance(c, str) and c.strip() != "" for c in r) >= 2), 0)
    headers = [str(c).strip() if c is not None else "" for c in data[hi]]
    return headers, data[hi + 1:]


def auto_map(headers, kind):
    """Guess which file column is which field. Returns {field: column_index}."""
    norm = [_norm(h) for h in headers]
    used, out = set(), {}
    for key, _label, _req in fields_for(kind):
        cands = (SYN_PURCHASE if kind == "purchase" else {}).get(key) or SYN.get(key, [key])
        if kind.startswith("outstanding") and key == "party":
            cands = SYN["party"]
        hit = None
        for c in cands:  # exact first, then contains
            for i, h in enumerate(norm):
                if i not in used and h == c:
                    hit = i; break
            if hit is not None:
                break
        if hit is None:
            for c in cands:
                for i, h in enumerate(norm):
                    if i not in used and h and (c in h) and len(c) > 2:
                        hit = i; break
                if hit is not None:
                    break
        if hit is not None:
            out[key] = hit; used.add(hit)
    return out


def _num(v, default=0.0):
    if v in (None, ""):
        return default
    if isinstance(v, (int, float)):
        return float(v)
    s = re.sub(r"[^0-9.\-]", "", str(v).replace(",", ""))
    try:
        return float(s)
    except ValueError:
        return default


def _scheme(v):
    m = re.match(r"\s*(\d+)\s*[+/]\s*(\d+)", str(v or ""))
    return (int(m.group(1)), int(m.group(2))) if m else (0, 0)


def _date(v):
    if isinstance(v, datetime):
        return v.date().isoformat()
    if isinstance(v, date):
        return v.isoformat()
    s = str(v or "").strip()
    for fmt in ("%d/%m/%Y", "%d-%m-%Y", "%d.%m.%Y", "%Y-%m-%d", "%d/%m/%y", "%d-%m-%y", "%d-%b-%Y", "%d %b %Y"):
        try:
            return datetime.strptime(s[:11] if "%b" in fmt else s, fmt).date().isoformat()
        except ValueError:
            continue
    return None


def _expiry(v):
    if isinstance(v, (datetime, date)):
        return parse_expiry(f"{v.month:02d}/{v.year}")
    s = str(v or "").strip()
    d = _date(s) if re.search(r"\d{1,2}[-/.]\d{1,2}[-/.]\d{2,4}", s) else None
    if d:
        return parse_expiry(f"{d[5:7]}/{d[:4]}")
    return parse_expiry(s.replace("-", "/").replace(".", "/"))


def _get(row, mapping, key):
    i = mapping.get(key)
    return row[i] if i is not None and i < len(row) else None


def _txt(v):
    return "" if v is None else (str(int(v)) if isinstance(v, float) and v == int(v) else str(v)).strip()


def _prepare(conn, kind, rows, mapping):
    """Turn raw rows into (status, message, record) tuples. status: ok / dup / warn / error"""
    out = []
    for n, row in enumerate(rows, start=2):
        try:
            if kind == "items":
                name = _txt(_get(row, mapping, "name")).upper()
                if not name:
                    out.append(("skip", "", None)); continue
                b, f = _scheme(_get(row, mapping, "scheme"))
                sch = _txt(_get(row, mapping, "schedule")).upper().replace(" ", "")
                gst = _num(_get(row, mapping, "gst_rate"), 12)
                rec = dict(name=name, pack=_txt(_get(row, mapping, "pack")), hsn=_txt(_get(row, mapping, "hsn")),
                           gst_rate=gst, mrp=_num(_get(row, mapping, "mrp")), sale_rate=_num(_get(row, mapping, "sale_rate")),
                           pur_rate=_num(_get(row, mapping, "pur_rate")), scheme_buy=b, scheme_free=f,
                           company=_txt(_get(row, mapping, "company")), schedule=sch if sch in ("H", "H1", "X") else "",
                           min_stock=int(_num(_get(row, mapping, "min_stock"))), rack=_txt(_get(row, mapping, "rack")))
                exists = conn.execute("SELECT 1 FROM items WHERE name=?", (name,)).fetchone()
                out.append(("dup" if exists else ("warn" if gst not in (0, 5, 12, 18, 28) else "ok"),
                            "Already in software" if exists else (f"Unusual GST {gst:g}%" if gst not in (0, 5, 12, 18, 28) else ""), rec))
            elif kind in ("customers", "suppliers"):
                name = _txt(_get(row, mapping, "name")).upper()
                if not name:
                    out.append(("skip", "", None)); continue
                t = "C" if kind == "customers" else "S"
                gstin = _txt(_get(row, mapping, "gstin")).upper()
                st = _txt(_get(row, mapping, "state_code")) or (gstin[:2] if len(gstin) == 15 else "33")
                rec = dict(type=t, name=name, address=_txt(_get(row, mapping, "address")), city=_txt(_get(row, mapping, "city")), area=_txt(_get(row, mapping, "area")), email=_txt(_get(row, mapping, "email")),
                           gstin=gstin, phone=_txt(_get(row, mapping, "phone")), dl_no=_txt(_get(row, mapping, "dl_no")),
                           credit_limit=_num(_get(row, mapping, "credit_limit")), credit_days=int(_num(_get(row, mapping, "credit_days"))),
                           state_code=st[:2] if st.isdigit() else "33")
                exists = conn.execute("SELECT 1 FROM parties WHERE type=? AND name=?", (t, name)).fetchone()
                bad = gstin and len(gstin) != 15
                out.append(("dup" if exists else "warn" if bad else "ok", "Already in software" if exists else ("GSTIN is not 15 characters" if bad else ""), rec))
            elif kind == "stock":
                item = _txt(_get(row, mapping, "item")).upper()
                batch = _txt(_get(row, mapping, "batch_no")).upper()
                if not item and not batch:
                    out.append(("skip", "", None)); continue
                qty = int(_num(_get(row, mapping, "qty")))
                if qty <= 0:
                    out.append(("skip", "", None)); continue
                if not batch:
                    out.append(("error", f"Row {n}: {item} has no batch number", None)); continue
                exp = _expiry(_get(row, mapping, "expiry"))
                rec = dict(item=item, batch_no=batch, expiry=exp, qty=qty, mrp=_num(_get(row, mapping, "mrp")),
                           sale_rate=_num(_get(row, mapping, "sale_rate")), pur_rate=_num(_get(row, mapping, "pur_rate")),
                           gst_rate=_num(_get(row, mapping, "gst_rate"), 12))
                row_item = conn.execute("SELECT id FROM items WHERE name=?", (item,)).fetchone()
                dup = row_item and conn.execute("SELECT 1 FROM batches WHERE item_id=? AND batch_no=?", (row_item[0], batch)).fetchone()
                out.append(("dup" if dup else "warn" if not row_item else "ok", "Batch already exists" if dup else ("New item will be created" if not row_item else ""), rec))
            else:  # outstanding
                name = _txt(_get(row, mapping, "party")).upper()
                amt = _num(_get(row, mapping, "amount"))
                if not name or amt == 0:
                    out.append(("skip", "", None)); continue
                t = "C" if kind == "outstanding_c" else "S"
                p = conn.execute("SELECT id FROM parties WHERE type=? AND name=?", (t, name)).fetchone()
                if not p:
                    out.append(("error", f"Row {n}: party '{name}' not found - import parties first", None)); continue
                d = _date(_get(row, mapping, "date"))
                rec = dict(party_id=p[0], bill_no=_txt(_get(row, mapping, "bill_no")) or "OPENING", date=d or today_iso(), amount=abs(amt))
                out.append(("warn" if not d else "ok", "No bill date; today's date used" if not d else "", rec))
        except BusinessError as e:
            out.append(("error", f"Row {n}: {e}", None))
        except Exception as e:  # unreadable cell etc.
            out.append(("error", f"Row {n}: {e}", None))
    return out


def analyze(conn, kind, headers, rows, mapping):
    prep = _prepare(conn, kind, rows, mapping)
    c = {"ok": 0, "warn": 0, "dup": 0, "error": 0}
    notes = []
    for st, msg, _ in prep:
        if st in c:
            c[st] += 1
        if msg and st in ("error", "warn") and len(notes) < 30:
            notes.append(msg)
    return {"total": sum(c.values()), **c, "notes": notes}


def apply(conn, kind, rows, mapping, update_existing=False, stock_date=None):
    """Imports everything that is ok/warn in ONE transaction; if anything unexpected fails nothing is saved."""
    from . import masters, trading, accounts
    prep = _prepare(conn, kind, rows, mapping)
    stock_date = stock_date or today_iso()
    done = skipped = 0
    failed = []
    with transaction(conn):
        for st, msg, rec in prep:
            if st == "error":
                skipped += 1
                failed.append(msg)
                continue
            if st == "skip" or (st == "dup" and not update_existing):
                skipped += st == "dup"
                continue
            try:
                with transaction(conn):  # one bad row never spoils the rest
                    if _apply_one(conn, kind, st, rec, stock_date, masters, trading, accounts):
                        done += 1
                    else:
                        skipped += 1
            except BusinessError as e:
                skipped += 1
                failed.append(f"{rec.get('name') or rec.get('item') or rec.get('party_id')}: {e}")
    return {"imported": done, "skipped": skipped, "failed": failed[:50]}


def _apply_one(conn, kind, st, rec, stock_date, masters, trading, accounts):
    if kind == "items":
        data = dict(rec)
        data["mfr_id"] = masters.get_or_create_manufacturer(conn, data.pop("company")) if rec["company"] else None
        if st == "dup":
            data["id"] = conn.execute("SELECT id FROM items WHERE name=?", (rec["name"],)).fetchone()[0]
        masters.save_item(conn, data)
    elif kind in ("customers", "suppliers"):
        data = dict(rec)
        if st == "dup":
            data["id"] = conn.execute("SELECT id FROM parties WHERE type=? AND name=?", (rec["type"], rec["name"])).fetchone()[0]
        masters.save_party(conn, data)
    elif kind == "stock":
        if st == "dup":
            return False
        it = conn.execute("SELECT id FROM items WHERE name=?", (rec["item"],)).fetchone()
        gst = rec["gst_rate"] if rec["gst_rate"] in (0, 5, 12, 18, 28) else 12
        iid = it[0] if it else masters.save_item(conn, dict(name=rec["item"], gst_rate=gst, mrp=rec["mrp"],
                                                              sale_rate=rec["sale_rate"], pur_rate=rec["pur_rate"]))
        trading.add_opening_stock(conn, iid, rec["batch_no"], rec["expiry"][5:7] + "/" + rec["expiry"][2:4], rec["qty"], rec["mrp"], rec["sale_rate"], rec["pur_rate"], stock_date)
    else:
        accounts.add_opening_bill(conn, rec["party_id"], rec["bill_no"], rec["date"], rec["amount"])
    return True


TEMPLATES = {
    "stock": (["Item name", "Batch", "Expiry (MM/YY)", "Quantity", "MRP", "PTR / Sale rate", "Purchase rate", "GST %"],
              [["DOLO 650 TAB", "A1234", "03/28", 100, 33.5, 27.0, 22.5, 12], ["PARADOL 500 TAB", "B5678", "11/27", 250, 14.0, 11.0, 9.0, 12]]),
    "items": (["Item name", "Pack", "HSN", "GST %", "MRP", "PTR / Sale rate", "Purchase rate", "Scheme", "Company", "Schedule", "Minimum stock", "Rack"],
              [["DOLO 650 TAB", "15 TAB", "30049099", 12, 33.5, 27.0, 22.5, "6+1", "MICRO LABS", "", 50, "A1"]]),
}


def write_template(kind, path):
    """Write an empty Excel sheet with the right column headings (and example rows) for `kind`."""
    from openpyxl import Workbook
    from openpyxl.styles import Font
    heads, examples = TEMPLATES[kind]
    wb = Workbook(); ws = wb.active; ws.title = "Import"
    ws.append(heads)
    for r in examples:
        ws.append(r)
    for c in ws[1]:
        c.font = Font(bold=True)
    for i, h in enumerate(heads, 1):
        ws.column_dimensions[ws.cell(1, i).column_letter].width = max(14, len(h) + 4)
    wb.save(path)


# ------------------------------------------------------------ purchase bill from a file

def prepare_purchase(conn, rows, mapping):
    """-> [(status, message, rec)] status: ok (medicine exists) / new (medicine will be created) / error / skip"""
    from .core import fmt_expiry
    out = []
    for n, row in enumerate(rows, start=2):
        name = _txt(_get(row, mapping, "item")).upper()
        batch = _txt(_get(row, mapping, "batch_no")).upper()
        if not name and not batch:
            out.append(("skip", "", None)); continue
        try:
            if not name:
                raise BusinessError("Medicine name is empty.")
            if not batch:
                raise BusinessError("Batch is empty.")
            exp = _expiry(_get(row, mapping, "expiry"))
            qty = int(_num(_get(row, mapping, "qty")))
            rate = _num(_get(row, mapping, "pur_rate"))
            if qty <= 0:
                raise BusinessError("Quantity must be more than zero.")
            if rate <= 0:
                raise BusinessError("Purchase rate must be more than zero.")
            it = conn.execute("SELECT id, gst_rate, mrp, sale_rate, hsn, pack FROM items WHERE UPPER(name)=?", (name,)).fetchone()
            gst_in = _get(row, mapping, "gst_rate")
            gst = _num(gst_in, it["gst_rate"] if it else 12) if gst_in not in (None, "") else (it["gst_rate"] if it else 12)
            rec = dict(item_id=it["id"] if it else None, name=name, batch_no=batch, expiry=exp, qty=qty,
                       free_qty=int(_num(_get(row, mapping, "free_qty"))) + int(_num(_get(row, mapping, "repl"))), rate=rate,
                       mrp=_num(_get(row, mapping, "mrp"), it["mrp"] if it else 0) or (it["mrp"] if it else 0),
                       sale_rate=_num(_get(row, mapping, "sale_rate")) or (it["sale_rate"] if it else 0),
                       disc_pct=_num(_get(row, mapping, "disc")), gst_rate=float(gst),
                       hsn=_txt(_get(row, mapping, "hsn")) or (it["hsn"] if it else ""), pack=_txt(_get(row, mapping, "pack")) or (it["pack"] if it else ""))
            if gst not in (0, 5, 12, 18, 28):
                raise BusinessError(f"GST {gst:g}% is not a valid rate.")
            out.append(("ok" if it else "new", "" if it else "New medicine – will be added", rec))
        except BusinessError as e:
            out.append(("error", f"Row {n}: {e}", None))
    return out


def purchase_lines(conn, prepared, create_missing=True):
    """Turn the checked rows into purchase-bill lines, creating any new medicines. Errors are skipped (caller shows them)."""
    from . import masters
    lines = []
    with transaction(conn):
        for st, _msg, rec in prepared:
            if st not in ("ok", "new") or rec is None:
                continue
            iid = rec["item_id"]
            if iid is None:
                if not create_missing:
                    continue
                row = conn.execute("SELECT id FROM items WHERE UPPER(name)=?", (rec["name"],)).fetchone()   # created earlier in this same file
                iid = row["id"] if row else masters.save_item(conn, dict(name=rec["name"], gst_rate=rec["gst_rate"], hsn=rec["hsn"], pack=rec["pack"],
                                                                         mrp=rec["mrp"], sale_rate=rec["sale_rate"], pur_rate=rec["rate"]))
            lines.append(dict(item_id=iid, name=rec["name"], batch_no=rec["batch_no"], expiry=rec["expiry"], qty=rec["qty"], free_qty=rec["free_qty"],
                              rate=rec["rate"], mrp=rec["mrp"], sale_rate=rec["sale_rate"], disc_pct=rec["disc_pct"], gst_rate=rec["gst_rate"]))
    return lines


def purchase_meta(rows, mapping):
    """Whole-bill values found in the file (bill no, date, cash discount %) – taken from the first filled row."""
    meta = {}
    for key, fn in (("inv_no", _txt), ("inv_date", _date), ("cd_pct", _num)):
        if key not in mapping:
            continue
        for row in rows:
            v = _get(row, mapping, key)
            if v not in (None, ""):
                v = fn(v)
                if v not in (None, ""):
                    meta[key] = v
                    break
    return meta
