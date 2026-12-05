"""Receipts from customers and payments to suppliers (F4)."""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QComboBox, QDoubleSpinBox, QHBoxLayout, QLabel, QLineEdit, QPushButton, QTabWidget, QTableWidgetItem, QVBoxLayout,
    QWidget,
)

from .. import accounts, finance
from ..core import fmt_date
from .common import GREEN, RED, Page, PartyCombo, ask, card, date_edit, fill, guard, label, make_table, money, qdate_to_iso, warn


class _Entry(QWidget):
    def __init__(self, conn, ptype, main):
        super().__init__()
        self.conn, self.ptype, self.main = conn, ptype, main
        self.bills = []
        root = QVBoxLayout(self)
        top = QHBoxLayout()
        self.party = PartyCombo(conn, ptype); self.party.setMinimumWidth(320)
        self.date = date_edit()
        self.amount = QDoubleSpinBox(); self.amount.setRange(0, 99999999); self.amount.setDecimals(2); self.amount.setButtonSymbols(QDoubleSpinBox.NoButtons)
        self.mode = QComboBox(); self.mode.addItems(["Cash", "UPI", "Cheque", "Bank transfer", "Card"])
        self.ref = QLineEdit(); self.ref.setPlaceholderText("Cheque / UTR no (optional)")
        word = "Received from" if ptype == "C" else "Paid to"
        self.bank = QComboBox(); self.bank.setMinimumWidth(130)
        for t, w in ((word, self.party), ("Date", self.date), ("Amount", self.amount), ("Mode", self.mode), ("Bank", self.bank), ("Reference", self.ref)):
            col = QVBoxLayout(); col.setSpacing(2); col.addWidget(label(t, "muted")); col.addWidget(w); top.addLayout(col)
        root.addWidget(card(top))
        self.bal = QLabel(""); root.addWidget(self.bal)
        root.addWidget(label("Pending bills – leave the 'Settle' column empty to settle the oldest bills first, or type amounts to choose bills yourself.", "muted"))
        self.table = make_table(["Bill no", "Date", "Age (days)", "Bill amount", "Pending", "Settle now"], [150, 100, 90, 110, 110, 110], stretch=0)
        self.table.setEditTriggers(self.table.EditTrigger.DoubleClicked | self.table.EditTrigger.SelectedClicked | self.table.EditTrigger.AnyKeyPressed)
        root.addWidget(self.table, 1)
        self.narr = QLineEdit(); self.narr.setPlaceholderText("Note (optional)")
        self.save_btn = QPushButton("Save receipt" if ptype == "C" else "Save payment"); self.save_btn.setObjectName("primary")
        b = QHBoxLayout(); b.addWidget(self.narr, 1); b.addWidget(self.save_btn); root.addLayout(b)
        self.party.currentIndexChanged.connect(self.load); self.party.lineEdit().editingFinished.connect(self.load)
        self.save_btn.clicked.connect(self.save)
        self.mode.currentIndexChanged.connect(self.mode_changed)
        self._pid = None
        self.load_banks()

    def load_banks(self):
        self.bank.clear(); self.bank.addItem("—", None)
        for b in finance.list_banks(self.conn):
            self.bank.addItem(b["name"], b["id"])
        self.mode_changed()

    def mode_changed(self, *_):
        self.bank.setVisible(self.mode.currentText().lower() != "cash" and self.bank.count() > 1)

    def load(self, *_):
        pid = self.party.party_id()
        if pid == self._pid:
            return
        self._pid = pid
        self.bills = accounts.pending_bills(self.conn, pid, qdate_to_iso(self.date.date())) if pid else []
        bal = accounts.party_balance(self.conn, pid) if pid else 0
        self.bal.setText(f"{'Outstanding' if self.ptype == 'C' else 'We owe'}: <b>₹ {money(bal)}</b>" if pid else "")
        self.table.setRowCount(len(self.bills))
        for r, b in enumerate(self.bills):
            for c, v in enumerate([b["doc_no"], fmt_date(b["date"]), b["age_days"], money(b["total"]), money(b["pending"]), ""]):
                it = QTableWidgetItem(str(v))
                if c >= 2:
                    it.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
                if c != 5:
                    it.setFlags(it.flags() & ~Qt.ItemIsEditable)
                self.table.setItem(r, c, it)

    def reload(self):
        self.party.reload(); self._pid = -1; self.load(); self.load_banks()

    def save(self):
        pid = self.party.party_id()
        if not pid:
            warn(self, "Choose the party."); return
        amt = self.amount.value()
        manual = []
        for r, b in enumerate(self.bills):
            t = (self.table.item(r, 5).text() if self.table.item(r, 5) else "").strip().replace(",", "")
            if t:
                try:
                    v = float(t)
                except ValueError:
                    warn(self, f"'{t}' is not a number in the Settle column."); return
                if v > 0:
                    manual.append((b["doc_type"], b["doc_id"], v))
        if manual and amt <= 0:
            amt = round(sum(m[2] for m in manual), 2)
        ok, _ = guard(self, accounts.save_receipt, self.conn, pid, qdate_to_iso(self.date.date()), amt, self.mode.currentText().upper(),
                      self.ref.text(), self.narr.text(), manual or None, None, self.bank.currentData() if self.mode.currentText().lower() != "cash" else None)
        if ok:
            self.main.toast(("Receipt" if self.ptype == "C" else "Payment") + f" of ₹ {money(amt)} saved")
            self.amount.setValue(0); self.ref.clear(); self.narr.clear(); self._pid = -1; self.load()


