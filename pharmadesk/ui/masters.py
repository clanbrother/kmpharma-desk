"""Masters (F8): medicines, customers, suppliers, salesmen, companies."""
from PySide6.QtWidgets import QHBoxLayout, QLineEdit, QPushButton, QTabWidget, QVBoxLayout, QWidget

from .. import masters
from .common import Page, ask, fill, guard, make_table, warn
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
        for t, n in ((self.t_items, "Medicines"), (self.t_cust, "Customers"), (self.t_sup, "Suppliers"), (self.t_sm, "Salesmen"), (self.t_mf, "Companies")):
            self.tabs.addTab(t, n)
        self.tabs.currentChanged.connect(lambda _: self.tabs.currentWidget().load())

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
                  ("pan", "PAN", "text", None), ("fssai", "FSSAI no", "text", None), ("category", "Category", "text", None), ("cd_percent", "Usual cash discount % on bills", "num", None)]
        if t == "C":
            fields += [("salesman_id", "Salesman", "combo", sm), ("give_free", "Give free scheme to this customer", "check", None)]
        fields.append(("active", "Active", "check", None))
        v = dict(rec) if rec else {"state_code": "33", "give_free": 1}
        dlg = FormDialog(self, "Party" if rec else "New party", fields, v,
                         lambda d: masters.save_party(self.conn, {**d, "type": t, "id": rec["id"] if rec else None}))
        return dlg.exec()

    def edit_salesman(self, rec):
        dlg = FormDialog(self, "Salesman", [("name", "Name", "text", None), ("phone", "Phone", "text", None), ("active", "Active", "check", None)], dict(rec) if rec else {},
                         lambda d: masters.save_salesman(self.conn, {**d, "id": rec["id"] if rec else None}))
        return dlg.exec()

    def edit_mfr(self, rec):
        dlg = FormDialog(self, "Company", [("name", "Name", "text", None), ("active", "Active", "check", None)], dict(rec) if rec else {},
                         lambda d: masters.save_manufacturer(self.conn, {**d, "id": rec["id"] if rec else None}))
        return dlg.exec()
