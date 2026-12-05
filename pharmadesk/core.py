"""Shared helpers: money maths, GST, dates, document numbers."""
import calendar
import re
from datetime import date, datetime
from decimal import ROUND_HALF_UP, Decimal

from .db import transaction  # noqa: F401  (re-exported)

STATES = {
    "01": "Jammu & Kashmir", "02": "Himachal Pradesh", "03": "Punjab", "04": "Chandigarh",
    "05": "Uttarakhand", "06": "Haryana", "07": "Delhi", "08": "Rajasthan", "09": "Uttar Pradesh",
    "10": "Bihar", "11": "Sikkim", "12": "Arunachal Pradesh", "13": "Nagaland", "14": "Manipur",
    "15": "Mizoram", "16": "Tripura", "17": "Meghalaya", "18": "Assam", "19": "West Bengal",
    "20": "Jharkhand", "21": "Odisha", "22": "Chhattisgarh", "23": "Madhya Pradesh", "24": "Gujarat",
    "26": "Dadra & Nagar Haveli and Daman & Diu", "27": "Maharashtra", "29": "Karnataka", "30": "Goa",
    "31": "Lakshadweep", "32": "Kerala", "33": "Tamil Nadu", "34": "Puducherry",
    "35": "Andaman & Nicobar", "36": "Telangana", "37": "Andhra Pradesh", "38": "Ladakh",
}
GST_RATES = [0, 5, 12, 18, 28]
PAY_MODES = ["CREDIT", "CASH", "UPI", "CHEQUE", "NEFT"]


class BusinessError(Exception):
    """A problem the user can fix (shown as a plain message)."""


def D(x) -> Decimal:
    if x is None or x == "":
        return Decimal("0")
    return x if isinstance(x, Decimal) else Decimal(str(x))


def r2(x) -> Decimal:
    return D(x).quantize(Decimal("0.01"), ROUND_HALF_UP)


def f2(x) -> float:
    return float(r2(x))


def today_iso() -> str:
    return date.today().isoformat()


def fy_of(date_iso: str) -> str:
    y, m = int(date_iso[:4]), int(date_iso[5:7])
    start = y if m >= 4 else y - 1
    return f"{start % 100:02d}-{(start + 1) % 100:02d}"


def fy_range(date_iso: str):
    y, m = int(date_iso[:4]), int(date_iso[5:7])
    start = y if m >= 4 else y - 1
    return f"{start}-04-01", f"{start + 1}-03-31"


def month_end_iso(year: int, month: int) -> str:
    return f"{year:04d}-{month:02d}-{calendar.monthrange(year, month)[1]:02d}"


def parse_expiry(text: str) -> str:
    """'03/27', '3/2027', '03-27', '0327' -> '2027-03-31'."""
    t = (text or "").strip()
    m = re.fullmatch(r"(\d{1,2})\s*[/\-.]?\s*(\d{2}|\d{4})", t)
    if not m:
        raise BusinessError("Expiry must look like MM/YY, for example 03/27.")
    mo, yr = int(m.group(1)), int(m.group(2))
    if yr < 100:
        yr += 2000
    if not 1 <= mo <= 12:
        raise BusinessError("Expiry month must be between 01 and 12.")
    return month_end_iso(yr, mo)


def fmt_expiry(iso: str) -> str:
    return f"{iso[5:7]}/{iso[2:4]}" if iso else ""


def fmt_date(iso: str) -> str:
    return f"{iso[8:10]}-{iso[5:7]}-{iso[:4]}" if iso else ""


def days_between(a_iso: str, b_iso: str) -> int:
    return (datetime.fromisoformat(b_iso) - datetime.fromisoformat(a_iso)).days


def indian(x, places=2) -> str:
    """12345678.5 -> '1,23,45,678.50'."""
    d = r2(x) if places == 2 else D(x)
    neg = d < 0
    s = f"{abs(d):.{places}f}"
    whole, _, frac = s.partition(".")
    if len(whole) > 3:
        head, tail = whole[:-3], whole[-3:]
        parts = []
        while len(head) > 2:
            parts.insert(0, head[-2:])
            head = head[:-2]
        if head:
            parts.insert(0, head)
        whole = ",".join(parts + [tail])
    out = whole + ("." + frac if places else "")
    return "-" + out if neg else out


_ONES = ["", "One", "Two", "Three", "Four", "Five", "Six", "Seven", "Eight", "Nine", "Ten", "Eleven",
         "Twelve", "Thirteen", "Fourteen", "Fifteen", "Sixteen", "Seventeen", "Eighteen", "Nineteen"]
_TENS = ["", "", "Twenty", "Thirty", "Forty", "Fifty", "Sixty", "Seventy", "Eighty", "Ninety"]


