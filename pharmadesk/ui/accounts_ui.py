"""Accounts & banking (F12): cash / bank book, expenses, cheque returns, bank slips, day book, profit & loss, GST portal files."""
from PySide6.QtCore import QDate, Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QComboBox, QDoubleSpinBox, QFileDialog, QHBoxLayout, QLabel, QLineEdit, QPushButton, QSpinBox, QTabWidget, QVBoxLayout, QWidget,
)

from .. import exporter, finance, govjson, paths
from ..core import fmt_date, today_iso
from .common import GREEN, RED, Page, ask, card, date_edit, fill, guard, info, label, make_table, money, open_file, qdate_to_iso, warn
from .forms import FormDialog


def _range_bar(widget_parent, extra=()):
    """From / To dates (this month by default) + any extra widgets. Returns (layout, d1, d2)."""
    bar = QHBoxLayout()
    d1 = date_edit(); d2 = date_edit()
    d1.setDate(QDate(QDate.currentDate().year(), QDate.currentDate().month(), 1))
    for t, w in (("From", d1), ("To", d2)) + tuple(extra):
        col = QVBoxLayout(); col.setSpacing(2); col.addWidget(label(t, "muted")); col.addWidget(w); bar.addLayout(col)
    return bar, d1, d2


def _acc_combo(conn, with_all_banks=True, with_cash=True):
    c = QComboBox(); c.setMinimumWidth(190)
    if with_cash:
        c.addItem("Cash", finance.CASH)
    if with_all_banks:
        c.addItem("All banks together", "BANK")
    for b in finance.list_banks(conn):
        c.addItem(b["name"], f"BANK:{b['id']}")
    return c


def _save_table(parent, cols, rows, title):
    if not rows:
        info(parent, "Nothing to save – show the report first."); return
    path, _ = QFileDialog.getSaveFileName(parent, "Save", str(paths.export_dir() / f"{title} {today_iso()}.xlsx"), "*.xlsx")
    if path:
        ok, _ = guard(parent, exporter.write_table, path, cols, rows, title)
        if ok:
            open_file(path)


class _Book(QWidget):
    def __init__(self, conn):
        super().__init__()
        self.conn = conn
        v = QVBoxLayout(self)
        self.acc = _acc_combo(conn)
        self.go = QPushButton("Show"); self.go.setObjectName("primary"); self.xl = QPushButton("Excel")
        bar, self.d1, self.d2 = _range_bar(self, (("Account", self.acc),))
        bar.addWidget(self.go, 0, Qt.AlignBottom); bar.addWidget(self.xl, 0, Qt.AlignBottom); bar.addStretch(1); v.addLayout(bar)
        self.sum = QLabel(""); v.addWidget(self.sum)
        self.cols = ["Date", "Ref", "Particulars", "Money in", "Money out", "Balance"]
        self.table = make_table(self.cols, [100, 140, 440, 120, 120, 130], stretch=2); v.addWidget(self.table, 1)
        self.rows = []
        self.go.clicked.connect(self.load); self.xl.clicked.connect(lambda: _save_table(self, self.cols, self.rows, "Cash and bank book"))

    def reload(self):
        cur = self.acc.currentData(); self.acc.clear()
        for t, d in [("Cash", finance.CASH), ("All banks together", "BANK")] + [(b["name"], f"BANK:{b['id']}") for b in finance.list_banks(self.conn)]:
            self.acc.addItem(t, d)
        self.acc.setCurrentIndex(max(self.acc.findData(cur), 0))

    def load(self):
        op, rows, cl = finance.cash_book(self.conn, qdate_to_iso(self.d1.date()), qdate_to_iso(self.d2.date()), self.acc.currentData())
        self.rows = rows
        fill(self.table, rows, numeric_cols=(3, 4, 5))
        self.sum.setText(f"Opening <b>₹ {money(op)}</b> &nbsp;·&nbsp; Closing <b style='color:{GREEN if cl >= 0 else RED}'>₹ {money(cl)}</b>")


