"""Saved bills: find any sale, purchase or return, view it in full, edit it, cancel it, print it."""
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QDialog, QHBoxLayout, QLabel, QLineEdit, QPushButton, QTabWidget, QVBoxLayout,
)

from .. import invoice_pdf, trading
from ..core import fmt_date, fmt_expiry
from .common import (
    AMBER, GREEN, MUTED, RED, Page, ask, date_edit, fill, guard, info, label, make_table, money, open_file,
    qdate_to_iso, warn,
)

KINDS = {"S": "Sale", "P": "Purchase", "R": "Return"}


def find_doc_by_no(conn, no):
    """('S'|'P'|'R', id) for a document number such as S/26-27/00012, or None."""
    no = (no or "").strip()
    if not no:
        return None
    for kind, sql in (("S", "SELECT id FROM sales_invoices WHERE inv_no=?"), ("P", "SELECT id FROM purchase_bills WHERE entry_no=?"),
                      ("R", "SELECT id FROM returns WHERE doc_no=?")):
        r = conn.execute(sql, (no,)).fetchone()
        if r:
            return kind, r[0]
    return None


def list_docs(conn, kind, d1, d2, text=""):
    t = f"%{(text or '').strip()}%"
    if kind == "S":
        q = ("SELECT s.id, s.date, s.inv_no, p.name, s.pay_mode, s.total, s.status, s.historical FROM sales_invoices s "
             "JOIN parties p ON p.id=s.customer_id WHERE s.date BETWEEN ? AND ? AND s.inv_no NOT LIKE '%~edited%' AND (s.inv_no LIKE ? OR p.name LIKE ? OR COALESCE(p.area,'') LIKE ?) "
             "ORDER BY s.date DESC, s.id DESC")
    elif kind == "P":
        q = ("SELECT b.id, b.date, b.entry_no, p.name, b.bill_no, b.total, b.status, b.historical FROM purchase_bills b "
             "JOIN parties p ON p.id=b.supplier_id WHERE b.date BETWEEN ? AND ? AND b.entry_no NOT LIKE '%~edited%' AND (b.entry_no LIKE ? OR p.name LIKE ? OR b.bill_no LIKE ?) "
             "ORDER BY b.date DESC, b.id DESC")
    else:
        q = ("SELECT r.id, r.date, r.doc_no, p.name, CASE r.kind WHEN 'SR' THEN 'Customer return' ELSE 'Return to supplier' END, r.total, r.status, r.historical "
             "FROM returns r JOIN parties p ON p.id=r.party_id WHERE r.date BETWEEN ? AND ? AND r.doc_no NOT LIKE '%~edited%' AND (r.doc_no LIKE ? OR p.name LIKE ? OR COALESCE(r.reason,'') LIKE ?) "
             "ORDER BY r.date DESC, r.id DESC")
    return conn.execute(q + " LIMIT 1500", (d1, d2, t, t, t)).fetchall()


def load_doc(conn, kind, doc_id):
    """Uniform view of any document for display."""
    if kind == "S":
        d = trading.get_invoice(conn, doc_id)
        head = dict(title="Sales invoice", no=d["inv_no"], party=d["cust_name"], party_label="Customer", extra=f"Payment: {d['pay_mode'].title()}"
                    + (f"   ·   Salesman: {d['salesman']}" if d.get("salesman") else ""))
        lines = [[l["item"], l["batch_no"], fmt_expiry(l["expiry"]), l["qty"], l["free_qty"] or "", f"{l['rate']:.2f}",
                  f"{l['disc_pct']:g}" if l["disc_pct"] else "", f"{l['gst_rate']:g}", money(l["amount"])] for l in d["lines"]]
    elif kind == "P":
        d = trading.get_purchase(conn, doc_id)
        head = dict(title="Purchase", no=d["entry_no"], party=d["party_name"], party_label="Supplier", extra=f"Supplier bill no: {d['bill_no']}")
        lines = [[l["item"], l["batch_no"], fmt_expiry(l["expiry"]), l["qty"], l["free_qty"] or "", f"{l['rate']:.2f}",
                  f"{l['disc_pct']:g}" if l["disc_pct"] else "", f"{l['gst_rate']:g}", money(l["amount"])] for l in d["lines"]]
    else:
        d = trading.get_return(conn, doc_id)
        head = dict(title="Customer return (credit note)" if d["kind"] == "SR" else "Return to supplier (debit note)", no=d["doc_no"],
                    party=d["party_name"], party_label="Customer" if d["kind"] == "SR" else "Supplier",
                    extra=f"Reason: {d['reason'] or '–'}" + ("   ·   put back in stock" if d["kind"] == "SR" and d["restock"] else ""))
        lines = [[l["item"], l["batch_no"], fmt_expiry(l["expiry"]), l["qty"], "", f"{l['rate']:.2f}",
                  f"{l['disc_pct']:g}" if l["disc_pct"] else "", f"{l['gst_rate']:g}", money(l["amount"])] for l in d["lines"]]
    adj = []
    if d.get("td_pct"):
        adj.append(f"Trade discount {d['td_pct']:g}%")
    if d.get("cd_amt"):
        adj.append(f"Cash discount −{d['cd_amt']:,.2f} ({d['cd_pct']:g}%)")
    if d.get("freight"):
        adj.append(f"Freight +{d['freight']:,.2f}")
    if d.get("tcs_amt"):
        adj.append(f"TCS +{d['tcs_amt']:,.2f} ({d['tcs_pct']:g}%)")
    if adj:
        head["extra"] += "   ·   " + "   ·   ".join(adj)
    head.update(date=d["date"], status=d["status"], historical=bool(d.get("historical")), cancel_reason=d.get("cancel_reason"),
                taxable=d["taxable"], gst=d["cgst"] + d["sgst"] + d["igst"], round_off=d["round_off"], total=d["total"], lines=lines, raw=d)
    return head


