"""Files for the GST portal: e-invoice JSON, e-way bill bulk JSON, and a GSTR-2B comparison.

These are built from the published JSON layouts and have NOT been tried against the live portal from here.
Try one invoice on the portal first; the portal tells you exactly which field it dislikes.
"""
import json
import re
from datetime import datetime

from .core import BusinessError, D, f2, fmt_date, r2

_PIN = re.compile(r"\b(\d{6})\b")


def _ddmmyyyy(iso):
    return datetime.strptime(iso, "%Y-%m-%d").strftime("%d/%m/%Y")


def _pin(*texts):
    for t in texts:
        m = _PIN.search(t or "")
        if m:
            return int(m.group(1))
    return None


def _clean(s, n=100):
    return re.sub(r"\s+", " ", (s or "").strip())[:n] or None


def _gstin_ok(g):
    return bool(re.fullmatch(r"\d{2}[A-Z]{5}\d{4}[A-Z][A-Z\d]Z[A-Z\d]", (g or "").strip().upper()))


def _party_block(p, label):
    pin = _pin(p.get("pincode"), p.get("address"))
    return pin


def _load(conn, d1, d2):
    co = dict(conn.execute("SELECT * FROM company WHERE id=1").fetchone())
    invs = conn.execute(
        "SELECT s.*, p.name AS pname, p.address AS paddr, p.city AS pcity, p.gstin AS pgstin, p.state_code AS pstate, p.pincode AS ppin "
        "FROM sales_invoices s JOIN parties p ON p.id=s.customer_id WHERE s.status='ACTIVE' AND s.inv_no NOT LIKE '%~edited%' "
        "AND s.date BETWEEN ? AND ? ORDER BY s.date, s.id", (d1, d2)).fetchall()
    return co, invs


def einvoice_json(conn, d1, d2):
    """-> (list of e-invoice objects, [(invoice no, why it was skipped)])"""
    co, invs = _load(conn, d1, d2)
    if not _gstin_ok(co.get("gstin")):
        raise BusinessError("Your own GSTIN in Settings is missing or not valid.")
    seller_pin = _pin(co.get("address"), co.get("city"))
    if not seller_pin:
        raise BusinessError("Put your 6-digit pincode inside the address in Settings > Company.")
    out, skipped = [], []
    for s in invs:
        if not _gstin_ok(s["pgstin"]):
            skipped.append((s["inv_no"], "customer has no valid GSTIN (e-invoice is for registered buyers only)")); continue
        bpin = _pin(s["ppin"], s["paddr"])
        if not bpin:
            skipped.append((s["inv_no"], "customer pincode missing (add it in Masters > Customers)")); continue
        lines = conn.execute(
            "SELECT l.*, i.name, i.hsn, b.batch_no, b.expiry FROM sales_lines l JOIN items i ON i.id=l.item_id "
            "JOIN batches b ON b.id=l.batch_id WHERE l.invoice_id=? ORDER BY l.id", (s["id"],)).fetchall()
        if any(not (l["hsn"] or "").strip() for l in lines):
            skipped.append((s["inv_no"], "a medicine has no HSN code")); continue
        items = []
        for n, l in enumerate(lines, 1):
            tot = D(l["qty"]) * D(l["rate"])
            items.append({
                "SlNo": str(n), "PrdDesc": _clean(l["name"], 300), "IsServc": "N", "HsnCd": l["hsn"].strip(),
                "BchDtls": {"Nm": l["batch_no"][:20], "ExpDt": _ddmmyyyy(l["expiry"][:7] + "-28" if len(l["expiry"]) == 7 else l["expiry"])},
                "Qty": l["qty"], "FreeQty": l["free_qty"] or 0, "Unit": "NOS", "UnitPrice": float(r2(l["rate"])),
                "TotAmt": float(r2(tot)), "Discount": float(r2(tot - D(l["taxable"]))), "AssAmt": l["taxable"], "GstRt": l["gst_rate"],
                "IgstAmt": l["igst"], "CgstAmt": l["cgst"], "SgstAmt": l["sgst"], "CesRt": 0, "CesAmt": 0,
                "TotItemVal": float(r2(D(l["taxable"]) + D(l["cgst"]) + D(l["sgst"]) + D(l["igst"])))})
        other = float(r2(D(s["freight"] or 0) + D(s["tcs_amt"] or 0)))
        out.append({
            "Version": "1.1",
            "TranDtls": {"TaxSch": "GST", "SupTyp": "B2B", "RegRev": "N", "IgstOnIntra": "N"},
            "DocDtls": {"Typ": "INV", "No": s["inv_no"], "Dt": _ddmmyyyy(s["date"])},
            "SellerDtls": {"Gstin": co["gstin"].strip().upper(), "LglNm": _clean(co["name"], 100), "Addr1": _clean(co["address"], 100) or "-",
                           "Loc": _clean(co["city"], 50) or "-", "Pin": seller_pin, "Stcd": co["state_code"]},
            "BuyerDtls": {"Gstin": s["pgstin"].strip().upper(), "LglNm": _clean(s["pname"], 100), "Pos": s["pstate"], "Addr1": _clean(s["paddr"], 100) or "-",
                          "Loc": _clean(s["pcity"], 50) or "-", "Pin": bpin, "Stcd": s["pstate"]},
            "ItemList": items,
            "ValDtls": {"AssVal": s["taxable"], "CgstVal": s["cgst"], "SgstVal": s["sgst"], "IgstVal": s["igst"], "CesVal": 0,
                        "Discount": s["cd_amt"] or 0, "OthChrg": other, "RndOffAmt": s["round_off"], "TotInvVal": s["total"]}})
    return out, skipped


