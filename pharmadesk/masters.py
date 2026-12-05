"""Masters: company, customers, suppliers, items, salesmen, manufacturers."""
import csv
import sqlite3

from .core import BusinessError, GST_RATES, audit, f2, parse_expiry, today_iso
from .db import transaction

# ----------------------------------------------------------------- company


def get_company(conn) -> dict:
    return dict(conn.execute("SELECT * FROM company WHERE id=1").fetchone())


def save_company(conn, data: dict) -> None:
    cols = ["name", "address", "city", "state_code", "gstin", "phone", "dl_no", "email",
            "bank_details", "terms"]
    if not (data.get("name") or "").strip():
        raise BusinessError("Company name is required.")
    gstin = (data.get("gstin") or "").strip().upper()
    if gstin and len(gstin) != 15:
        raise BusinessError("GSTIN must be 15 characters.")
    data = {**data, "gstin": gstin}
    with transaction(conn):
        conn.execute(
            "UPDATE company SET " + ",".join(f"{c}=?" for c in cols) + " WHERE id=1",
            [data.get(c, "") for c in cols],
        )


# --------------------------------------------------------- simple masters


def list_salesmen(conn, active_only=True):
    q = "SELECT * FROM salesmen" + (" WHERE active=1" if active_only else "") + " ORDER BY name"
    return [dict(r) for r in conn.execute(q)]


def save_salesman(conn, data: dict) -> int:
    name = (data.get("name") or "").strip()
    if not name:
        raise BusinessError("Salesman name is required.")
    with transaction(conn):
        try:
            if data.get("id"):
                conn.execute("UPDATE salesmen SET name=?, phone=?, active=? WHERE id=?",
                             (name, data.get("phone", ""), int(data.get("active", 1)), data["id"]))
                return data["id"]
            cur = conn.execute("INSERT INTO salesmen(name, phone) VALUES(?,?)",
                               (name, data.get("phone", "")))
            return cur.lastrowid
        except sqlite3.IntegrityError:
            raise BusinessError(f"A salesman named '{name}' already exists.")


def list_manufacturers(conn, active_only=True):
    q = "SELECT * FROM manufacturers" + (" WHERE active=1" if active_only else "") + " ORDER BY name"
    return [dict(r) for r in conn.execute(q)]


def save_manufacturer(conn, data: dict) -> int:
    name = (data.get("name") or "").strip()
    if not name:
        raise BusinessError("Manufacturer name is required.")
    with transaction(conn):
        try:
            if data.get("id"):
                conn.execute("UPDATE manufacturers SET name=?, active=? WHERE id=?",
                             (name, int(data.get("active", 1)), data["id"]))
                return data["id"]
            return conn.execute("INSERT INTO manufacturers(name) VALUES(?)", (name,)).lastrowid
        except sqlite3.IntegrityError:
            raise BusinessError(f"A manufacturer named '{name}' already exists.")


def get_or_create_manufacturer(conn, name: str):
    name = (name or "").strip()
    if not name:
        return None
    row = conn.execute("SELECT id FROM manufacturers WHERE name=? COLLATE NOCASE", (name,)).fetchone()
    if row:
        return row["id"]
    return conn.execute("INSERT INTO manufacturers(name) VALUES(?)", (name,)).lastrowid


# ----------------------------------------------------------------- parties


def list_parties(conn, ptype: str, active_only=True, search: str = ""):
    q = ("SELECT p.*, s.name AS salesman FROM parties p LEFT JOIN salesmen s ON s.id=p.salesman_id "
         "WHERE p.type=?")
    args = [ptype]
    if active_only:
        q += " AND p.active=1"
    if search:
        q += " AND (p.name LIKE ? OR p.area LIKE ? OR p.city LIKE ? OR p.phone LIKE ? OR p.gstin LIKE ?)"
        args += [f"%{search}%"] * 5
    q += " ORDER BY p.name"
    return [dict(r) for r in conn.execute(q, args)]