class _Multi(QWidget):
    """Several customers paying on the same day: add them one by one, save all together."""

    def __init__(self, conn, main):
        super().__init__()
        self.conn, self.main, self.rows = conn, main, []
        v = QVBoxLayout(self); v.setSpacing(10)
        v.addWidget(label("Add each customer and the amount they paid. Every receipt settles that customer's oldest bills first.", "muted"))
        top = QHBoxLayout()
        self.date = date_edit(); self.mode = QComboBox(); self.mode.addItems(["Cash", "UPI", "Cheque", "Bank transfer"])
        for t, w in (("Date", self.date), ("Mode", self.mode)):
            col = QVBoxLayout(); col.setSpacing(2); col.addWidget(label(t, "muted")); col.addWidget(w); top.addLayout(col)
        top.addStretch(1); v.addLayout(top)
        row = QHBoxLayout()
        self.party = PartyCombo(conn, "C"); self.party.setMinimumWidth(320)
        self.amount = QDoubleSpinBox(); self.amount.setRange(0, 99999999); self.amount.setDecimals(2); self.amount.setButtonSymbols(QDoubleSpinBox.NoButtons)
        self.ref = QLineEdit(); self.ref.setPlaceholderText("Cheque / ref no (optional)")
        self.add = QPushButton("Add  ↵"); self.add.setObjectName("primary")
        for t, w in (("Customer", self.party), ("Amount ₹", self.amount), ("Reference", self.ref)):
            col = QVBoxLayout(); col.setSpacing(2); col.addWidget(label(t, "muted")); col.addWidget(w); row.addLayout(col)
        row.addWidget(self.add, 0, Qt.AlignBottom); v.addLayout(row)
        self.table = make_table(["#", "Customer", "Amount", "Reference"], [40, 420, 130, 200], stretch=1); v.addWidget(self.table, 1)
        b = QHBoxLayout(); self.rem = QPushButton("Remove line"); self.rem.setObjectName("danger")
        self.total = QLabel(""); self.save_btn = QPushButton("Save all receipts"); self.save_btn.setObjectName("primary")
        b.addWidget(self.rem); b.addStretch(1); b.addWidget(self.total); b.addWidget(self.save_btn); v.addLayout(b)
        self.add.clicked.connect(self.add_row); self.amount.lineEdit().returnPressed.connect(self.add_row)
        self.rem.clicked.connect(self.remove); self.save_btn.clicked.connect(self.save)

    def reload(self):
        self.party.reload()

    def add_row(self):
        pid = self.party.party_id()
        if not pid:
            warn(self, "Choose the customer."); return
        if self.amount.value() <= 0:
            warn(self, "Enter the amount."); return
        self.rows.append((pid, self.party.currentText(), self.amount.value(), self.ref.text().strip()))
        self.party.setCurrentIndex(0); self.amount.setValue(0); self.ref.clear(); self.render(); self.party.setFocus()

    def remove(self):
        r = self.table.currentRow()
        if 0 <= r < len(self.rows):
            del self.rows[r]; self.render()

    def render(self):
        fill(self.table, [[i, r[1], f"{r[2]:,.2f}", r[3]] for i, r in enumerate(self.rows, 1)], numeric_cols=(0, 2))
        self.total.setText(f"<b style='font-size:18px'>₹ {money(sum(r[2] for r in self.rows))}</b>  ·  {len(self.rows)} customers" if self.rows else "")

    def save(self):
        if not self.rows:
            warn(self, "Add at least one customer."); return
        mode = {"Cash": "CASH", "UPI": "UPI", "Cheque": "CHEQUE", "Bank transfer": "NEFT"}[self.mode.currentText()]
        ok, ids = guard(self, accounts.save_receipts_batch, self.conn, qdate_to_iso(self.date.date()), mode, [(r[0], r[2], r[3]) for r in self.rows])
        if ok:
            if self.main:
                self.main.toast(f"{len(ids)} receipts saved")
            self.rows = []; self.render()
            pg = self.parent()
            while pg is not None and not isinstance(pg, ReceiptsPage):
                pg = pg.parent()
            if pg:
                pg.refresh()


