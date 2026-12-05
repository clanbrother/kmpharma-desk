"""Masters (F8): medicines, customers, suppliers, salesmen, companies."""
from PySide6.QtWidgets import QComboBox, QHBoxLayout, QLabel, QLineEdit, QPushButton, QTabWidget, QVBoxLayout, QWidget

from .. import finance, masters
from ..core import fmt_date, today_iso
from .common import Page, ask, card, fill, guard, info, label, make_table, warn
from .forms import FormDialog

GST = [(f"{g} %", float(g)) for g in (0, 5, 12, 18, 28)]


class _Tab(QWidget):
    def __init__(self, page, columns, widths, loader, editor, stretch=0):
        super().__init__()
        self.page, self.loader, self.editor, self.rows = page, loader, editor, []
        v = QVBoxLayout(self)
        top = QHBoxLayout()
        self.search = QLineEdit(); self.search.setPlaceholderText("Search…"); self.search.setMinimumWidth(280)
        self.add = QPushButton("＋ Add new"); self.add.setObjectName("primary"); self.edit = QPushButton("Edit selected")
        top.addWidget(self.search); top.addStretch(1); top.addWidget(self.edit); top.addWidget(self.add)
        v.addLayout(top)
        self.table = make_table(columns, widths, stretch=stretch)
        v.addWidget(self.table)
        self.search.textChanged.connect(self.load); self.add.clicked.connect(lambda: self.open(None)); self.edit.clicked.connect(lambda: self.open(self.current()))
        self.table.doubleClicked.connect(lambda: self.open(self.current()))

    def current(self):
        r = self.table.currentRow()
        if not (0 <= r < len(self.rows)):
            warn(self, "Click a row first."); return False
        return self.rows[r]

    def load(self, *_):
        self.rows, display = self.loader(self.search.text().strip())
        fill(self.table, display)

    def open(self, rec):
        if rec is False:
            return
        if self.editor(rec):
            self.load()