def _below_1000(n: int) -> str:
    words = []
    if n >= 100:
        words.append(_ONES[n // 100] + " Hundred")
        n %= 100
    if n >= 20:
        words.append(_TENS[n // 10] + (" " + _ONES[n % 10] if n % 10 else ""))
    elif n:
        words.append(_ONES[n])
    return " ".join(words)


def amount_in_words(amount) -> str:
    total = r2(amount)
    rupees, paise = int(total), int((total - int(total)) * 100)
    if rupees == 0 and paise == 0:
        return "Zero Rupees Only"
    parts = []
    for div, label in ((10_000_000, "Crore"), (100_000, "Lakh"), (1000, "Thousand")):
        if rupees >= div:
            parts.append(_below_1000(rupees // div) + " " + label)
            rupees %= div
    if rupees:
        parts.append(_below_1000(rupees))
    text = "Rupees " + " ".join(parts) if parts else ""
    if paise:
        text += (" and " if text else "") + _below_1000(paise) + " Paise"
    return text.strip() + " Only"


def is_interstate(company_state: str, party_state: str) -> bool:
    return bool(party_state) and bool(company_state) and party_state != company_state


def calc_line(qty, rate, disc_pct, gst_rate, interstate: bool) -> dict:
    """Tax-exclusive line maths used everywhere (sales, purchase, returns)."""
    taxable = r2(D(qty) * D(rate) * (Decimal(100) - D(disc_pct)) / Decimal(100))
    gst = D(gst_rate)
    if interstate:
        cgst = sgst = Decimal("0")
        igst = r2(taxable * gst / Decimal(100))
    else:
        cgst = sgst = r2(taxable * gst / Decimal(200))
        igst = Decimal("0")
    return {
        "taxable": taxable, "cgst": cgst, "sgst": sgst, "igst": igst,
        "amount": taxable + cgst + sgst + igst,
    }


def totals_of(lines: list) -> dict:
    taxable = sum((x["taxable"] for x in lines), Decimal("0"))
    cgst = sum((x["cgst"] for x in lines), Decimal("0"))
    sgst = sum((x["sgst"] for x in lines), Decimal("0"))
    igst = sum((x["igst"] for x in lines), Decimal("0"))
    gross = taxable + cgst + sgst + igst
    total = gross.quantize(Decimal("1"), ROUND_HALF_UP)
    return {
        "taxable": r2(taxable), "cgst": r2(cgst), "sgst": r2(sgst), "igst": r2(igst),
        "round_off": r2(total - gross), "total": r2(total),
    }


def eff_disc(disc_pct, td_pct=0):
    """Line discount combined with the bill's trade discount (both come off the rate before GST)."""
    if not td_pct:
        return disc_pct or 0
    return float(Decimal(100) - (Decimal(100) - D(disc_pct or 0)) * (Decimal(100) - D(td_pct)) / Decimal(100))


def bill_totals(lines: list, cd_pct=0, freight=0, tcs_pct=0) -> dict:
    """Totals with bill-level cash discount (taken off the amount payable) and freight (added after tax)."""
    taxable = sum((x["taxable"] for x in lines), Decimal("0"))
    cgst = sum((x["cgst"] for x in lines), Decimal("0"))
    sgst = sum((x["sgst"] for x in lines), Decimal("0"))
    igst = sum((x["igst"] for x in lines), Decimal("0"))
    gross = taxable + cgst + sgst + igst
    cd_amt = r2(gross * D(cd_pct or 0) / Decimal(100))
    pre = gross - cd_amt + D(freight or 0)
    tcs_amt = r2(pre * D(tcs_pct or 0) / Decimal(100))
    raw = pre + tcs_amt
    total = raw.quantize(Decimal("1"), ROUND_HALF_UP)
    return {"taxable": r2(taxable), "cgst": r2(cgst), "sgst": r2(sgst), "igst": r2(igst), "cd_amt": cd_amt, "tcs_amt": tcs_amt,
            "freight": r2(D(freight or 0)), "round_off": r2(total - raw), "total": r2(total)}


def next_number(conn, kind: str, date_iso: str) -> str:
    """e.g. S/26-27/00001. Numbers restart each financial year."""
    fy = fy_of(date_iso)
    key = f"{kind}-{fy}"
    row = conn.execute("SELECT value FROM counters WHERE key=?", (key,)).fetchone()
    n = (row["value"] if row else 0) + 1
    conn.execute(
        "INSERT INTO counters(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
        (key, n),
    )
    return f"{kind}/{fy}/{n:05d}"


def audit(conn, action: str, detail: str = "") -> None:
    conn.execute("INSERT INTO audit_log(action, detail) VALUES(?,?)", (action, detail))