def get_party(conn, party_id: int) -> dict:
    row = conn.execute("SELECT * FROM parties WHERE id=?", (party_id,)).fetchone()
    if not row:
        raise BusinessError("Party not found.")
    return dict(row)


PARTY_EXTRA = ("pincode", "pan", "fssai", "contact_person", "mobile", "category", "bank_name", "bank_acc", "bank_ifsc")
ITEM_EXTRA = ("generic_name", "form", "barcode")


def _save_extra(conn, table, rid, data, text_cols, num_cols=()):
    sets, vals = [], []
    for c in text_cols:
        if c in data:
            sets.append(f"{c}=?"); vals.append((data.get(c) or "").strip())
    for c in num_cols:
        if c in data:
            sets.append(f"{c}=?"); vals.append(float(data.get(c) or 0))
    if sets:
        conn.execute(f"UPDATE {table} SET {','.join(sets)} WHERE id=?", vals + [rid])


def save_party(conn, data: dict) -> int:
    pid = _save_party(conn, data)
    with transaction(conn):
        _save_extra(conn, "parties", pid, data, PARTY_EXTRA, ("cd_percent", "stop_days"))
    return pid


def _save_party(conn, data: dict) -> int:
    name = (data.get("name") or "").strip()
    ptype = data.get("type")
    if ptype not in ("C", "S"):
        raise BusinessError("Party type must be customer or supplier.")
    if not name:
        raise BusinessError("Name is required.")
    gstin = (data.get("gstin") or "").strip().upper()
    if gstin and len(gstin) != 15:
        raise BusinessError("GSTIN must be 15 characters (or leave it blank).")
    em = (data.get("email") or "").strip()
    if em and ("@" not in em or "." not in em.split("@")[-1]):
        raise BusinessError("Email address does not look right (example: shop@gmail.com).")
    state = (data.get("state_code") or "").strip() or (gstin[:2] if gstin else "33")
    vals = (name, data.get("address", ""), data.get("city", ""), state, gstin, data.get("phone", ""),
            data.get("dl_no", ""), f2(data.get("credit_limit") or 0), int(data.get("credit_days") or 0),
            f2(data.get("opening_balance") or 0), data.get("salesman_id") or None,
            int(data.get("give_free", 1)), int(data.get("active", 1)),
            (data.get("area") or "").strip(), (data.get("email") or "").strip())
    with transaction(conn):
        try:
            if data.get("id"):
                conn.execute(
                    "UPDATE parties SET name=?,address=?,city=?,state_code=?,gstin=?,phone=?,dl_no=?,"
                    "credit_limit=?,credit_days=?,opening_balance=?,salesman_id=?,give_free=?,active=?,area=?,email=? WHERE id=?",
                    vals + (data["id"],))
                return data["id"]
            return conn.execute(
                "INSERT INTO parties(name,address,city,state_code,gstin,phone,dl_no,credit_limit,"
                "credit_days,opening_balance,salesman_id,give_free,active,area,email,type) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                vals + (ptype,)).lastrowid
        except sqlite3.IntegrityError:
            raise BusinessError(f"'{name}' already exists in the list.")


# ------------------------------------------------------------------- items


def list_items(conn, search: str = "", active_only=True):
    q = ("SELECT i.*, m.name AS mfr, COALESCE((SELECT SUM(qty) FROM batches b WHERE b.item_id=i.id),0) "
         "AS stock FROM items i LEFT JOIN manufacturers m ON m.id=i.mfr_id WHERE 1=1")
    args = []
    if active_only:
        q += " AND i.active=1"
    if search:
        q += " AND (i.name LIKE ? OR m.name LIKE ?)"
        args += [f"%{search}%"] * 2
    q += " ORDER BY i.name"
    return [dict(r) for r in conn.execute(q, args)]


def get_item(conn, item_id: int) -> dict:
    row = conn.execute("SELECT * FROM items WHERE id=?", (item_id,)).fetchone()
    if not row:
        raise BusinessError("Item not found.")
    return dict(row)


def save_item(conn, data: dict) -> int:
    iid = _save_item(conn, data)
    with transaction(conn):
        _save_extra(conn, "items", iid, data, ITEM_EXTRA)
        if "max_stock" in data:
            conn.execute("UPDATE items SET max_stock=? WHERE id=?", (int(data.get("max_stock") or 0), iid))
    return iid


def _save_item(conn, data: dict) -> int:
    name = (data.get("name") or "").strip().upper()
    if not name:
        raise BusinessError("Item name is required.")
    gst = float(data.get("gst_rate") if data.get("gst_rate") not in (None, "") else 12)
    if gst not in GST_RATES and not data.get("id"):
        raise BusinessError("GST rate must be one of 0, 5, 12, 18 or 28.")
    sched = data.get("schedule") or ""
    if sched not in ("", "H", "H1", "X"):
        raise BusinessError("Schedule must be blank, H, H1 or X.")
    buy, free = int(data.get("scheme_buy") or 0), int(data.get("scheme_free") or 0)
    if (buy == 0) != (free == 0):
        raise BusinessError("Scheme needs both numbers, for example buy 10 get 1 free.")
    vals = (name, data.get("mfr_id") or None, data.get("pack", ""), data.get("hsn", ""), gst, sched,
            f2(data.get("mrp") or 0), f2(data.get("pur_rate") or 0), f2(data.get("sale_rate") or 0),
            buy, free, int(data.get("min_stock") or 0), data.get("rack", ""), int(data.get("active", 1)))
    with transaction(conn):
        try:
            if data.get("id"):
                conn.execute(
                    "UPDATE items SET name=?,mfr_id=?,pack=?,hsn=?,gst_rate=?,schedule=?,mrp=?,pur_rate=?,"
                    "sale_rate=?,scheme_buy=?,scheme_free=?,min_stock=?,rack=?,active=? WHERE id=?",
                    vals + (data["id"],))
                return data["id"]
            return conn.execute(
                "INSERT INTO items(name,mfr_id,pack,hsn,gst_rate,schedule,mrp,pur_rate,sale_rate,"
                "scheme_buy,scheme_free,min_stock,rack,active) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                vals).lastrowid
        except sqlite3.IntegrityError:
            raise BusinessError(f"An item named '{name}' already exists.")


# ----------------------------------------------------------- CSV importing


def _read_csv(path):
    with open(path, newline="", encoding="utf-8-sig") as fh:
        rows = list(csv.DictReader(fh))
    return [{(k or "").strip().lower(): (v or "").strip() for k, v in r.items()} for r in rows]


def _num(x, default=0.0):
    try:
        return float(str(x).replace(",", "")) if str(x).strip() != "" else default
    except ValueError:
        raise BusinessError(f"'{x}' is not a number.")


def import_items_csv(conn, path) -> dict:
    """Columns: name, manufacturer, pack, hsn, gst, schedule, mrp, ptr (sale rate), purchase_rate, min_stock"""
    rows = _read_csv(path)
    added = updated = 0
    errors = []
    with transaction(conn):
        for i, r in enumerate(rows, start=2):
            try:
                name = (r.get("name") or r.get("item") or "").upper()
                if not name:
                    continue
                existing = conn.execute("SELECT id FROM items WHERE name=?", (name,)).fetchone()
                data = {
                    "id": existing["id"] if existing else None, "name": name,
                    "mfr_id": get_or_create_manufacturer(conn, r.get("manufacturer") or r.get("mfr")),
                    "pack": r.get("pack", ""), "hsn": r.get("hsn", ""),
                    "gst_rate": _num(r.get("gst"), 12), "schedule": r.get("schedule", "").upper(),
                    "mrp": _num(r.get("mrp")), "sale_rate": _num(r.get("ptr") or r.get("sale_rate")),
                    "pur_rate": _num(r.get("purchase_rate") or r.get("pur_rate")),
                    "min_stock": int(_num(r.get("min_stock"))),
                }
                save_item(conn, data)
                updated += 1 if existing else 0
                added += 0 if existing else 1
            except BusinessError as e:
                errors.append(f"Row {i}: {e}")
    return {"added": added, "updated": updated, "errors": errors}


def import_parties_csv(conn, path, ptype: str) -> dict:
    """Columns: name, address, city, gstin, phone, dl_no, credit_limit, credit_days, opening_balance"""
    rows = _read_csv(path)
    added = updated = 0
    errors = []
    with transaction(conn):
        for i, r in enumerate(rows, start=2):
            try:
                name = r.get("name", "")
                if not name:
                    continue
                existing = conn.execute("SELECT id FROM parties WHERE type=? AND name=?",
                                        (ptype, name)).fetchone()
                save_party(conn, {
                    "id": existing["id"] if existing else None, "type": ptype, "name": name,
                    "address": r.get("address", ""), "city": r.get("city", ""), "gstin": r.get("gstin", ""),
                    "phone": r.get("phone", ""), "dl_no": r.get("dl_no", ""),
                    "credit_limit": _num(r.get("credit_limit")), "credit_days": int(_num(r.get("credit_days"))),
                    "opening_balance": _num(r.get("opening_balance")),
                })
                updated += 1 if existing else 0
                added += 0 if existing else 1
            except BusinessError as e:
                errors.append(f"Row {i}: {e}")
    return {"added": added, "updated": updated, "errors": errors}


def import_opening_stock_csv(conn, path) -> dict:
    """Columns: item, batch, expiry (MM/YY), qty, mrp, ptr, purchase_rate"""
    from .trading import add_opening_stock
    rows = _read_csv(path)
    added = 0
    errors = []
    with transaction(conn):
        for i, r in enumerate(rows, start=2):
            try:
                if not (r.get("item") or r.get("name")):
                    continue
                name = (r.get("item") or r.get("name")).upper()
                item = conn.execute("SELECT id FROM items WHERE name=?", (name,)).fetchone()
                if not item:
                    raise BusinessError(f"Item '{name}' is not in the item list. Import items first.")
                add_opening_stock(conn, item["id"], r.get("batch", ""), r.get("expiry", ""),
                                  int(_num(r.get("qty"))), _num(r.get("mrp")),
                                  _num(r.get("ptr") or r.get("sale_rate")),
                                  _num(r.get("purchase_rate") or r.get("pur_rate")), today_iso())
                added += 1
            except BusinessError as e:
                errors.append(f"Row {i}: {e}")
    return {"added": added, "updated": 0, "errors": errors}


def party_label(p) -> str:
    """'Vijay Medicals - Manali' (area), falling back to city."""
    place = (p.get("area") or p.get("city") or "").strip()
    return f"{p['name']} - {place}" if place else p["name"]


# ------------------------------------------------------------ schemes (dated offers)

def list_schemes(conn, search=""):
    q = ("SELECT s.*, i.name AS item FROM schemes s JOIN items i ON i.id=s.item_id "
         "WHERE i.name LIKE ? ORDER BY i.name, s.from_date")
    return [dict(r) for r in conn.execute(q, (f"%{search}%",))]


def save_scheme(conn, d: dict) -> int:
    buy, free = int(d.get("buy") or 0), int(d.get("free") or 0)
    if not d.get("item_id"):
        raise BusinessError("Choose the medicine.")
    if buy <= 0 or free <= 0:
        raise BusinessError("Enter both numbers, e.g. buy 10 get 1 free.")
    f, t = d.get("from_date") or "", d.get("to_date") or ""
    if f and t and t < f:
        raise BusinessError("The end date is before the start date.")
    vals = (d["item_id"], buy, free, f, t, d.get("note") or "", int(bool(d.get("active", 1))))
    with transaction(conn):
        if d.get("id"):
            conn.execute("UPDATE schemes SET item_id=?,buy=?,free=?,from_date=?,to_date=?,note=?,active=? WHERE id=?", vals + (d["id"],))
            return d["id"]
        return conn.execute("INSERT INTO schemes(item_id,buy,free,from_date,to_date,note,active) VALUES(?,?,?,?,?,?,?)", vals).lastrowid


def delete_scheme(conn, scheme_id):
    with transaction(conn):
        conn.execute("DELETE FROM schemes WHERE id=?", (scheme_id,))


# ------------------------------------------------------------ areas

def list_areas(conn):
    return [dict(r) for r in conn.execute(
        "SELECT COALESCE(NULLIF(TRIM(area),''),'') AS area, COUNT(*) AS customers FROM parties WHERE type='C' AND active=1 GROUP BY 1 ORDER BY 1")]


def rename_area(conn, old: str, new: str) -> int:
    """Rename an area, or merge it into another by giving that area's name."""
    new = (new or "").strip()
    if not new:
        raise BusinessError("Enter the new area name.")
    with transaction(conn):
        n = conn.execute("UPDATE parties SET area=? WHERE type='C' AND COALESCE(TRIM(area),'')=?", (new, (old or "").strip())).rowcount
        audit(conn, "area_rename", f"{old} -> {new} ({n})")
    return n


# ------------------------------------------------------------ bulk edit

ITEM_FIELDS = {"gst_rate": "GST %", "sale_rate": "Sale rate (PTR)", "mrp": "MRP", "pur_rate": "Purchase rate",
               "min_stock": "Minimum stock", "schedule": "Schedule", "active": "Active (1 / 0)"}
PARTY_FIELDS = {"credit_limit": "Credit limit", "credit_days": "Credit days", "stop_days": "Stop-billing days", "cd_percent": "Usual cash discount %",
                "salesman_id": "Salesman", "give_free": "Free scheme (1 / 0)", "area": "Area", "active": "Active (1 / 0)"}


def bulk_update(conn, table, ids, field, mode, value):
    """Change one field on many rows. mode: set | pct_up | pct_down. All-or-nothing."""
    allowed = ITEM_FIELDS if table == "items" else PARTY_FIELDS if table == "parties" else None
    if allowed is None or field not in allowed:
        raise BusinessError("This field cannot be bulk-edited.")
    if not ids:
        raise BusinessError("Nothing selected.")
    if mode in ("pct_up", "pct_down"):
        if field in ("schedule", "area", "salesman_id", "active", "give_free"):
            raise BusinessError("A percentage change only works on number fields.")
        try:
            pct = float(value)
        except (TypeError, ValueError):
            raise BusinessError("Enter the percentage as a number.")
        sign = 1 if mode == "pct_up" else -1
        sql = f"UPDATE {table} SET {field}=ROUND(COALESCE({field},0)*(1+?/100.0),2) WHERE id=?"
        args = [(sign * pct, i) for i in ids]
    else:
        if field in ("gst_rate", "sale_rate", "mrp", "pur_rate", "min_stock", "credit_limit", "credit_days", "stop_days", "cd_percent"):
            try:
                value = float(value)
            except (TypeError, ValueError):
                raise BusinessError("Enter a number.")
            if value < 0:
                raise BusinessError("The value cannot be negative.")
        if field == "schedule" and value not in ("", "H", "H1", "X"):
            raise BusinessError("Schedule must be blank, H, H1 or X.")
        if field in ("active", "give_free"):
            value = 1 if str(value).strip().lower() in ("1", "yes", "true", "y") else 0
        sql = f"UPDATE {table} SET {field}=? WHERE id=?"
        args = [(value, i) for i in ids]
    with transaction(conn):
        conn.executemany(sql, args)
        audit(conn, "bulk_edit", f"{table}.{field} {mode} {value} on {len(ids)} rows")
    return len(ids)