class ReceiptsPage(Page):
    def __init__(self, conn, main=None):
        super().__init__(conn, main)
        root = QVBoxLayout(self); root.setContentsMargins(32, 26, 32, 24)
        root.addLayout(self.title_bar("Receipts & payments", "Record money received from customers and paid to suppliers."))
        self.tabs = QTabWidget()
        self.rc = _Entry(conn, "C", main); self.py = _Entry(conn, "S", main)
        self.multi = _Multi(conn, main)
        self.tabs.addTab(self.rc, "Receipt from customer"); self.tabs.addTab(self.multi, "Multi-customer receipt"); self.tabs.addTab(self.py, "Payment to supplier")
        root.addWidget(self.tabs, 2)
        root.addWidget(label("Recent entries", "muted"))
        self.recent = make_table(["Doc no", "Date", "Party", "Mode", "Amount", "Status"], [140, 100, 300, 100, 110, 100], stretch=2)
        root.addWidget(self.recent, 1)
        b = QHBoxLayout(); self.cancel_btn = QPushButton("Cancel selected entry"); self.cancel_btn.setObjectName("danger")
        b.addStretch(1); b.addWidget(self.cancel_btn); root.addLayout(b)
        self.cancel_btn.clicked.connect(self.cancel)
        self._ids = []

    def refresh(self):
        self.rc.reload(); self.py.reload(); self.multi.reload()
        rows = self.conn.execute("SELECT r.id, r.doc_no, r.date, p.name, r.mode, r.amount, r.status FROM receipts r JOIN parties p ON p.id=r.party_id "
                                 "ORDER BY r.date DESC, r.id DESC LIMIT 40").fetchall()
        self._ids = [r["id"] for r in rows]
        fill(self.recent, [[r["doc_no"], fmt_date(r["date"]), r["name"], r["mode"], r["amount"], r["status"].title()] for r in rows], numeric_cols=(4,))

    def cancel(self):
        r = self.recent.currentRow()
        if not (0 <= r < len(self._ids)):
            warn(self, "Click an entry in the list first."); return
        if ask(self, "Cancel this entry? The bills it settled become pending again.", yes="Cancel entry", no="Keep"):
            ok, _ = guard(self, accounts.cancel_receipt, self.conn, self._ids[r])
            if ok:
                self.refresh()