class _Vouchers(QWidget):
    def __init__(self, conn, main):
        super().__init__()
        self.conn, self.main = conn, main
        v = QVBoxLayout(self)
        v.addWidget(label("Record rent, salary, freight and other expenses, other income, and money moved between cash and the bank.", "muted"))
        self.kind = QComboBox()
        for t, k in (("Expense (money paid out)", "EXP"), ("Other income (money in)", "INC"), ("Cash ⇄ bank transfer", "CONTRA")):
            self.kind.addItem(t, k)
        self.date = date_edit(); self.amount = QDoubleSpinBox(); self.amount.setRange(0, 99999999); self.amount.setDecimals(2); self.amount.setButtonSymbols(QDoubleSpinBox.NoButtons)
        self.head = QLineEdit(); self.head.setPlaceholderText("e.g. Rent, Salary, Freight, Interest")
        self.frm = _acc_combo(conn, False); self.to = _acc_combo(conn, False)
        self.note = QLineEdit(); self.note.setPlaceholderText("Note (optional)")
        self.save_btn = QPushButton("Save"); self.save_btn.setObjectName("primary")
        top = QHBoxLayout()
        self.lf, self.lt = label("Paid from", "muted"), label("To", "muted")
        for lab, w in (("Type", self.kind), ("Date", self.date), ("Amount ₹", self.amount), ("For", self.head)):
            col = QVBoxLayout(); col.setSpacing(2); col.addWidget(label(lab, "muted")); col.addWidget(w); top.addLayout(col)
        for l, w in ((self.lf, self.frm), (self.lt, self.to)):
            col = QVBoxLayout(); col.setSpacing(2); col.addWidget(l); col.addWidget(w); top.addLayout(col)
        v.addWidget(card(top))
        b = QHBoxLayout(); b.addWidget(self.note, 1); b.addWidget(self.save_btn); v.addLayout(b)
        sec = QHBoxLayout(); self.copen = QDoubleSpinBox(); self.copen.setRange(0, 99999999); self.copen.setDecimals(2); self.copen.setButtonSymbols(QDoubleSpinBox.NoButtons)
        self.copen.setValue(finance.cash_opening(conn)); sb = QPushButton("Set cash in hand at the start")
        sec.addWidget(label("Cash in hand at the start of the year ₹", "muted")); sec.addWidget(self.copen); sec.addWidget(sb); sec.addStretch(1)
        self.cancel = QPushButton("Cancel selected"); self.cancel.setObjectName("danger"); sec.addWidget(self.cancel); v.addLayout(sec)
        self.cols = ["Date", "No", "Type", "For", "From", "To", "Amount", "Status"]
        self.table = make_table(self.cols, [90, 130, 120, 220, 120, 120, 110, 90], stretch=3); v.addWidget(self.table, 1)
        self.items = []
        self.kind.currentIndexChanged.connect(self.kind_changed); self.save_btn.clicked.connect(self.save); self.cancel.clicked.connect(self.cancel_sel)
        sb.clicked.connect(lambda: guard(self, finance.set_cash_opening, self.conn, self.copen.value()) and info(self, "Saved."))
        self.kind_changed()

    def kind_changed(self):
        k = self.kind.currentData()
        self.frm.setVisible(k in ("EXP", "CONTRA")); self.lf.setVisible(k in ("EXP", "CONTRA"))
        self.to.setVisible(k in ("INC", "CONTRA")); self.lt.setVisible(k in ("INC", "CONTRA"))
        self.lf.setText("Paid from" if k == "EXP" else "From"); self.lt.setText("Received in" if k == "INC" else "To")
        self.head.setEnabled(k != "CONTRA")

    def reload(self):
        for c in (self.frm, self.to):
            cur = c.currentData(); c.clear()
            c.addItem("Cash", finance.CASH)
            for bk in finance.list_banks(self.conn):
                c.addItem(bk["name"], f"BANK:{bk['id']}")
            c.setCurrentIndex(max(c.findData(cur), 0))
        self.load()

    def load(self):
        y = QDate.currentDate().year()
        d1 = f"{y - 1 if QDate.currentDate().month() < 4 else y}-04-01"
        self.items = finance.list_vouchers(self.conn, d1, "2099-12-31")[::-1]
        kinds = {"EXP": "Expense", "INC": "Other income", "CONTRA": "Transfer"}
        fill(self.table, [[fmt_date(x["date"]), x["doc_no"], kinds[x["kind"]], x["head"], finance.acc_name(self.conn, x["from_acc"]),
                           finance.acc_name(self.conn, x["to_acc"]), x["amount"], x["status"].title()] for x in self.items], numeric_cols=(6,))

    def save(self):
        k = self.kind.currentData()
        ok, _ = guard(self, finance.add_voucher, self.conn, k, qdate_to_iso(self.date.date()), self.amount.value(), self.head.text(),
                      self.frm.currentData() if k in ("EXP", "CONTRA") else None, self.to.currentData() if k in ("INC", "CONTRA") else None, self.note.text())
        if ok:
            self.amount.setValue(0); self.head.clear(); self.note.clear(); self.load(); self.main.toast("Saved")

    def cancel_sel(self):
        r = self.table.currentRow()
        if not (0 <= r < len(self.items)):
            warn(self, "Click an entry first."); return
        x = self.items[r]
        if ask(self, f"Cancel {x['doc_no']} ({x['head']}, ₹ {money(x['amount'])})?", "Cancel entry", "Cancel it", "Keep"):
            if guard(self, finance.cancel_voucher, self.conn, x["id"])[0]:
                self.load()


