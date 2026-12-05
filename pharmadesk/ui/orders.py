"""Orders & challans: sales orders, purchase orders, delivery challans, pro-forma invoices."""
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QComboBox, QDialog, QDoubleSpinBox, QHBoxLayout, QLabel, QLineEdit, QPushButton, QSpinBox, QTabWidget, QVBoxLayout,
)

from .. import invoice_pdf, masters, orders, paths, trading
from ..core import fmt_date, fmt_expiry, today_iso
from .common import (
    AMBER, GREEN, RED, ItemSearch, Page, PartyCombo, ask, card, date_edit, fill, guard, info, label, make_table, money, open_file,
    qdate_to_iso, warn,
)

PARTY_LABEL = {"SO": "Customer", "PF": "Customer", "DC": "Customer", "PO": "Supplier"}
HINT = {"SO": "A customer's order. No stock or account effect until you bill it.",
        "PO": "An order to a supplier. No stock or account effect until the goods arrive and you enter the purchase.",
        "DC": "Goods sent to the customer now, billed later. Stock goes down immediately.",
        "PF": "A quotation / pro-forma. No stock or account effect."}


class OrderDialog(QDialog):
    """Create a new order / challan / pro-forma."""

    def __init__(self, conn, kind, main=None, parent=None):
        super().__init__(parent or main)
        self.conn, self.kind, self.main = conn, kind, main
        self.lines, self.cur = [], None
        self.saved_id = None
        self.setWindowTitle("New " + orders.KINDS[kind].lower()); self.resize(1000, 640)
        v = QVBoxLayout(self); v.setContentsMargins(24, 20, 24, 20); v.setSpacing(10)
        v.addWidget(label("New " + orders.KINDS[kind].lower(), "h1")); v.addWidget(label(HINT[kind], "muted"))
        top = QHBoxLayout()
        self.party = PartyCombo(conn, "S" if kind == "PO" else "C"); self.party.setMinimumWidth(320)
        self.date = date_edit(); self.note = QLineEdit(); self.note.setPlaceholderText("Remarks (optional)")
        for t, w in ((PARTY_LABEL[kind], self.party), ("Date", self.date), ("Remarks", self.note)):
            col = QVBoxLayout(); col.setSpacing(2); col.addWidget(label(t, "muted")); col.addWidget(w); top.addLayout(col, 3 if t == PARTY_LABEL[kind] else 2 if t == "Remarks" else 1)
        v.addLayout(top)
        ent = QHBoxLayout()
        self.search = ItemSearch(conn, lambda: qdate_to_iso(self.date.date())); self.search.setMinimumWidth(300)
        self.batch = QComboBox(); self.batch.setMinimumWidth(220)
        self.qty = QSpinBox(); self.qty.setRange(0, 999999); self.qty.setButtonSymbols(QSpinBox.NoButtons)
        self.free = QSpinBox(); self.free.setRange(0, 999999); self.free.setButtonSymbols(QSpinBox.NoButtons)
        self.rate = QDoubleSpinBox(); self.rate.setRange(0, 999999); self.rate.setDecimals(2); self.rate.setButtonSymbols(QDoubleSpinBox.NoButtons)
        self.disc = QDoubleSpinBox(); self.disc.setRange(0, 100); self.disc.setDecimals(2); self.disc.setButtonSymbols(QDoubleSpinBox.NoButtons)
        self.add = QPushButton("Add  ↵"); self.add.setObjectName("primary")
        cols = [("Medicine", self.search)] + ([("Batch", self.batch)] if kind == "DC" else []) + [("Qty", self.qty), ("Free", self.free), ("Rate", self.rate), ("Disc %", self.disc), ("", self.add)]
        for t, w in cols:
            col = QVBoxLayout(); col.setSpacing(2); col.addWidget(label(t, "muted")); col.addWidget(w); ent.addLayout(col, 3 if t == "Medicine" else 1)
        v.addLayout(ent)
        self.table = make_table(["#", "Medicine", "Batch", "Qty", "Free", "Rate", "Disc %", "GST %", "Amount"], [40, 340, 110, 70, 70, 90, 70, 70, 120], stretch=1)
        v.addWidget(self.table, 1)
        bot = QHBoxLayout()
        self.edit_btn = QPushButton("Change line"); self.rem = QPushButton("Remove line"); self.rem.setObjectName("danger")
        self.total = QLabel(""); self.save_btn = QPushButton("Save"); self.save_btn.setObjectName("primary")
        cancel = QPushButton("Close"); cancel.clicked.connect(self.reject)
        bot.addWidget(self.edit_btn); bot.addWidget(self.rem); bot.addStretch(1); bot.addWidget(self.total); bot.addWidget(cancel); bot.addWidget(self.save_btn)
        v.addLayout(bot)
        self.search.picked.connect(self.pick); self.add.clicked.connect(self.add_line)
        self.disc.lineEdit().returnPressed.connect(self.add_line)
        self.rem.clicked.connect(self.remove); self.edit_btn.clicked.connect(self.edit_line)
        self.table.cellDoubleClicked.connect(lambda *_: self.edit_line())
        self.save_btn.clicked.connect(self.save)

    def inter(self):
        pid = self.party.party_id()
        from ..core import is_interstate
        return bool(pid) and is_interstate(masters.get_company(self.conn)["state_code"], masters.get_party(self.conn, pid)["state_code"])

    def pick(self, x):
        self.cur = x
        it = masters.get_item(self.conn, x["id"])
        self.rate.setValue((it["pur_rate"] if self.kind == "PO" else it["sale_rate"]) or 0)
        if self.kind == "DC":
            self.batch.clear()
            for b in trading.available_batches(self.conn, x["id"], qdate_to_iso(self.date.date())):
                self.batch.addItem(f"{b['batch_no']} · exp {fmt_expiry(b['expiry'])} · qty {b['qty']}", b)
            if not self.batch.count():
                warn(self, "No saleable stock of this medicine."); self.cur = None; return
        self.qty.setFocus(); self.qty.selectAll()

    def add_line(self):
        if not self.cur:
            warn(self, "Type a medicine name and pick it from the list first."); return
        if self.qty.value() <= 0:
            warn(self, "Enter the quantity."); return
        b = self.batch.currentData() if self.kind == "DC" else None
        if b and self.qty.value() + self.free.value() > b["qty"] - sum(l["qty"] + l["free_qty"] for l in self.lines if l["batch_id"] == b["id"]):
            warn(self, "That is more than the stock left in this batch."); return
        self.lines.append(dict(item_id=self.cur["id"], name=self.cur["name"], batch_id=b["id"] if b else None, batch_no=b["batch_no"] if b else "",
                               qty=self.qty.value(), free_qty=self.free.value(), rate=self.rate.value(), disc_pct=self.disc.value(), gst_rate=self.cur["gst_rate"]))
        self.cur = None; self.batch.clear(); self.search.clear()
        for w in (self.qty, self.free, self.rate, self.disc):
            w.setValue(0)
        self.render(); self.search.setFocus()

    def remove(self):
        r = self.table.currentRow()
        if 0 <= r < len(self.lines):
            del self.lines[r]; self.render()
        else:
            info(self, "Click the line you want to remove first.")

    def edit_line(self):
        r = self.table.currentRow()
        if not (0 <= r < len(self.lines)):
            info(self, "Click the line you want to change first."); return
        l = self.lines.pop(r); self.render()
        self.search.setText(l["name"])
        self.pick(dict(masters.get_item(self.conn, l["item_id"]), stock=0))
        if self.kind == "DC":
            for k in range(self.batch.count()):
                if self.batch.itemData(k)["id"] == l["batch_id"]:
                    self.batch.setCurrentIndex(k)
        self.qty.setValue(l["qty"]); self.free.setValue(l["free_qty"]); self.rate.setValue(l["rate"]); self.disc.setValue(l["disc_pct"])

    def render(self):
        inter = self.inter()
        rows = [[i, l["name"], l["batch_no"], l["qty"], l["free_qty"] or "", f"{l['rate']:.2f}", f"{l['disc_pct']:g}" if l["disc_pct"] else "",
                 f"{l['gst_rate']:g}", money(trading.preview_totals([l], inter)["total"])] for i, l in enumerate(self.lines, 1)]
        fill(self.table, rows, numeric_cols=(0, 3, 4, 5, 6, 7, 8))
        self.total.setText(f"<b style='font-size:18px'>₹ {money(trading.preview_totals(self.lines, inter)['total'])}</b>" if self.lines else "")

    def save(self):
        pid = self.party.party_id()
        if not pid:
            warn(self, f"Choose the {PARTY_LABEL[self.kind].lower()}."); return
        ok, oid = guard(self, orders.create_order, self.conn, self.kind, pid, qdate_to_iso(self.date.date()), self.lines, self.note.text())
        if ok:
            self.saved_id = oid
            if self.main:
                self.main.toast(f"{orders.get_order(self.conn, oid)['doc_no']} saved")
            self.accept()