class MastersPage(Page):
    def __init__(self, conn, main=None):
        super().__init__(conn, main)
        root = QVBoxLayout(self); root.setContentsMargins(32, 26, 32, 24)
        root.addLayout(self.title_bar("Masters", "Medicines, customers, suppliers and salesmen. Double-click a row to edit."))
        self.tabs = QTabWidget(); root.addWidget(self.tabs)
        c = conn

        def items(s):
            r = masters.list_items(c, s, active_only=False)
            return r, [[x["name"], x["mfr"] or "", x["pack"] or "", x["gst_rate"], x["mrp"], x["sale_rate"], x["pur_rate"],
                        f"{x['scheme_buy']}+{x['scheme_free']}" if x["scheme_buy"] else "", x["schedule"], x["stock"], "" if x["active"] else "inactive"] for x in r]

        def parties(t):
            def f(s):
                r = masters.list_parties(c, t, active_only=False, search=s)
                return r, [[x["name"], x.get("area") or "", x["city"] or "", x["phone"] or "", x.get("email") or "", x["gstin"] or "", x["credit_limit"], x["credit_days"], x["salesman"] or "",
                            "" if x.get("give_free", 1) else "No free" if t == "C" else "", "" if x["active"] else "inactive"] for x in r]
            return f

        def sales(s):
            r = [x for x in masters.list_salesmen(c, False) if s.lower() in x["name"].lower()]
            return r, [[x["name"], x["phone"] or "", "" if x["active"] else "inactive"] for x in r]

        def mfrs(s):
            r = [x for x in masters.list_manufacturers(c, False) if s.lower() in x["name"].lower()]
            return r, [[x["name"], "" if x["active"] else "inactive"] for x in r]

        self.t_items = _Tab(self, ["Medicine", "Company", "Pack", "GST %", "MRP", "PTR", "Cost", "Scheme", "Sch", "Stock", ""],
                            [320, 160, 80, 60, 80, 80, 80, 70, 50, 70, 70], items, self.edit_item)
        self.t_cust = _Tab(self, ["Customer", "Area", "City", "Phone", "Email", "GSTIN", "Credit limit", "Credit days", "Salesman", "Scheme", ""],
                           [260, 120, 100, 110, 180, 150, 100, 90, 110, 80, 70], parties("C"), lambda r: self.edit_party(r, "C"))
        self.t_sup = _Tab(self, ["Supplier", "Area", "City", "Phone", "Email", "GSTIN", "Credit limit", "Credit days", "", "", ""],
                          [260, 120, 100, 110, 180, 150, 100, 90, 10, 10, 70], parties("S"), lambda r: self.edit_party(r, "S"))
        self.t_sm = _Tab(self, ["Salesman", "Phone", ""], [260, 140, 70], sales, self.edit_salesman)
        self.t_mf = _Tab(self, ["Company / manufacturer", ""], [320, 70], mfrs, self.edit_mfr)
        def banks(s):
            r = [x for x in finance.list_banks(c, False) if s.lower() in x["name"].lower()]
            return r, [[x["name"], x["branch"] or "", x["account_no"] or "", x["ifsc"] or "", x["opening"], "" if x["active"] else "inactive"] for x in r]

        def schemes(s):
            r = masters.list_schemes(c, s)
            return r, [[x["item"], f"{x['buy']} + {x['free']}", fmt_date(x["from_date"]) if x["from_date"] else "always", fmt_date(x["to_date"]) if x["to_date"] else "no end",
                        x["note"] or "", "" if x["active"] else "off"] for x in r]

        def areas(s):
            r = [x for x in masters.list_areas(c) if s.lower() in (x["area"] or "(none)").lower()]
            return r, [[x["area"] or "(no area)", x["customers"]] for x in r]

        self.t_bank = _Tab(self, ["Bank", "Branch", "Account no", "IFSC", "Opening balance", ""], [220, 160, 170, 130, 130, 70], banks, self.edit_bank)
        self.t_sch = _Tab(self, ["Medicine", "Scheme (buy + free)", "From", "To", "Note", ""], [300, 140, 110, 110, 220, 60], schemes, self.edit_scheme)
        self.t_area = _Tab(self, ["Area", "Customers"], [320, 110], areas, self.edit_area)
        self.t_area.add.setVisible(False); self.t_area.edit.setText("Rename / merge selected")
        self.t_bulk = _Bulk(c, self)
        for t, n in ((self.t_items, "Medicines"), (self.t_cust, "Customers"), (self.t_sup, "Suppliers"), (self.t_sm, "Salesmen"), (self.t_mf, "Companies"),
                     (self.t_sch, "Schemes"), (self.t_area, "Areas"), (self.t_bank, "Banks"), (self.t_bulk, "Bulk edit")):
            self.tabs.addTab(t, n)
        self.tabs.currentChanged.connect(lambda _: self.tabs.currentWidget().load() if hasattr(self.tabs.currentWidget(), 'load') else None)

    def refresh(self):
        self.tabs.currentWidget().load()

    def edit_item(self, rec):
        mf = [("", None)] + [(m["name"], m["id"]) for m in masters.list_manufacturers(self.conn)]
        v = dict(rec) if rec else {"gst_rate": 12.0}
        v["scheme"] = f"{rec['scheme_buy']}+{rec['scheme_free']}" if rec and rec["scheme_buy"] else ""

        def save(d):
            b = f = 0
            if d["scheme"]:
                try:
                    b, f = (int(x) for x in d["scheme"].replace(" ", "").split("+"))
                except ValueError:
                    raise ValueError("Scheme must look like 6+1 (buy 6, get 1 free), or be blank.")
            d = {**d, "scheme_buy": b, "scheme_free": f, "id": rec["id"] if rec else None}
            return masters.save_item(self.conn, d)
        dlg = FormDialog(self, "Medicine" if rec else "New medicine", [
            ("name", "Medicine name", "text", None), ("mfr_id", "Company", "combo", mf), ("pack", "Pack (e.g. 15 TAB)", "text", None),
            ("hsn", "HSN", "text", None), ("gst_rate", "GST", "combo", GST),
            ("schedule", "Schedule", "combo", [("None", ""), ("H", "H"), ("H1", "H1"), ("X", "X")]),
            ("mrp", "MRP", "num", None), ("sale_rate", "Sale rate (PTR)", "num", None), ("pur_rate", "Purchase rate", "num", None),
            ("scheme", "Offer / scheme (buy+free, e.g. 6+1)", "text", None), ("min_stock", "Minimum stock alert", "int", None),
            ("rack", "Rack", "text", None), ("generic_name", "Generic / salt name", "text", None), ("form", "Form", "text", None),
            ("barcode", "Barcode", "text", None), ("max_stock", "Maximum stock", "int", None), ("active", "Active", "check", None)], v, save)
        return dlg.exec()

    def edit_party(self, rec, t):
        sm = [("", None)] + [(s["name"], s["id"]) for s in masters.list_salesmen(self.conn)]
        fields = [("name", "Name", "text", None), ("address", "Address", "multiline", None), ("area", "Area (e.g. Manali, T. Nagar)", "text", None), ("city", "City", "text", None),
                  ("state_code", "State code (Tamil Nadu = 33)", "text", None), ("gstin", "GSTIN", "text", None),
                  ("phone", "Phone", "text", None), ("email", "Email (to send invoices)", "text", None), ("dl_no", "Drug licence no", "text", None),
                  ("credit_limit", "Credit limit (₹, 0 = none)", "num", None), ("credit_days", "Credit days", "int", None), ("stop_days", "Stop billing if a bill is overdue by (days, 0 = never)", "int", None),
                  ("pincode", "Pincode", "text", None), ("mobile", "Mobile", "text", None), ("contact_person", "Contact person", "text", None),
                  ("pan", "PAN", "text", None), ("bank_name", "Bank name (for NEFT / RTGS)", "text", None), ("bank_acc", "Bank account no", "text", None), ("bank_ifsc", "Bank IFSC", "text", None), ("fssai", "FSSAI no", "text", None), ("category", "Category", "text", None), ("cd_percent", "Usual cash discount % on bills", "num", None)]
        if t == "C":
            fields += [("salesman_id", "Salesman", "combo", sm), ("give_free", "Give free scheme to this customer", "check", None)]
        fields.append(("active", "Active", "check", None))
        v = dict(rec) if rec else {"state_code": "33", "give_free": 1}
        dlg = FormDialog(self, "Party" if rec else "New party", fields, v,
                         lambda d: masters.save_party(self.conn, {**d, "type": t, "id": rec["id"] if rec else None}))
        return dlg.exec()

    def edit_bank(self, rec):
        dlg = FormDialog(self, "Bank", [("name", "Bank name", "text", None), ("branch", "Branch", "text", None), ("account_no", "Account no", "text", None),
                                        ("ifsc", "IFSC", "text", None), ("opening", "Balance at the start of the year ₹", "num", None), ("active", "Active", "check", None)],
                         dict(rec) if rec else {}, lambda d: finance.save_bank(self.conn, {**d, "id": rec["id"] if rec else None}))
        return dlg.exec()

    def edit_scheme(self, rec):
        items = [(x["name"], x["id"]) for x in masters.list_items(self.conn, "", active_only=True)]
        v = dict(rec) if rec else {}
        dlg = FormDialog(self, "Scheme", [("item_id", "Medicine", "combo", items), ("buy", "Buy (quantity)", "int", None), ("free", "Get free (quantity)", "int", None),
                                          ("from_date", "From date (YYYY-MM-DD, blank = always)", "text", None), ("to_date", "To date (YYYY-MM-DD, blank = no end)", "text", None),
                                          ("note", "Note", "text", None), ("active", "On", "check", None)], v,
                         lambda d: masters.save_scheme(self.conn, {**d, "id": rec["id"] if rec else None}))
        return dlg.exec()

    def edit_area(self, rec):
        dlg = FormDialog(self, "Rename / merge area", [("new", "New name (type an existing area to merge into it)", "text", None)], {"new": rec["area"]},
                         lambda d: masters.rename_area(self.conn, rec["area"], d["new"]))
        return dlg.exec()

    def edit_salesman(self, rec):
        dlg = FormDialog(self, "Salesman", [("name", "Name", "text", None), ("phone", "Phone", "text", None), ("active", "Active", "check", None)], dict(rec) if rec else {},
                         lambda d: masters.save_salesman(self.conn, {**d, "id": rec["id"] if rec else None}))
        return dlg.exec()

    def edit_mfr(self, rec):
        dlg = FormDialog(self, "Company", [("name", "Name", "text", None), ("active", "Active", "check", None)], dict(rec) if rec else {},
                         lambda d: masters.save_manufacturer(self.conn, {**d, "id": rec["id"] if rec else None}))
        return dlg.exec()