class _Cheques(QWidget):
    def __init__(self, conn, main):
        super().__init__()
        self.conn, self.main = conn, main
        v = QVBoxLayout(self)
        v.addWidget(label("Select a cheque / bank receipt that bounced and press 'Cheque returned'. The customer's bills become pending again.", "muted"))
        self.go = QPushButton("Show"); self.go.setObjectName("primary"); self.ret = QPushButton("Cheque returned…"); self.ret.setObjectName("danger")
        bar, self.d1, self.d2 = _range_bar(self)
        bar.addWidget(self.go, 0, Qt.AlignBottom); bar.addStretch(1); bar.addWidget(self.ret, 0, Qt.AlignBottom); v.addLayout(bar)
        self.table = make_table(["Date", "Receipt", "Customer", "Mode", "Cheque / ref", "Bank", "Amount", "Status"], [90, 130, 260, 100, 140, 130, 110, 100], stretch=2)
        v.addWidget(self.table, 1)
        self.rows = []
        self.go.clicked.connect(self.load); self.ret.clicked.connect(self.mark)

    def reload(self):
        self.load()

    def load(self):
        self.rows = finance.bank_receipts(self.conn, qdate_to_iso(self.d1.date()), qdate_to_iso(self.d2.date()))
        banks = {b["id"]: b["name"] for b in finance.list_banks(self.conn, False)}
        fill(self.table, [[fmt_date(r["date"]), r["doc_no"], r["party"], r["mode"], r["ref"] or "", banks.get(r["bank_id"], ""), r["amount"],
                           "RETURNED" if r["status"] == "RETURNED" else "Banked"] for r in self.rows], numeric_cols=(6,),
             colors={i: QColor(RED) for i, r in enumerate(self.rows) if r["status"] == "RETURNED"})

    def mark(self):
        r = self.table.currentRow()
        if not (0 <= r < len(self.rows)):
            warn(self, "Click the receipt first."); return
        x = self.rows[r]
        if x["status"] == "RETURNED":
            info(self, "This cheque is already marked as returned."); return
        dlg = FormDialog(self, "Cheque returned", [("date", "Date the cheque came back", "text", None), ("charge", "Bank charge to recover from the customer ₹", "num", None),
                                                    ("note", "Reason (optional)", "text", None)],
                         {"date": today_iso()}, lambda d: finance.return_cheque(self.conn, x["id"], d["date"], d["charge"], d["note"]))
        if dlg.exec():
            self.main.toast("Cheque marked as returned"); self.load()