class OrderView(QDialog):
    def __init__(self, conn, oid, main=None, parent=None):
        super().__init__(parent or main)
        self.conn, self.oid, self.main = conn, oid, main
        self.changed = False
        self.o = o = orders.get_order(conn, oid)
        self.setWindowTitle(f"{orders.KINDS[o['kind']]} {o['doc_no']}"); self.resize(960, 600)
        v = QVBoxLayout(self); v.setContentsMargins(24, 20, 24, 20)
        v.addWidget(label(f"{orders.KINDS[o['kind']]}  {o['doc_no']}", "h1"))
        st = {"OPEN": f"<b style='color:{GREEN}'>OPEN</b>", "CLOSED": f"<b>BILLED</b> as {o['converted_to']}", "CANCELLED": f"<b style='color:{RED}'>CANCELLED</b>"}[o["status"]]
        h = QLabel(f"<b>{PARTY_LABEL[o['kind']]}:</b> {o['party_name']} &nbsp;·&nbsp; <b>Date:</b> {fmt_date(o['date'])} &nbsp;·&nbsp; {st}"
                   + (f" &nbsp;·&nbsp; {o['narration']}" if o["narration"] else ""))
        h.setTextFormat(Qt.RichText); v.addWidget(h)
        t = make_table(["#", "Medicine", "Batch", "Qty", "Free", "Rate", "Disc %", "GST %", "Amount"], [40, 340, 110, 70, 70, 90, 70, 70, 120], stretch=1)
        fill(t, [[i, l["item"], l["batch_no"] or "", l["qty"], l["free_qty"] or "", f"{l['rate']:.2f}", f"{l['disc_pct']:g}" if l["disc_pct"] else "",
                  f"{l['gst_rate']:g}", money(l["amount"])] for i, l in enumerate(o["lines"], 1)], numeric_cols=(0, 3, 4, 5, 6, 7, 8))
        v.addWidget(t, 1)
        tot = QLabel(f"<b style='font-size:20px'>₹ {money(o['total'])}</b>"); tot.setTextFormat(Qt.RichText); tot.setAlignment(Qt.AlignRight); v.addWidget(tot)
        bar = QHBoxLayout()
        pr = QPushButton("Print / PDF"); pr.clicked.connect(self.pdf); bar.addWidget(pr)
        if o["status"] == "OPEN":
            lab = "Receive goods (make purchase)" if o["kind"] == "PO" else "Make sales bill"
            cv = QPushButton(lab); cv.setObjectName("primary"); cv.clicked.connect(self.convert); bar.addWidget(cv)
            cn = QPushButton("Cancel"); cn.setObjectName("danger"); cn.clicked.connect(self.cancel); bar.addWidget(cn)
        bar.addStretch(1)
        cl = QPushButton("Close"); cl.clicked.connect(self.accept); bar.addWidget(cl); v.addLayout(bar)

    def pdf(self):
        o = self.o
        cols = ["#", "Medicine", "Batch", "Qty", "Free", "Rate", "Disc %", "GST %", "Amount"]
        rows = [[i, l["item"], l["batch_no"] or "", l["qty"], l["free_qty"] or "", f"{l['rate']:.2f}", f"{l['disc_pct']:g}" if l["disc_pct"] else "",
                 f"{l['gst_rate']:g}", f"{l['amount']:.2f}"] for i, l in enumerate(o["lines"], 1)]
        rows.append(["", "TOTAL", "", "", "", "", "", "", f"{o['total']:.2f}"])
        out = paths.invoice_dir() / (o["doc_no"].replace("/", "-") + ".pdf")
        ok, _ = guard(self, invoice_pdf.table_pdf, f"{orders.KINDS[o['kind']]} {o['doc_no']} – {o['party_name']}", cols, rows, str(out), fmt_date(o["date"]))
        if ok:
            open_file(out)

    def convert(self):
        if self.main:
            self.accept()
            self.main.convert_order(self.oid)

    def cancel(self):
        msg = "Cancel this document?" + ("\n\nThe stock it sent out is put back." if self.o["kind"] == "DC" else "")
        if ask(self, msg, "Cancel", "Yes, cancel", "No"):
            ok, _ = guard(self, orders.cancel_order, self.conn, self.oid)
            if ok:
                self.changed = True; self.accept()