def ewaybill_json(conn, d1, d2, transporter_id="", transporter_name="", vehicle_no="", distance=0, min_value=50000):
    """Bulk e-way bill file (upload on the e-way bill portal > Generate in bulk). Only invoices of `min_value` and above."""
    co, invs = _load(conn, d1, d2)
    if not _gstin_ok(co.get("gstin")):
        raise BusinessError("Your own GSTIN in Settings is missing or not valid.")
    seller_pin = _pin(co.get("address"), co.get("city"))
    if not seller_pin:
        raise BusinessError("Put your 6-digit pincode inside the address in Settings > Company.")
    bills, skipped = [], []
    for s in invs:
        if s["total"] < min_value:
            continue
        bpin = _pin(s["ppin"], s["paddr"])
        if not bpin:
            skipped.append((s["inv_no"], "customer pincode missing")); continue
        lines = conn.execute("SELECT l.*, i.name, i.hsn FROM sales_lines l JOIN items i ON i.id=l.item_id WHERE l.invoice_id=?", (s["id"],)).fetchall()
        if any(not (l["hsn"] or "").strip() for l in lines):
            skipped.append((s["inv_no"], "a medicine has no HSN code")); continue
        inter = bool(s["interstate"])
        rec = {
            "userGstin": co["gstin"].strip().upper(), "supplyType": "O", "subSupplyType": 1, "docType": "INV",
            "docNo": s["inv_no"], "docDate": _ddmmyyyy(s["date"]), "transType": 1,
            "fromGstin": co["gstin"].strip().upper(), "fromTrdName": _clean(co["name"], 100), "fromAddr1": _clean(co["address"], 120) or "-",
            "fromPlace": _clean(co["city"], 50) or "-", "fromPincode": seller_pin, "fromStateCode": int(co["state_code"]), "actFromStateCode": int(co["state_code"]),
            "toGstin": (s["pgstin"] or "URP").strip().upper() or "URP", "toTrdName": _clean(s["pname"], 100), "toAddr1": _clean(s["paddr"], 120) or "-",
            "toPlace": _clean(s["pcity"], 50) or "-", "toPincode": bpin, "toStateCode": int(s["pstate"]), "actToStateCode": int(s["pstate"]),
            "totalValue": s["taxable"], "cgstValue": s["cgst"], "sgstValue": s["sgst"], "igstValue": s["igst"], "cessValue": 0,
            "totInvValue": s["total"], "transporterId": transporter_id or "", "transporterName": transporter_name or "",
            "transDocNo": "", "transMode": 1 if (vehicle_no or "").strip() else 0, "transDistance": int(distance or 0),
            "vehicleNo": (vehicle_no or "").replace(" ", "").upper(), "vehicleType": "R",
            "itemList": [{"productName": _clean(l["name"], 100), "productDesc": _clean(l["name"], 100), "hsnCode": int(re.sub(r"\D", "", l["hsn"]) or 0),
                          "quantity": l["qty"] + (l["free_qty"] or 0), "qtyUnit": "NOS", "taxableAmount": l["taxable"],
                          "sgstRate": 0 if inter else l["gst_rate"] / 2, "cgstRate": 0 if inter else l["gst_rate"] / 2,
                          "igstRate": l["gst_rate"] if inter else 0, "cessRate": 0} for l in lines]}
        bills.append(rec)
    return {"version": "1.0.0621", "billLists": bills}, skipped