class _Slips(QWidget):
    def __init__(self, conn):
        super().__init__()
        self.conn = conn
        v = QVBoxLayout(self)
        v.addWidget(label("Print the day's cheques for the bank, or the day's supplier bank payments as an NEFT / RTGS list (add supplier account numbers in Masters).", "muted"))
        self.date = date_edit(); self.bank = _acc_combo(conn, False, False)
        self.dep = QPushButton("Deposit slip (cheques)"); self.dep.setObjectName("primary"); self.neft = QPushButton("NEFT / RTGS payment list")
        bar = QHBoxLayout()
        for t, w in (("Date", self.date), ("Bank", self.bank)):
            col = QVBoxLayout(); col.setSpacing(2); col.addWidget(label(t, "muted")); col.addWidget(w); bar.addLayout(col)
        bar.addWidget(self.dep, 0, Qt.AlignBottom); bar.addWidget(self.neft, 0, Qt.AlignBottom); bar.addStretch(1)
        v.addWidget(card(bar)); v.addStretch(1)
        self.dep.clicked.connect(lambda: self.make("dep")); self.neft.clicked.connect(lambda: self.make("neft"))

    def reload(self):
        self.bank.clear(); self.bank.addItem("Any bank", None)
        for b in finance.list_banks(self.conn):
            self.bank.addItem(b["name"], int(b["id"]))

    def make(self, kind):
        d = qdate_to_iso(self.date.date())
        p = paths.export_dir() / f"{'Deposit slip' if kind == 'dep' else 'NEFT list'} {d}.pdf"
        ok, _ = guard(self, finance.deposit_slip if kind == "dep" else finance.neft_slip, self.conn, p, d, *([self.bank.currentData()] if kind == "dep" else []))
        if ok:
            open_file(p)


class _Reports(QWidget):
    def __init__(self, conn):
        super().__init__()
        self.conn = conn
        v = QVBoxLayout(self)
        self.which = QComboBox(); self.which.addItem("Day book (every entry, day by day)", "day"); self.which.addItem("Profit & loss (estimate)", "pl")
        self.go = QPushButton("Show"); self.go.setObjectName("primary"); self.xl = QPushButton("Excel")
        bar, self.d1, self.d2 = _range_bar(self, (("Report", self.which),))
        bar.addWidget(self.go, 0, Qt.AlignBottom); bar.addWidget(self.xl, 0, Qt.AlignBottom); bar.addStretch(1); v.addLayout(bar)
        self.note = label("", "muted"); v.addWidget(self.note)
        self.table = make_table(["", "", "", "", ""], None, stretch=0); v.addWidget(self.table, 1)
        self.cols, self.rows = [], []
        self.go.clicked.connect(self.load); self.xl.clicked.connect(lambda: _save_table(self, self.cols, self.rows, "Accounts report"))

    def load(self):
        d1, d2 = qdate_to_iso(self.d1.date()), qdate_to_iso(self.d2.date())
        if self.which.currentData() == "day":
            self.cols, self.rows = finance.day_book(self.conn, d1, d2); self.note.setText("")
        else:
            self.cols, self.rows = finance.profit_and_loss(self.conn, d1, d2)
            self.note.setText("Estimate: cost of goods is taken at each batch's purchase rate. Only expenses you entered here are counted – salaries, rent and so on need to be added as expenses.")
        self.table.setColumnCount(len(self.cols)); self.table.setHorizontalHeaderLabels(self.cols)
        fill(self.table, self.rows, numeric_cols=tuple(range(1, len(self.cols))) if self.which.currentData() == "pl" else (len(self.cols) - 1,))
        self.table.horizontalHeader().setStretchLastSection(False)
        for i in range(len(self.cols)):
            self.table.setColumnWidth(i, 460 if i == 0 and self.which.currentData() == "pl" else 160 if self.which.currentData() == "pl" else [100, 140, 150, 360, 130][i])