class _OTab(Page):
    def __init__(self, conn, main, kind):
        super().__init__(conn, main)
        self.kind, self.ids = kind, []
        v = QVBoxLayout(self); v.setContentsMargins(0, 8, 0, 0); v.setSpacing(10)
        bar = QHBoxLayout()
        self.q = QLineEdit(); self.q.setPlaceholderText("Search by number or name…"); self.q.setMinimumWidth(260)
        self.d1, self.d2 = date_edit(), date_edit()
        self.status = QComboBox(); self.status.addItem("All", None); self.status.addItem("Open", "OPEN"); self.status.addItem("Billed", "CLOSED"); self.status.addItem("Cancelled", "CANCELLED")
        self.status.setCurrentIndex(1)
        self.new = QPushButton("+ New " + orders.KINDS[kind].lower()); self.new.setObjectName("primary")
        for t, w in (("Search", self.q), ("From", self.d1), ("To", self.d2), ("Show", self.status)):
            col = QVBoxLayout(); col.setSpacing(2); col.addWidget(label(t, "muted")); col.addWidget(w); bar.addLayout(col)
        bar.addStretch(1); bar.addWidget(self.new, 0, Qt.AlignBottom); v.addLayout(bar)
        self.table = make_table(["Date", "Number", PARTY_LABEL[kind], "Amount", "Status", "Billed as"], [110, 170, 340, 130, 120, 180], stretch=2)
        v.addWidget(self.table, 1)
        self.note = QLabel(HINT[kind] + "   ·   double-click to open"); self.note.setObjectName("muted"); v.addWidget(self.note)
        self.q.textChanged.connect(self.run); self.status.currentIndexChanged.connect(self.run)
        self.d1.dateChanged.connect(self.run); self.d2.dateChanged.connect(self.run)
        self.new.clicked.connect(self.new_doc); self.table.cellDoubleClicked.connect(lambda *_: self.open_sel())

    def reset_dates(self):
        from PySide6.QtCore import QDate
        a = (self.main.fy_dates()[0] if self.main else "2000-04-01")
        for w, d in ((self.d1, a), (self.d2, "2999-12-31" if False else today_iso())):
            w.blockSignals(True); w.setDate(QDate.fromString(d, "yyyy-MM-dd")); w.blockSignals(False)

    def run(self, *_):
        rows = orders.list_orders(self.conn, self.kind, qdate_to_iso(self.d1.date()), qdate_to_iso(self.d2.date()), self.q.text(), self.status.currentData())
        self.ids = [r[0] for r in rows]
        colors = {i: QColor(RED) for i, r in enumerate(rows) if r[5] == "CANCELLED"}
        fill(self.table, [[fmt_date(r[1]), r[2], r[3], f"{r[4]:,.2f}", {"OPEN": "Open", "CLOSED": "Billed", "CANCELLED": "Cancelled"}[r[5]], r[6]] for r in rows],
             numeric_cols=(3,), colors=colors)

    def new_doc(self):
        dlg = OrderDialog(self.conn, self.kind, self.main, self)
        if dlg.exec() and dlg.saved_id:
            self.run()
            show = OrderView(self.conn, dlg.saved_id, self.main, self); show.exec(); self.run()

    def open_sel(self):
        r = self.table.currentRow()
        if not (0 <= r < len(self.ids)):
            info(self, "Click a line first."); return
        OrderView(self.conn, self.ids[r], self.main, self).exec()
        self.run()


class OrdersPage(Page):
    def __init__(self, conn, main=None):
        super().__init__(conn, main)
        v = QVBoxLayout(self); v.setContentsMargins(32, 26, 32, 24); v.setSpacing(10)
        v.addLayout(self.title_bar("Orders & challans", "Sales orders, purchase orders, delivery challans and pro-forma invoices – turn any of them into a bill in one click."))
        self.tabs = QTabWidget()
        self.tab = {k: _OTab(conn, main, k) for k in ("SO", "PO", "DC", "PF")}
        for k, name in (("SO", "Sales orders"), ("PO", "Purchase orders"), ("DC", "Delivery challans"), ("PF", "Pro-forma invoices")):
            self.tabs.addTab(self.tab[k], name)
        v.addWidget(self.tabs, 1)
        self.keys = ["SO", "PO", "DC", "PF"]
        self.tabs.currentChanged.connect(lambda i: self.tab[self.keys[i]].run())

    def refresh(self):
        for t in self.tab.values():
            t.reset_dates()
        self.tab[self.keys[self.tabs.currentIndex()]].run()