class DocDialog(QDialog):
    """Full view of one document with Edit / Cancel / Print."""

    def __init__(self, conn, kind, doc_id, main=None, parent=None):
        super().__init__(parent or main)
        self.conn, self.kind, self.doc_id, self.main = conn, kind, doc_id, main
        self.changed = False
        d = load_doc(conn, kind, doc_id)
        self.d = d
        self.setWindowTitle(f"{d['title']} {d['no']}")
        self.resize(1000, 640)
        v = QVBoxLayout(self); v.setContentsMargins(24, 20, 24, 20); v.setSpacing(10)
        v.addWidget(label(f"{d['title']}  {d['no']}", "h1"))
        status = {"ACTIVE": "", "CANCELLED": f" &nbsp; <b style='color:{RED}'>CANCELLED</b>" + (f" ({d['cancel_reason']})" if d["cancel_reason"] else "")}.get(d["status"], "")
        if d["historical"]:
            status += f" &nbsp; <span style='color:{AMBER}'><b>Imported from Shakthi – view only</b></span>"
        head = QLabel(f"<b>{d['party_label']}:</b> {d['party']} &nbsp;·&nbsp; <b>Date:</b> {fmt_date(d['date'])} &nbsp;·&nbsp; {d['extra']}{status}")
        head.setTextFormat(Qt.RichText); head.setWordWrap(True); v.addWidget(head)
        t = make_table(["#", "Medicine", "Batch", "Exp", "Qty", "Free", "Rate", "Disc %", "GST %", "Amount"],
                       [40, 320, 110, 80, 70, 70, 90, 70, 70, 120], stretch=1)
        fill(t, [[i] + r for i, r in enumerate(d["lines"], 1)], numeric_cols=(0, 4, 5, 6, 7, 8, 9))
        v.addWidget(t, 1)
        tot = QLabel(f"Taxable {money(d['taxable'])} &nbsp; GST {money(d['gst'])} &nbsp; Round off {d['round_off']:.2f} &nbsp; "
                     f"<span style='font-size:20px'><b>₹ {money(d['total'])}</b></span>")
        tot.setTextFormat(Qt.RichText); tot.setAlignment(Qt.AlignRight); v.addWidget(tot)
        bar = QHBoxLayout()
        editable = d["status"] == "ACTIVE" and not d["historical"]
        if kind == "S":
            pr = QPushButton("Print / PDF"); pr.clicked.connect(self.print_pdf); bar.addWidget(pr)
        if editable:
            ed = QPushButton("Edit this bill"); ed.setObjectName("primary"); ed.clicked.connect(self.edit); bar.addWidget(ed)
            cn = QPushButton("Cancel this bill"); cn.setObjectName("danger"); cn.clicked.connect(self.cancel_doc); bar.addWidget(cn)
        bar.addStretch(1)
        cl = QPushButton("Close"); cl.clicked.connect(self.accept); bar.addWidget(cl)
        v.addLayout(bar)

    def print_pdf(self):
        ok, p = guard(self, invoice_pdf.invoice_pdf, self.conn, self.doc_id)
        if ok:
            open_file(p)

    def edit(self):
        if self.main:
            self.accept()
            self.main.edit_document(self.kind, self.doc_id)

    def cancel_doc(self):
        if not ask(self, f"Cancel {self.d['title'].lower()} {self.d['no']}?\n\nStock and the party's account are put back as if it was never made. "
                         "The entry stays in the list marked CANCELLED.", "Cancel bill", "Yes, cancel it", "No, keep it"):
            return
        if self.kind == "S":
            ok, _ = guard(self, trading.cancel_sale, self.conn, self.doc_id, "Cancelled by user")
        elif self.kind == "P":
            ok, _ = guard(self, trading.cancel_purchase, self.conn, self.doc_id, "Cancelled by user")
        else:
            ok, _ = guard(self, trading.cancel_return, self.conn, self.doc_id)
        if ok:
            self.changed = True
            if self.main:
                self.main.toast(f"{self.d['no']} cancelled")
            self.accept()


def show_document(parent, conn, kind, doc_id, main=None):
    dlg = DocDialog(conn, kind, doc_id, main, parent)
    dlg.exec()
    return dlg.changed