class _Gov(QWidget):
    def __init__(self, conn):
        super().__init__()
        self.conn = conn
        v = QVBoxLayout(self)
        n = label("Files for the GST portals, built from your bills. These have <b>not</b> been tried on the live portal from here – upload one bill first; "
                  "the portal names any field it does not like. Your pincode must be inside the address in Settings, and each customer needs GSTIN and pincode.", "muted")
        n.setWordWrap(True); v.addWidget(n)
        bar, self.d1, self.d2 = _range_bar(self)
        bar.addStretch(1); v.addLayout(bar)
        row = QHBoxLayout()
        self.einv = QPushButton("e-invoice file (JSON)"); self.einv.setObjectName("primary")
        self.trans = QLineEdit(); self.trans.setPlaceholderText("Transporter GSTIN (optional)")
        self.tname = QLineEdit(); self.tname.setPlaceholderText("Transporter name")
        self.veh = QLineEdit(); self.veh.setPlaceholderText("Vehicle no (e.g. TN01AB1234)")
        self.dist = QSpinBox(); self.dist.setRange(0, 4000); self.dist.setSuffix(" km")
        self.ewb = QPushButton("e-way bill file (JSON)"); self.ewb.setObjectName("primary")
        row.addWidget(self.einv); row.addStretch(1); v.addLayout(row)
        row2 = QHBoxLayout()
        for w in (self.trans, self.tname, self.veh, self.dist, self.ewb):
            row2.addWidget(w)
        v.addLayout(row2)
        row3 = QHBoxLayout()
        self.cmp = QPushButton("Compare with GSTR-2B (portal JSON)…"); self.xl = QPushButton("Excel")
        row3.addWidget(self.cmp); row3.addWidget(self.xl); row3.addStretch(1); v.addLayout(row3)
        self.msg = QLabel(""); self.msg.setWordWrap(True); v.addWidget(self.msg)
        self.table = make_table(["Status", "Supplier", "Bill no", "Date", "Taxable", "GST", "Your books", "Note"], [120, 240, 130, 100, 100, 90, 160, 320], stretch=7); v.addWidget(self.table, 1)
        self.cols, self.rows = [], []
        self.einv.clicked.connect(self.make_einv); self.ewb.clicked.connect(self.make_ewb); self.cmp.clicked.connect(self.compare)
        self.xl.clicked.connect(lambda: _save_table(self, self.cols, self.rows, "GSTR-2B comparison"))

    def _range(self):
        return qdate_to_iso(self.d1.date()), qdate_to_iso(self.d2.date())

    def _done(self, obj, skipped, name, count):
        p = paths.export_dir() / f"{name} {today_iso()}.json"
        govjson.write_json(obj, p)
        txt = f"Saved {count} bill(s) to <b>{p}</b>."
        if skipped:
            txt += "<br><span style='color:#c0392b'>Left out:</span> " + "; ".join(f"{a} – {b}" for a, b in skipped[:12]) + (" …" if len(skipped) > 12 else "")
        self.msg.setText(txt)

    def make_einv(self):
        d1, d2 = self._range()
        ok, res = guard(self, govjson.einvoice_json, self.conn, d1, d2)
        if ok:
            self._done(res[0], res[1], "e-invoice", len(res[0]))

    def make_ewb(self):
        d1, d2 = self._range()
        ok, res = guard(self, govjson.ewaybill_json, self.conn, d1, d2, self.trans.text().strip(), self.tname.text().strip(), self.veh.text(), self.dist.value())
        if ok:
            self._done(res[0], res[1], "e-way bill", len(res[0]["billLists"]))

    def compare(self):
        path, _ = QFileDialog.getOpenFileName(self, "GSTR-2B JSON downloaded from the GST portal", "", "JSON (*.json)")
        if not path:
            return
        d1, d2 = self._range()
        ok, res = guard(self, govjson.compare_gstr2b, self.conn, path, d1, d2)
        if ok:
            self.cols, self.rows = res
            cnt = {}
            for r in self.rows:
                cnt[r[0]] = cnt.get(r[0], 0) + 1
            self.msg.setText(" &nbsp;·&nbsp; ".join(f"{k}: <b>{v}</b>" for k, v in cnt.items()) or "No invoices found.")
            col = {"Amount differs": "#b9770e", "On portal only": "#c0392b", "In books only": "#c0392b"}
            fill(self.table, self.rows, numeric_cols=(4, 5), colors={i: QColor(col[r[0]]) for i, r in enumerate(self.rows) if r[0] in col})


class AccountsPage(Page):
    def __init__(self, conn, main=None):
        super().__init__(conn, main)
        root = QVBoxLayout(self); root.setContentsMargins(32, 26, 32, 24)
        root.addLayout(self.title_bar("Accounts & banking", "Cash book, bank book, expenses, bounced cheques, bank slips, profit & loss and GST portal files."))
        self.tabs = QTabWidget(); root.addWidget(self.tabs)
        self.book = _Book(conn); self.vch = _Vouchers(conn, main); self.chq = _Cheques(conn, main); self.slips = _Slips(conn)
        self.rep = _Reports(conn); self.gov = _Gov(conn)
        for w, n in ((self.book, "Cash & bank book"), (self.vch, "Expenses & transfers"), (self.chq, "Cheque returns"), (self.slips, "Bank slips"),
                     (self.rep, "Day book & profit"), (self.gov, "GST portal files")):
            self.tabs.addTab(w, n)

    def refresh(self):
        self.book.reload(); self.vch.reload(); self.chq.reload(); self.slips.reload()