class _Bulk(QWidget):
    """Change one field on many medicines or customers at once."""

    def __init__(self, conn, page):
        super().__init__()
        self.conn, self.page = conn, page
        v = QVBoxLayout(self)
        n = label("Pick who to change, then the field and the new value. A preview shows how many will change; nothing is saved until you confirm.", "muted")
        n.setWordWrap(True); v.addWidget(n)
        self.target = QComboBox(); self.target.addItem("Medicines", "items"); self.target.addItem("Customers", "parties")
        self.filter = QComboBox(); self.filter.setMinimumWidth(240)
        self.text = QLineEdit(); self.text.setPlaceholderText("…whose name contains (blank = all of the above)")
        self.field = QComboBox(); self.field.setMinimumWidth(200)
        self.mode = QComboBox(); self.mode.addItem("Set to", "set"); self.mode.addItem("Increase by %", "pct_up"); self.mode.addItem("Decrease by %", "pct_down")
        self.value = QLineEdit(); self.value.setPlaceholderText("value")
        self.go = QPushButton("Apply to all matching…"); self.go.setObjectName("primary")
        bar = QHBoxLayout()
        for t, w in (("Change", self.target), ("Of", self.filter), ("Search", self.text), ("Field", self.field), ("How", self.mode), ("Value", self.value)):
            col = QVBoxLayout(); col.setSpacing(2); col.addWidget(label(t, "muted")); col.addWidget(w); bar.addLayout(col)
        v.addWidget(card(bar)); h = QHBoxLayout(); h.addStretch(1); h.addWidget(self.go); v.addLayout(h)
        self.info = QLabel(""); v.addWidget(self.info); v.addStretch(1)
        self.target.currentIndexChanged.connect(self.retarget); self.go.clicked.connect(self.apply)
        self.retarget()

    def retarget(self):
        t = self.target.currentData()
        self.field.clear()
        for k, lab in (masters.ITEM_FIELDS if t == "items" else masters.PARTY_FIELDS).items():
            self.field.addItem(lab, k)
        self.filter.clear(); self.filter.addItem("All", None)
        if t == "items":
            for m in masters.list_manufacturers(self.conn):
                self.filter.addItem(f"Company: {m['name']}", ("mfr", m["id"]))
        else:
            for a in masters.list_areas(self.conn):
                if a["area"]:
                    self.filter.addItem(f"Area: {a['area']}", ("area", a["area"]))
            for sm in masters.list_salesmen(self.conn):
                self.filter.addItem(f"Salesman: {sm['name']}", ("sm", sm["id"]))

    def ids(self):
        t, f, txt = self.target.currentData(), self.filter.currentData(), self.text.text().strip()
        if t == "items":
            q, a = "SELECT id FROM items WHERE name LIKE ?", [f"%{txt}%"]
            if f:
                q += " AND mfr_id=?"; a.append(f[1])
        else:
            q, a = "SELECT id FROM parties WHERE type='C' AND name LIKE ?", [f"%{txt}%"]
            if f and f[0] == "area":
                q += " AND area=?"; a.append(f[1])
            elif f:
                q += " AND salesman_id=?"; a.append(f[1])
        return [r[0] for r in self.conn.execute(q, a)]

    def apply(self):
        ids = self.ids()
        if not ids:
            warn(self, "Nothing matches."); return
        what = f"{self.field.currentText()} {self.mode.currentText().lower()} {self.value.text()!r}"
        if not ask(self, f"Change {what}\non {len(ids)} {self.target.currentText().lower()}?\n\nA backup is made first. This cannot be undone from here.", "Bulk edit", "Change them", "Cancel"):
            return
        try:
            from .. import backup
            backup.make_backup(self.conn, tag="before_bulk_edit")
        except Exception:
            pass
        ok, n = guard(self, masters.bulk_update, self.conn, self.target.currentData(), ids, self.field.currentData(), self.mode.currentData(), self.value.text())
        if ok:
            self.info.setText(f"Changed {n} records.")