class _Tab(Page):
    def __init__(self, conn, main, kind):
        super().__init__(conn, main)
        self.kind = kind
        v = QVBoxLayout(self); v.setContentsMargins(0, 8, 0, 0); v.setSpacing(10)
        bar = QHBoxLayout()
        self.q = QLineEdit(); self.q.setPlaceholderText("Search by number, party name or area…"); self.q.setMinimumWidth(320)
        self.d1, self.d2 = date_edit(), date_edit()
        self.go = QPushButton("Show"); self.go.setObjectName("primary")
        for t, w in (("Search", self.q), ("From", self.d1), ("To", self.d2)):
            col = QVBoxLayout(); col.setSpacing(2); col.addWidget(label(t, "muted")); col.addWidget(w); bar.addLayout(col)
        bar.addWidget(self.go, 0, Qt.AlignBottom); bar.addStretch(1)
        v.addLayout(bar)
        heads = {"S": ["Date", "Invoice no", "Customer", "Payment", "Amount", "Status"],
                 "P": ["Date", "Entry no", "Supplier", "Supplier bill", "Amount", "Status"],
                 "R": ["Date", "Number", "Party", "Type", "Amount", "Status"]}[kind]
        self.table = make_table(heads, [110, 170, 340, 150, 130, 160], stretch=2)
        v.addWidget(self.table, 1)
        self.note = QLabel(""); self.note.setObjectName("muted"); v.addWidget(self.note)
        b = QHBoxLayout()
        self.open_btn = QPushButton("Open  (Enter)"); self.open_btn.setObjectName("primary")
        self.edit_btn = QPushButton("Edit")
        b.addWidget(self.open_btn); b.addWidget(self.edit_btn); b.addStretch(1)
        v.addLayout(b)
        self.ids = []
        self.go.clicked.connect(self.run); self.q.returnPressed.connect(self.run)
        self.open_btn.clicked.connect(self.open_sel); self.edit_btn.clicked.connect(self.edit_sel)
        self.table.cellDoubleClicked.connect(lambda *_: self.open_sel())
        from PySide6.QtGui import QKeySequence, QShortcut
        QShortcut(QKeySequence("Return"), self.table, activated=self.open_sel, context=Qt.WidgetWithChildrenShortcut)

    def reset_dates(self):
        a, b = (self.main.fy_dates() if self.main else ("2000-04-01", "2999-12-31"))
        from PySide6.QtCore import QDate
        self.d1.setDate(QDate.fromString(a, "yyyy-MM-dd")); self.d2.setDate(QDate.fromString(b, "yyyy-MM-dd"))

    def run(self):
        rows = list_docs(self.conn, self.kind, qdate_to_iso(self.d1.date()), qdate_to_iso(self.d2.date()), self.q.text())
        self.ids, out, colors = [], [], {}
        for i, r in enumerate(rows):
            self.ids.append(r[0])
            st = {"ACTIVE": "", "CANCELLED": "CANCELLED"}.get(r[6], r[6].title())
            if r[7]:
                st = (st + " · " if st else "") + "Imported"
            mid = r[4].title() if self.kind == "S" else r[4]
            out.append([fmt_date(r[1]), r[2], r[3], mid, f"{r[5]:,.2f}", st])
            if r[6] == "CANCELLED":
                colors[i] = QColor(RED)
        fill(self.table, out, numeric_cols=(4,), colors=colors)
        self.note.setText(f"{len(rows)} shown" + ("  (first 1,500 – narrow the dates or search to see others)" if len(rows) >= 1500 else "")
                          + "   ·   double-click a line to see the full bill")

    def current(self):
        r = self.table.currentRow()
        if 0 <= r < len(self.ids):
            return self.ids[r]
        info(self, "Click a bill in the list first.")
        return None

    def open_sel(self):
        i = self.current()
        if i and show_document(self, self.conn, self.kind, i, self.main):
            self.run()

    def edit_sel(self):
        i = self.current()
        if i and self.main:
            self.main.edit_document(self.kind, i)


class BillsPage(Page):
    def __init__(self, conn, main=None):
        super().__init__(conn, main)
        v = QVBoxLayout(self); v.setContentsMargins(32, 26, 32, 24); v.setSpacing(10)
        v.addLayout(self.title_bar("Saved bills", "Find any bill you have already saved – open it, change it, cancel it or print it again."))
        self.tabs = QTabWidget()
        self.tab = {k: _Tab(conn, main, k) for k in ("S", "P", "R")}
        self.tabs.addTab(self.tab["S"], "Sales"); self.tabs.addTab(self.tab["P"], "Purchases"); self.tabs.addTab(self.tab["R"], "Returns")
        v.addWidget(self.tabs, 1)
        self.tabs.currentChanged.connect(lambda i: self.tab["SPR"[i]].run())

    def show_kind(self, kind):
        self.tabs.setCurrentIndex("SPR".index(kind))

    def refresh(self):
        for t in self.tab.values():
            t.reset_dates()
        self.tab["SPR"[self.tabs.currentIndex()]].run()
