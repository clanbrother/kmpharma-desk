"""Import a complete Shakthi G-Sales history from its SQL Server backups (.bak), one file per financial year.

Everything is brought in:
  * Masters: manufacturers, salesmen, items (with scheme), customers, suppliers - every filled field.
  * Stock: batch-wise closing stock of the newest backup.
  * History (both years): sales invoices + items, purchase bills + items, sales/purchase returns + items,
    receipts/payments, and the full party ledger. Balances match Shakthi exactly.
  * Everything else Shakthi stores (purchase orders, sales orders, delivery challans, audit trail, HSN list, reports ...)
    is kept in full in the "Shakthi archive" so nothing is lost.
Passwords / login tables are deliberately NOT copied.
"""
import collections
import hashlib
import json
from datetime import date
from pathlib import Path

from .bakreader import Catalog
from .core import BusinessError, month_end_iso
from .db import transaction

SECRET_TABLES = {"ASPNETUSERS", "ASPNETROLES", "ASPNETUSERROLES", "ASPNETUSERCLAIMS", "ASPNETUSERLOGINS", "STATIC_PWD", "GSALES_SESSION",
                 "CONNECTIONS", "SYSDIAGRAMS", "__MIGRATIONHISTORY", "COMPANY_LOGO", "DSK_CLIENT", "WEB_USER_DELETE"}
MAPPED_TABLES = {"MST_TBL_ITEM", "MST_ACC_HEAD", "MST_TBL_MANUFACTURER", "MST_TBL_SALES_MAN", "TXN_STOCK_MAST", "SALES_MST_TBL",
                 "SALES_ITEM_DTL", "TXN_PURCH_MAST", "TXN_PURCH_ITEM_DTL", "SALES_RETURN_MST_TBL", "SALES_RETURN_ITEM_DTL",
                 "PURCH_RETURN_MST_TBL", "PURCH_RETURN_ITEM_DTL", "TXN_GLR_MAST"}
SECRET_FIELDS = {"EMAIL_PASSWORD", "SMTP_PASSWORD", "PASSWORD", "PWD", "INS"}
NOISE = {"VERSIONSTAMP"}


def _blank(v):
    return v in (None, "", 0, False, "None") or (isinstance(v, float) and v == 0)


def _extra(row, used):
    d = {k: v for k, v in row.items() if k not in used and k not in NOISE and k.upper() not in SECRET_FIELDS and not _blank(v)}
    return json.dumps(d, ensure_ascii=False) if d else None


def _s(v):
    return "" if v is None else str(v).strip()


def _f(v):
    try:
        return float(v or 0)
    except (TypeError, ValueError):
        return 0.0


def _d(v):
    return _s(v)[:10]


def _expiry(v):
    v = _s(v)
    if len(v) >= 7 and v[4] == "-":
        return month_end_iso(int(v[:4]), int(v[5:7]))
    return "2099-12-31"