def write_json(obj, path):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(obj, f, indent=1, ensure_ascii=False)
    return path


# ------------------------------------------------------------ GSTR-2B comparison

def _norm_no(x):
    s = re.sub(r"[^A-Z0-9]", "", str(x or "").upper())
    return s.lstrip("0") or s


def read_gstr2b(path):
    """Portal's GSTR-2B JSON -> [{gstin, name, no, date, value, taxable, tax}]"""
    try:
        with open(path, encoding="utf-8-sig") as f:
            j = json.load(f)
    except (OSError, ValueError):
        raise BusinessError("This is not a readable JSON file. Download the GSTR-2B JSON from the GST portal.")
    data = j.get("data", j)
    b2b = (data.get("docdata") or data).get("b2b")
    if b2b is None:
        raise BusinessError("No B2B invoices found in this file. Is it the GSTR-2B JSON from the portal?")
    out = []
    for sup in b2b:
        for inv in sup.get("inv", []):
            tax = sum(float(inv.get(k) or 0) for k in ("igst", "cgst", "sgst", "cess"))
            out.append({"gstin": (sup.get("ctin") or "").upper(), "name": sup.get("trdnm") or "", "no": inv.get("inum"),
                        "date": inv.get("dt"), "value": float(inv.get("val") or 0), "taxable": float(inv.get("txval") or 0), "tax": tax})
    return out


def compare_gstr2b(conn, path, d1, d2):
    """Match portal invoices with your purchase bills by supplier GSTIN + bill number."""
    portal = read_gstr2b(path)
    books = conn.execute(
        "SELECT b.id, b.entry_no, b.bill_no, b.date, b.taxable, b.cgst+b.sgst+b.igst AS tax, b.total, p.name, UPPER(COALESCE(p.gstin,'')) AS gstin "
        "FROM purchase_bills b JOIN parties p ON p.id=b.supplier_id WHERE b.status='ACTIVE' AND b.entry_no NOT LIKE '%~edited%' "
        "AND b.date BETWEEN ? AND ?", (d1, d2)).fetchall()
    bk = {(r["gstin"], _norm_no(r["bill_no"])): r for r in books}
    seen, rows = set(), []
    for p in portal:
        k = (p["gstin"], _norm_no(p["no"]))
        b = bk.get(k)
        if not b:
            rows.append(["On portal only", p["name"] or p["gstin"], p["no"], p["date"], p["taxable"], round(p["tax"], 2), "", "Not in your purchase entries"])
            continue
        seen.add(k)
        diff_t = round(p["taxable"] - b["taxable"], 2); diff_x = round(p["tax"] - b["tax"], 2)
        if abs(diff_t) > 1 or abs(diff_x) > 1:
            rows.append(["Amount differs", b["name"], b["bill_no"], p["date"], p["taxable"], round(p["tax"], 2), f"books {b['taxable']:.2f} / {b['tax']:.2f}",
                         f"Taxable differs by {diff_t:+.2f}, tax by {diff_x:+.2f}"])
        else:
            rows.append(["Matched", b["name"], b["bill_no"], p["date"], p["taxable"], round(p["tax"], 2), "", ""])
    for k, b in bk.items():
        if k not in seen:
            rows.append(["In books only", b["name"], b["bill_no"], fmt_date(b["date"]), b["taxable"], round(b["tax"], 2), "",
                         "Supplier has not filed it (or GSTIN / bill no differs) - ITC at risk" if b["gstin"] else "Supplier has no GSTIN saved"])
    order = {"Amount differs": 0, "On portal only": 1, "In books only": 2, "Matched": 3}
    rows.sort(key=lambda r: (order[r[0]], r[1]))
    return ["Status", "Supplier", "Bill no", "Date", "Taxable", "GST", "Your books", "Note"], rows