class Importer:
    def __init__(self, conn, paths, progress=None):
        self.conn = conn
        self.say = progress or (lambda m, pct=None: None)
        self.rep = collections.Counter()
        self.notes = []
        cats = []
        for p in paths:
            self.say(f"Opening {Path(p).name} …", 2)
            c = Catalog(p)
            if not c.has("MST_TBL_ITEM") or not c.has("TXN_GLR_MAST"):
                raise BusinessError(f"{p} is not a Shakthi G-Sales database backup.")
            co = next(c.rows("COMPANY"), {})
            c.fy_start = _d(co.get("FY_SDATE")) or "0000-00-00"
            c.name = co.get("Company_Name")
            cats.append(c)
        cats.sort(key=lambda c: c.fy_start, reverse=True)      # newest first
        self.cats, self.cur = cats, cats[0]

    # ------------------------------------------------------------ helpers
    def x(self, sql, args=()):
        return self.conn.execute(sql, args)

    def run(self):
        with transaction(self.conn):
            self.tax = {r["TAX_CODE"]: r for r in self.cur.rows("MST_TBL_TAX")}
            self.area = {r["AREA_CODE"]: r["AREA_NAME"] for r in self.cur.rows("MST_TBL_AREA")}
            self.say("Company details …", 6); self.company()
            self.say("Companies, salesmen …", 8); self.manufacturers(); self.salesmen()
            self.say("Medicines …", 12); self.items()
            self.say("Customers and suppliers …", 18); self.parties()
            self.say("Batch-wise stock …", 24); self.stock()
            self.say("Sales, purchases and returns (the longest step) …", 30); self.history()
            self.say("Receipts, payments and party ledger …", 62); self.ledger_and_receipts()
            self.say("Matching outstanding bills …", 80); self._tie_pending()
            self.say("Saving everything else Shakthi stores (archive) …", 86); self.archive()
            self.say("Finishing …", 98)
        return dict(self.rep), self.notes

    def gst(self, code):
        t = self.tax.get(_s(code))
        if t:
            return _f(t.get("IGST")) or _f(t.get("CGST")) * 2
        try:
            return float(_s(code))
        except ValueError:
            return 12.0

    # ------------------------------------------------------------ masters
    def company(self):
        r = next(self.cur.rows("COMPANY"), None)
        if not r:
            return
        cur = dict(self.x("SELECT * FROM company WHERE id=1").fetchone())
        addr = ", ".join(_s(r.get(k)) for k in ("Address_1", "Address_2", "Address_3", "Address_4") if _s(r.get(k)))
        bank = " ".join(x for x in (_s(r.get("BANK_NAME")), "A/c " + _s(r.get("BANK_ACC_NO")) if _s(r.get("BANK_ACC_NO")) else "",
                                    "IFSC " + _s(r.get("BANK_IFSC_CODE")) if _s(r.get("BANK_IFSC_CODE")) else "") if x)
        new = dict(name=_s(r.get("Company_Name")), address=addr, city=_s(r.get("JURISDICTION")).title(), gstin=_s(r.get("GST_NO")),
                   phone=_s(r.get("Contact")), dl_no=_s(r.get("DL_NO")), email=_s(r.get("Email")), bank_details=bank)
        for k, v in new.items():
            if v and not _s(cur.get(k)):
                self.x(f"UPDATE company SET {k}=? WHERE id=1", (v,))

    def manufacturers(self):
        self.mfr = {}
        for c in self.cats:
            for r in c.rows("MST_TBL_MANUFACTURER"):
                code = _s(r["MFR_CODE"]); name = _s(r["MFR_NAME"]).upper() or _s(r["MFR_SHORT_NAME"]).upper()
                if not name or code in self.mfr:
                    continue
                row = self.x("SELECT id FROM manufacturers WHERE name=?", (name,)).fetchone()
                if row:
                    self.x("UPDATE manufacturers SET ext_code=COALESCE(ext_code,?) WHERE id=?", (code, row[0])); mid = row[0]
                else:
                    mid = self.x("INSERT INTO manufacturers(name,active,ext_code,extra) VALUES(?,?,?,?)",
                                 (name, 0 if r.get("ACTIVE_LOCK") else 1, code, _extra(r, {"MFR_CODE", "MFR_NAME"}))).lastrowid
                    self.rep["manufacturers"] += 1
                self.mfr[code] = mid

    def salesmen(self):
        self.sman = {}
        for c in self.cats:
            for r in c.rows("MST_TBL_SALES_MAN"):
                code = _s(r["AG_CODE"]); name = _s(r["AG_NAME"]).upper()
                if not name or code in self.sman:
                    continue
                row = self.x("SELECT id FROM salesmen WHERE name=?", (name,)).fetchone()
                if row:
                    sid = row[0]; self.x("UPDATE salesmen SET ext_code=? WHERE id=?", (code, sid))
                else:
                    sid = self.x("INSERT INTO salesmen(name,phone,active,ext_code,extra) VALUES(?,?,?,?,?)",
                                 (name, _s(r.get("OFF_PHONE")), 0 if r.get("ACTIVE_LOCK") else 1, code, _extra(r, {"AG_CODE", "AG_NAME", "OFF_PHONE"}))).lastrowid
                    self.rep["salesmen"] += 1
                self.sman[code] = sid

    def items(self):
        self.item = {}
        today = date.today().isoformat()
        sch = {}
        for r in sorted(self.cur.rows("SCHEME_MST"), key=lambda r: _s(r.get("START_DATE"))):
            end = _d(r.get("END_DATE"))
            if _f(r.get("FOR_QTY")) > 0 and _f(r.get("ISS_FREE")) > 0 and (not end or end >= today):
                sch[_s(r["ITM_CODE"])] = (int(_f(r["FOR_QTY"])), int(_f(r["ISS_FREE"])))
        used = {"ITM_CODE", "ITM_NAME", "PACKING", "COMD_CODE", "SALE_TAX_CODE", "MRP", "PTR", "SALE_RATE", "PUR_RATE", "MFR_CODE",
                "MIN_STK_HLDG_QTY", "MAX_STK_HLDG_QTY", "RACK_ID", "GEN_NAME", "FORM", "BARCODE", "ACTIVE_LOCK", "SCHEDULE_TYPE"}
        for c in self.cats:
            cur = c is self.cur
            for r in c.rows("MST_TBL_ITEM"):
                code = _s(r["ITM_CODE"])
                if code in self.item:
                    continue
                name = _s(r["ITM_NAME"]).upper()
                if not name:
                    continue
                if self.x("SELECT 1 FROM items WHERE name=?", (name,)).fetchone():
                    name = f"{name} ({code})"
                sched = _s(r.get("SCHEDULE_TYPE")).upper().replace(" ", "")
                b, f = sch.get(code, (0, 0))
                ptr = _f(r.get("PTR")) or _f(r.get("SALE_RATE"))
                iid = self.x(
                    "INSERT INTO items(name,mfr_id,pack,hsn,gst_rate,schedule,mrp,pur_rate,sale_rate,scheme_buy,scheme_free,min_stock,rack,active,"
                    "ext_code,generic_name,form,barcode,max_stock,extra) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (name, self.mfr.get(_s(r.get("MFR_CODE"))), _s(r.get("PACKING")), _s(r.get("COMD_CODE")), self.gst(r.get("SALE_TAX_CODE")),
                     sched if sched in ("H", "H1", "X") else "", _f(r.get("MRP")), _f(r.get("PUR_RATE")), ptr, b, f,
                     int(_f(r.get("MIN_STK_HLDG_QTY"))), _s(r.get("RACK_ID")) if _s(r.get("RACK_ID")) != "0" else "",
                     1 if cur and not r.get("ACTIVE_LOCK") else 0, code, _s(r.get("GEN_NAME")), _s(r.get("FORM")), _s(r.get("BARCODE")),
                     int(_f(r.get("MAX_STK_HLDG_QTY"))), _extra(r, used))).lastrowid
                self.item[code] = iid; self.rep["items"] += 1

    def parties(self):
        self.party, self.ptype = {}, {}
        used = {"ACC_CODE", "ACC_NAME", "ACC_TYPE", "ADDR1", "ADDR2", "PLACE", "CITY", "PINCODE", "OFF_PHONE", "EMAIL", "CONT_PER", "CONT_MOB", "AG_CODE",
                "DLNO_RET", "DLNO_WS", "PAN", "FSSA_REGNO", "CD_PER", "SALE_CR_DAYS", "PAY_CR_DAYS", "CR_LIMIT", "CAT_ID", "GST_NO", "AREA_CODE", "OPN_BAL", "OPN_CRDR_IND", "CONT_EMAIL"}
        for c in self.cats:
            for r in c.rows("MST_ACC_HEAD"):
                code = _s(r["ACC_CODE"]); t = {"Customer": "C", "Supplier": "S"}.get(_s(r.get("ACC_TYPE")))
                if not t or code in self.party:
                    continue
                name = _s(r["ACC_NAME"]).upper()
                if not name:
                    continue
                if self.x("SELECT 1 FROM parties WHERE type=? AND name=?", (t, name)).fetchone():
                    name = f"{name} ({code})"
                gstin = _s(r.get("GST_NO")).upper()
                area = self.area.get(r.get("AREA_CODE")) or _s(r.get("PLACE")).title()
                addr = ", ".join(x for x in (_s(r.get("ADDR1")), _s(r.get("ADDR2"))) if x)
                days = int(_f(r.get("SALE_CR_DAYS") if t == "C" else r.get("PAY_CR_DAYS")))
                pid = self.x(
                    "INSERT INTO parties(type,name,address,city,state_code,gstin,phone,dl_no,credit_limit,credit_days,salesman_id,give_free,active,area,email,"
                    "ext_code,pincode,pan,fssai,contact_person,mobile,cd_percent,category,extra) VALUES(?,?,?,?,?,?,?,?,?,?,?,1,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (t, name, addr, _s(r.get("CITY")).title(), gstin[:2] if len(gstin) == 15 else "33", gstin if len(gstin) == 15 else "",
                     _s(r.get("OFF_PHONE")) or _s(r.get("CONT_MOB")), _s(r.get("DLNO_RET")) or _s(r.get("DLNO_WS")), _f(r.get("CR_LIMIT")), days,
                     self.sman.get(_s(r.get("AG_CODE"))), 1 if c is self.cur else 0, area, _s(r.get("EMAIL")) or _s(r.get("CONT_EMAIL")),
                     code, _s(r.get("PINCODE")), _s(r.get("PAN")), _s(r.get("FSSA_REGNO")), _s(r.get("CONT_PER")), _s(r.get("CONT_MOB")),
                     _f(r.get("CD_PER")), _s(r.get("CAT_ID")), _extra(r, used | ({"GST_NO"} if len(gstin) == 15 else set())))).lastrowid
                self.party[code] = pid; self.ptype[code] = t
                self.rep["customers" if t == "C" else "suppliers"] += 1

    # ------------------------------------------------------------ stock
    def batch(self, code, bno, exp, mrp=0, pur=0, ptr=0):
        iid = self.item.get(_s(code))
        if iid is None:
            return None, None
        bno = _s(bno).upper() or "NA"
        row = self.x("SELECT id FROM batches WHERE item_id=? AND batch_no=?", (iid, bno)).fetchone()
        if row:
            return iid, row[0]
        bid = self.x("INSERT INTO batches(item_id,batch_no,expiry,mrp,pur_rate,sale_rate,qty) VALUES(?,?,?,?,?,?,0)",
                     (iid, bno, _expiry(exp), mrp, pur, ptr)).lastrowid
        return iid, bid

    def stock(self):
        n = neg = 0
        for r in self.cur.rows("TXN_STOCK_MAST"):
            q = sum(_f(r.get(k)) for k in ("OPN_QTY", "OPN_FREE", "OPN_REPL", "RCD_QTY", "RCD_FREE", "RCD_REPL")) \
                - sum(_f(r.get(k)) for k in ("SLD_QTY", "SLD_FREE", "SLD_REPL"))
            if q < 0:
                neg += 1
            if q <= 0:
                continue
            iid, bid = self.batch(r["ITM_CODE"], r["BAT_NO"], r.get("EXP_DATE"), _f(r.get("MRP")), _f(r.get("AVG_PUR_RATE")), _f(r.get("PTR")))
            if bid is None:
                continue
            q = int(round(q))
            self.x("UPDATE batches SET qty=qty+?, mrp=?, pur_rate=?, sale_rate=? WHERE id=?", (q, _f(r.get("MRP")), _f(r.get("AVG_PUR_RATE")), _f(r.get("PTR")) or _f(r.get("PTS")), bid))
            self.x("INSERT INTO stock_moves(date,item_id,batch_id,qty_in,doc_type,doc_no,narration) VALUES(?,?,?,?,?,?,?)",
                   (date.today().isoformat(), iid, bid, q, "OPEN", "IMPORT", "Opening stock imported from Shakthi"))
            n += 1
        self.rep["stock batches"] = n
        if neg:
            self.notes.append(f"{neg} batches had negative stock in Shakthi; they were set to zero.")

    # ------------------------------------------------------------ documents
    def _docs(self, mast, line, keyf, linekeyf):
        """Yield (catalog, header_row, [line rows]) once per document, newest backup wins."""
        seen = set()
        for c in self.cats:
            lines = collections.defaultdict(list)
            for l in c.rows(line):
                lines[linekeyf(l)].append(l)
            for h in c.rows(mast):
                k = keyf(h)
                if k in seen:
                    continue
                seen.add(k)
                yield c, h, lines.get(k, [])

    def _unique(self, table, col, base, fy):
        v = base
        if self.x(f"SELECT 1 FROM {table} WHERE {col}=?", (v,)).fetchone():
            v = f"{base}/{fy}"
        n = 2
        while self.x(f"SELECT 1 FROM {table} WHERE {col}=?", (v,)).fetchone():
            v = f"{base}/{fy}-{n}"; n += 1
        return v

    def history(self):
        self.sale_id, self.purch_id, self.ret_id = {}, {}, {}
        L = lambda r, *ks: sum(_f(r.get(k)) for k in ks)
        # ---- sales
        u = {"FY_YEAR", "INV_NO", "INV_DATE", "CUS_CODE", "INV_AMT", "BILL_ROUNDED", "AG_CODE", "BILL_TYPE"}
        for c, h, ls in self._docs("SALES_MST_TBL", "SALES_ITEM_DTL", lambda h: (_s(h["FY_YEAR"]), _s(h["INV_NO"])), lambda l: (_s(l["FY_YEAR"]), _s(l["INV_NO"]))):
            cust = self.party.get(_s(h["CUS_CODE"]))
            if cust is None:
                self.rep["sales skipped (customer missing)"] += 1; continue
            fy, no = _s(h["FY_YEAR"]), _s(h["INV_NO"])
            tx = L(h, "GOODS_VALUE")
            cg = sum(L(l, "CGST_TAX_AMT") for l in ls); sg = sum(L(l, "SGST_TAX_AMT", "UGST_TAX_AMT") for l in ls); ig = sum(L(l, "IGST_TAX_AMT") for l in ls)
            mode = "CASH" if "CASH" in _s(h.get("BILL_TYPE")).upper() else "CREDIT"
            iv = self.x(
                "INSERT INTO sales_invoices(inv_no,date,customer_id,salesman_id,pay_mode,interstate,taxable,cgst,sgst,igst,round_off,total,status,narration,ext_key,historical,extra) "
                "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,'ACTIVE',?,?,1,?)",
                (self._unique("sales_invoices", "inv_no", no, fy), _d(h["INV_DATE"]), cust, self.sman.get(_s(h.get("AG_CODE"))), mode, 1 if ig else 0,
                 sum(L(l, "TAXABLE_VALUE") for l in ls) or tx, cg, sg, ig, _f(h.get("BILL_ROUNDED")), _f(h.get("INV_AMT")), _s(h.get("INV_REMARK")),
                 f"{fy}|{no}", _extra(h, u))).lastrowid
            self.sale_id[(fy, no)] = iv; self.rep["sales invoices"] += 1
            if self.rep["sales invoices"] % 2000 == 0:
                self.say(f"Sales bills imported: {self.rep['sales invoices']:,} …", min(30 + self.rep["sales invoices"] // 1000, 55))
            for l in ls:
                iid, bid = self.batch(l["ITM_CODE"], l["BAT_NO"], l.get("EXP_DATE"), _f(l.get("MRP")), _f(l.get("PUR_RATE")), _f(l.get("PTR")))
                if bid is None:
                    self.rep["sale lines skipped (item missing)"] += 1; continue
                tv = _f(l.get("TAXABLE_VALUE")); cg1, sg1, ig1 = _f(l.get("CGST_TAX_AMT")), _f(l.get("SGST_TAX_AMT")) + _f(l.get("UGST_TAX_AMT")), _f(l.get("IGST_TAX_AMT"))
                self.x("INSERT INTO sales_lines(invoice_id,item_id,batch_id,qty,free_qty,rate,mrp,disc_pct,gst_rate,taxable,cgst,sgst,igst,amount,extra) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                       (iv, iid, bid, int(_f(l.get("SLD_QTY"))), int(_f(l.get("SLD_FREE"))), _f(l.get("SALE_RATE")), _f(l.get("MRP")), _f(l.get("TD_PER")),
                        self.gst(l.get("SALE_TAX_CODE")), tv, cg1, sg1, ig1, tv + cg1 + sg1 + ig1,
                        _extra(l, {"FY_YEAR", "INV_NO", "ITM_CODE", "BAT_NO", "EXP_DATE", "SLD_QTY", "SLD_FREE", "SALE_RATE", "MRP", "TD_PER", "TAXABLE_VALUE", "CGST_TAX_AMT", "SGST_TAX_AMT", "IGST_TAX_AMT"})))
                self.rep["sales lines"] += 1
        # ---- purchases
        u = {"FY_YEAR", "DOC_NO", "SUP_CODE", "INV_NO", "INV_DATE", "INV_AMT", "RND_AMT"}
        for c, h, ls in self._docs("TXN_PURCH_MAST", "TXN_PURCH_ITEM_DTL", lambda h: (_s(h["FY_YEAR"]), _s(h["DOC_NO"])), lambda l: (_s(l["FY_YEAR"]), _s(l["DOC_NO"]))):
            sup = self.party.get(_s(h["SUP_CODE"]))
            if sup is None:
                self.rep["purchases skipped (supplier missing)"] += 1; continue
            fy, no = _s(h["FY_YEAR"]), _s(h["DOC_NO"])
            cg = sum(L(l, "CGST_TAX_AMT") for l in ls); sg = sum(L(l, "SGST_TAX_AMT", "UGST_TAX_AMT") for l in ls); ig = sum(L(l, "IGST_TAX_AMT") for l in ls)
            pb = self.x(
                "INSERT INTO purchase_bills(entry_no,bill_no,date,supplier_id,interstate,taxable,cgst,sgst,igst,round_off,total,status,narration,ext_key,historical,extra) "
                "VALUES(?,?,?,?,?,?,?,?,?,?,?,'ACTIVE',?,?,1,?)",
                (self._unique("purchase_bills", "entry_no", no, fy), _s(h.get("INV_NO")) or no, _d(h["INV_DATE"]), sup, 1 if ig else 0,
                 sum(L(l, "TAXABLE_VALUE") for l in ls), cg, sg, ig, _f(h.get("RND_AMT")), _f(h.get("INV_AMT")), _s(h.get("PUR_REMARK")), f"{fy}|{no}", _extra(h, u))).lastrowid
            self.purch_id[(fy, no)] = pb; self.rep["purchase bills"] += 1
            for l in ls:
                iid, bid = self.batch(l["ITM_CODE"], l["BAT_NO"], l.get("EXP_DATE"), _f(l.get("MRP")), _f(l.get("PUR_RATE")), _f(l.get("PTR")))
                if bid is None:
                    self.rep["purchase lines skipped (item missing)"] += 1; continue
                tv = _f(l.get("TAXABLE_VALUE")); cg1, sg1, ig1 = _f(l.get("CGST_TAX_AMT")), _f(l.get("SGST_TAX_AMT")) + _f(l.get("UGST_TAX_AMT")), _f(l.get("IGST_TAX_AMT"))
                self.x("INSERT INTO purchase_lines(bill_id,item_id,batch_id,qty,free_qty,rate,mrp,disc_pct,gst_rate,taxable,cgst,sgst,igst,amount,extra) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                       (pb, iid, bid, int(_f(l.get("QTY"))), int(_f(l.get("FREE"))), _f(l.get("PUR_RATE")), _f(l.get("MRP")), _f(l.get("TD_PER")),
                        self.gst(l.get("PUR_TAX_CODE")), tv, cg1, sg1, ig1, tv + cg1 + sg1 + ig1,
                        _extra(l, {"FY_YEAR", "DOC_NO", "ITM_CODE", "BAT_NO", "EXP_DATE", "QTY", "FREE", "PUR_RATE", "MRP", "TD_PER", "TAXABLE_VALUE", "CGST_TAX_AMT", "SGST_TAX_AMT", "IGST_TAX_AMT"})))
                self.rep["purchase lines"] += 1
        # ---- returns
        for kind, mast, line, nocol, pcol, dcol, amtcol, qcol, rcol, tcol in (
                ("SR", "SALES_RETURN_MST_TBL", "SALES_RETURN_ITEM_DTL", "SR_NO", "CUS_CODE", "SR_DATE", "SR_AMT", "RTN_QTY", "SALE_RATE", "SALE_TAX_CODE"),
                ("PR", "PURCH_RETURN_MST_TBL", "PURCH_RETURN_ITEM_DTL", "PR_MEMO_NO", "SUP_CODE", "PR_DATE", "RET_PR_AMT", "RET_QTY", "RET_PUR_RATE", "RET_PUR_TAX_CODE")):
            for c, h, ls in self._docs(mast, line, lambda h: (_s(h["FY_YEAR"]), _s(h[nocol])), lambda l: (_s(l["FY_YEAR"]), _s(l[nocol]))):
                p = self.party.get(_s(h[pcol]))
                if p is None:
                    self.rep["returns skipped (party missing)"] += 1; continue
                fy, no = _s(h["FY_YEAR"]), _s(h[nocol])
                cg = sum(L(l, "CGST_TAX_AMT") for l in ls); sg = sum(L(l, "SGST_TAX_AMT", "UGST_TAX_AMT") for l in ls); ig = sum(L(l, "IGST_TAX_AMT") for l in ls)
                rid = self.x(
                    "INSERT INTO returns(kind,doc_no,date,party_id,interstate,restock,reason,taxable,cgst,sgst,igst,round_off,total,status,ext_key,historical,extra) VALUES(?,?,?,?,?,1,?,?,?,?,?,?,?,'ACTIVE',?,1,?)",
                    (kind, self._unique("returns", "doc_no", no, fy), _d(h[dcol]), p, 1 if ig else 0, _s(h.get("SR_REMARK") or h.get("PR_REMARK")),
                     sum(L(l, "TAXABLE_VALUE") for l in ls), cg, sg, ig, _f(h.get("BILL_ROUNDED")), _f(h.get(amtcol)), f"{kind}|{fy}|{no}",
                     _extra(h, {"FY_YEAR", nocol, pcol, dcol, amtcol, "BILL_ROUNDED"}))).lastrowid
                self.ret_id[(kind, fy, no)] = rid; self.rep["sales returns" if kind == "SR" else "purchase returns"] += 1
                for l in ls:
                    iid, bid = self.batch(l["ITM_CODE"], l["BAT_NO"], l.get("EXP_DATE"), _f(l.get("MRP")))
                    if bid is None:
                        continue
                    tv = _f(l.get("TAXABLE_VALUE")); cg1, sg1, ig1 = _f(l.get("CGST_TAX_AMT")), _f(l.get("SGST_TAX_AMT")), _f(l.get("IGST_TAX_AMT"))
                    self.x("INSERT INTO return_lines(return_id,item_id,batch_id,qty,rate,disc_pct,gst_rate,taxable,cgst,sgst,igst,amount,extra) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
                           (rid, iid, bid, int(_f(l.get(qcol))), _f(l.get(rcol)), _f(l.get("TD_PER")), self.gst(l.get(tcol)), tv, cg1, sg1, ig1, tv + cg1 + sg1 + ig1, _extra(l, {"FY_YEAR", nocol, "ITM_CODE", "BAT_NO", "EXP_DATE"})))

    # ------------------------------------------------------------ ledger, receipts, balances
    def ledger_and_receipts(self):
        RECEIPT_TYPES = {"Cash": "CASH", "Cheque": "CHEQUE", "FAReceipt": "CASH", "FAPayment": "CASH", "DBN Cash": "CASH", "CRN Cash": "CASH"}
        target = collections.defaultdict(float)
        opn = {}
        for r in self.cur.rows("MST_ACC_HEAD"):
            opn[_s(r["ACC_CODE"])] = _f(r.get("OPN_BAL")) * (1 if _s(r.get("OPN_CRDR_IND")) == "Debit" else -1)
        seen, rows = set(), []
        for c in self.cats:
            for r in c.rows("TXN_GLR_MAST"):
                acc = _s(r["GLR_ACC_CODE"])
                if acc not in self.party:
                    continue
                k = (_s(r["VCR_FY_YEAR"]), _s(r["VCR_REF_NO"]), r.get("SL_NO"), acc, _s(r["VCR_TYPE"]))
                if k in seen:
                    continue
                seen.add(k)
                rows.append((c is self.cur, r))
                if c is self.cur:
                    target[acc] += _f(r.get("DR_AMT")) - _f(r.get("CR_AMT"))
        imported = collections.defaultdict(float)
        self.linked = set(); self.lrow = {}
        credits = collections.defaultdict(list)     # party -> [(date, receipt_id, amount)]
        jv_net = collections.defaultdict(float)
        rows.sort(key=lambda t: (_d(t[1]["VCR_TXN_DATE"]), _s(t[1]["VCR_REF_NO"])))
        for _cur, r in rows:
            acc = _s(r["GLR_ACC_CODE"]); pid = self.party[acc]; t = self.ptype[acc]
            dr, cr = _f(r.get("DR_AMT")), _f(r.get("CR_AMT")); typ = _s(r["VCR_TYPE"]); fy, ref = _s(r["VCR_FY_YEAR"]), _s(r["VCR_REF_NO"])
            dt = _d(r["VCR_TXN_DATE"]); sign = 1 if t == "C" else -1      # sign*(dr-cr) = balance movement
            doc_type, doc_id, doc_no = "JV", 0, ref
            narr = typ
            if typ == "Sales" and (fy, _s(r.get("TXN_REF_NO")) or ref) in self.sale_id and t == "C":
                doc_type, doc_id = "SI", self.sale_id[(fy, _s(r.get("TXN_REF_NO")) or ref)]
                self.x("UPDATE sales_invoices SET total=? WHERE id=?", (dr - cr, doc_id)); doc_no = ref
            elif typ == "Purchase" and (fy, ref) in self.purch_id and t == "S":
                doc_type, doc_id = "PB", self.purch_id[(fy, ref)]
                self.x("UPDATE purchase_bills SET total=? WHERE id=?", (cr - dr, doc_id))
            elif typ == "Sales Return" and ("SR", fy, ref) in self.ret_id:
                doc_type, doc_id = "SR", self.ret_id[("SR", fy, ref)]; self.x("UPDATE returns SET total=? WHERE id=?", (cr - dr, doc_id))
            elif typ == "Purchase Return" and ("PR", fy, ref) in self.ret_id:
                doc_type, doc_id = "PR", self.ret_id[("PR", fy, ref)]; self.x("UPDATE returns SET total=? WHERE id=?", (dr - cr, doc_id))
            elif typ in RECEIPT_TYPES and sign * (cr - dr) > 0:
                amt = abs(cr - dr)
                kind = "RC" if t == "C" else "PY"
                rid = self.x("INSERT INTO receipts(kind,doc_no,date,party_id,amount,mode,ref,narration,status,ext_key,historical) VALUES(?,?,?,?,?,?,?,?,'ACTIVE',?,1)",
                             (kind, self._unique("receipts", "doc_no", f"{ref}", f"{fy}-{r.get('SL_NO')}"), dt, pid, amt, RECEIPT_TYPES[typ], _s(r.get("CLR_TYPE")), typ,
                              f"{fy}|{ref}|{r.get('SL_NO')}")).lastrowid
                doc_type, doc_id = kind, rid
                credits[pid].append((dt, rid, amt)); self.rep["receipts / payments"] += 1
            if doc_type in ("SI", "PB"):
                self.linked.add((doc_type, doc_id))
            if doc_type == "JV":
                jv_net[pid] += sign * (cr - dr)       # positive = reduces what is owed
                self.rep["journal / adjustment entries"] += 1
            if doc_type in ("SI", "PB", "SR", "PR") and (doc_type, doc_id) in self.lrow:
                self.x("UPDATE ledger SET debit=debit+?, credit=credit+? WHERE id=?", (dr, cr, self.lrow[(doc_type, doc_id)]))
                row = self.x("SELECT debit,credit FROM ledger WHERE id=?", (self.lrow[(doc_type, doc_id)],)).fetchone()
                net = {"SI": row[0] - row[1], "PB": row[1] - row[0], "SR": row[1] - row[0], "PR": row[0] - row[1]}[doc_type]
                tbl = {"SI": "sales_invoices", "PB": "purchase_bills", "SR": "returns", "PR": "returns"}[doc_type]
                self.x(f"UPDATE {tbl} SET total=? WHERE id=?", (net, doc_id))
            else:
                lid = self.x("INSERT INTO ledger(party_id,date,doc_type,doc_id,doc_no,debit,credit,narration) VALUES(?,?,?,?,?,?,?,?)", (pid, dt, doc_type, doc_id, doc_no, dr, cr, narr)).lastrowid
                if doc_type in ("SI", "PB", "SR", "PR"):
                    self.lrow[(doc_type, doc_id)] = lid
            imported[acc] += dr - cr
        # old bills whose ledger entry Shakthi no longer holds: they were settled long ago, so record them as billed + settled
        # (net zero, balances unchanged) to keep every document tied to the ledger
        for typ, tbl, pcol, nocol, sale in (("SI", "sales_invoices", "customer_id", "inv_no", True), ("PB", "purchase_bills", "supplier_id", "entry_no", False)):
            byparty = collections.defaultdict(list)
            for r in self.x(f"SELECT id,{pcol} p,date,total,{nocol} no FROM {tbl} WHERE status='ACTIVE'"):
                if (typ, r["id"]) not in self.linked:
                    byparty[r["p"]].append(r)
            for pid, lst in byparty.items():
                tot = sum(r["total"] for r in lst)
                rid = self.x("INSERT INTO receipts(kind,doc_no,date,party_id,amount,mode,ref,narration,status,ext_key,historical) VALUES(?,?,?,?,?,'ADJUST','Settled earlier',?,'ACTIVE',?,1)",
                             ("RC" if sale else "PY", f"HIST-{typ}-{pid}", min(r["date"] for r in lst), pid, tot,
                              "Old bills already settled in Shakthi (ledger entries no longer held there)", f"HIST|{typ}|{pid}")).lastrowid
                for r in lst:
                    self.x("INSERT INTO ledger(party_id,date,doc_type,doc_id,doc_no,debit,credit,narration) VALUES(?,?,?,?,?,?,?,?)",
                           (pid, r["date"], typ, r["id"], r["no"], r["total"] if sale else 0, 0 if sale else r["total"], "Imported history"))
                    self.x("INSERT INTO ledger(party_id,date,doc_type,doc_id,doc_no,debit,credit,narration) VALUES(?,?,?,?,?,?,?,?)",
                           (pid, r["date"], "JV", 0, r["no"], 0 if sale else r["total"], r["total"] if sale else 0, "Settled (history)"))
                    self.x("INSERT INTO alloc(receipt_id,doc_type,doc_id,amount) VALUES(?,?,?,?)", (rid, typ, r["id"], r["total"]))
                    self.linked.add((typ, r["id"]))
                self.rep["old settled bills"] += len(lst)
        # balance brought forward so every balance equals Shakthi's closing balance
        diff_total = 0.0
        for acc, pid in self.party.items():
            t = self.ptype[acc]
            want = opn.get(acc, 0.0) + target.get(acc, 0.0)           # Shakthi closing (debit +)
            bf = want - imported.get(acc, 0.0)                         # debit +
            if abs(bf) < 0.005:
                continue
            diff_total += abs(bf)
            owed = bf if t == "C" else -bf                             # + = party owes us (C) / we owe party (S)
            if owed > 0:
                obid = self.x("INSERT INTO opening_bills(party_id,bill_no,date,amount) VALUES(?,?,?,?)", (pid, "B/F", "2020-03-31", owed)).lastrowid
                self.x("INSERT INTO ledger(party_id,date,doc_type,doc_id,doc_no,debit,credit,narration) VALUES(?,?,?,?,?,?,?,?)",
                       (pid, "2020-03-31", "OB", obid, "B/F", owed if t == "C" else 0, owed if t == "S" else 0, "Balance brought forward from Shakthi"))
            else:
                self.x("INSERT INTO ledger(party_id,date,doc_type,doc_id,doc_no,debit,credit,narration) VALUES(?,?,?,?,?,?,?,?)",
                       (pid, "2020-03-31", "JV", 0, "B/F", 0 if t == "C" else -owed, -owed if t == "C" else 0, "Advance brought forward from Shakthi"))
                jv_net[pid] += -owed
            self.rep["balances brought forward"] += 1
        self.settle_bills(credits, jv_net)

    def settle_bills(self, credits, jv_net):
        """Shakthi does not keep bill-by-bill settlement in a usable form, so receipts are applied oldest bill first
        (the normal way a distributor ages debtors). Total pending always equals the ledger balance."""
        for pid in set(self.party.values()):
            t = "C" if self.x("SELECT type FROM parties WHERE id=?", (pid,)).fetchone()[0] == "C" else "S"
            if t == "C":
                docs = [("SI", r[0], r[1], r[2]) for r in self.x("SELECT id,date,total FROM sales_invoices WHERE customer_id=? AND status='ACTIVE'", (pid,))]
            else:
                docs = [("PB", r[0], r[1], r[2]) for r in self.x("SELECT id,date,total FROM purchase_bills WHERE supplier_id=? AND status='ACTIVE'", (pid,))]
            docs += [("OB", r[0], r[1], r[2]) for r in self.x("SELECT id,date,amount FROM opening_bills WHERE party_id=?", (pid,))]
            done = {(r[0], r[1]): r[2] for r in self.x("SELECT doc_type,doc_id,SUM(amount) FROM alloc GROUP BY doc_type,doc_id")}
            docs = [(a, b, c, d - done.get((a, b), 0.0)) for a, b, c, d in docs]
            docs = [d for d in docs if d[3] > 0.004]
            docs.sort(key=lambda d: (d[2], d[1]))
            srcs = sorted(credits.get(pid, []))
            # returns / discounts / adjustments also settle bills: one adjustment receipt carries them
            other = self.x("SELECT COALESCE(SUM(credit-debit),0) FROM ledger WHERE party_id=? AND doc_type IN ('SR','PR','JV') AND COALESCE(narration,'') NOT LIKE 'Settled (history)%'", (pid,)).fetchone()[0]
            other = other if t == "C" else -other
            if t == "C" and other > 0 or t == "S" and other > 0:
                aid = self.x("INSERT INTO receipts(kind,doc_no,date,party_id,amount,mode,ref,narration,status,ext_key,historical) VALUES(?,?,?,?,?,'ADJUST',?,?,'ACTIVE',?,1)",
                             ("RC" if t == "C" else "PY", f"ADJ-{pid}", "2020-03-31", pid, other, "Returns, discounts & adjustments",
                              "Credit notes, returns, discounts and adjustments settled against bills (from Shakthi)", f"ADJ|{pid}")).lastrowid
                srcs.append(("2020-03-31", aid, other))
            si = 0; left = srcs[0][2] if srcs else 0
            for typ, did, _dt, amt in docs:
                need = amt
                while need > 0.004 and si < len(srcs):
                    use = min(need, left)
                    if use > 0.004:
                        self.x("INSERT INTO alloc(receipt_id,doc_type,doc_id,amount) VALUES(?,?,?,?)", (srcs[si][1], typ, did, round(use, 2)))
                    need -= use; left -= use
                    if left <= 0.004:
                        si += 1; left = srcs[si][2] if si < len(srcs) else 0

    def _tie_pending(self):
        from .accounts import pending_bills, party_balance
        for pid in set(self.party.values()):
            bal = party_balance(self.conn, pid)
            pend = sum(b["pending"] for b in pending_bills(self.conn, pid))
            if bal - pend > 0.005:
                self.x("INSERT INTO opening_bills(party_id,bill_no,date,amount) VALUES(?,?,?,?)", (pid, "OTHER DEBITS", "2026-04-01", round(bal - pend, 2)))
                self.rep["other-debit balances"] += 1

    # ------------------------------------------------------------ everything else
    def archive(self):
        seen = set(); n = collections.Counter()
        for c in self.cats:
            fy = c.fy_start[:4] + "-" + str(int(c.fy_start[:4]) + 1)[2:] if c.fy_start[:4].isdigit() else ""
            for tid, name in c.tables.items():
                up = name.upper()
                if up in SECRET_TABLES or up in MAPPED_TABLES:
                    continue
                for r in c.rows(name):
                    d = {k: v for k, v in r.items() if k not in NOISE and k.upper() not in SECRET_FIELDS and not _blank(v)}
                    if not d:
                        continue
                    js = json.dumps(d, ensure_ascii=False, sort_keys=True)
                    h = hashlib.md5((up + js).encode()).digest()
                    if h in seen:
                        continue
                    seen.add(h)
                    self.x("INSERT INTO shakthi_archive(tbl,fy,data) VALUES(?,?,?)", (up, fy, js)); n[up] += 1
        self.rep["archived records"] = sum(n.values()); self.rep["archived tables"] = len(n)


def import_backups(conn, paths, progress=None):
    imp = Importer(conn, paths, progress)
    return imp.run()


BUSINESS_TABLES = ["alloc", "receipts", "ledger", "opening_bills", "return_lines", "returns", "sales_lines", "sales_invoices",
                   "purchase_lines", "purchase_bills", "stock_moves", "batches", "items", "manufacturers", "parties", "salesmen",
                   "shakthi_archive", "audit_log", "counters"]


def has_business_data(conn) -> bool:
    return any(conn.execute(f"SELECT 1 FROM {t} LIMIT 1").fetchone() for t in ("items", "parties", "sales_invoices", "purchase_bills", "batches"))


def reset_business_data(conn):
    """Empties medicines, parties, stock, bills and accounts (company, settings and the admin login are kept)."""
    with transaction(conn):
        for t in BUSINESS_TABLES:
            conn.execute(f"DELETE FROM {t}")
