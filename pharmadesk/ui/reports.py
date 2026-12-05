"""Reports (F7) and Dashboard."""
from PySide6.QtCore import QDate, Qt
from PySide6.QtWidgets import QFileDialog, QGridLayout, QHBoxLayout, QLabel, QListWidget, QPushButton, QVBoxLayout

from .. import exporter, invoice_pdf, masters, paths, reports
from ..core import fmt_date, today_iso
from .common import (
    AMBER, GREEN, RED, Page, PartyCombo, card, date_edit, fill, guard, info, label, make_table, money, open_file, qdate_to_iso,
)

REPORTS = [
    ("Sales register", "sales", "dates+customer"), ("Purchase register", "purchase", "dates+supplier"),
    ("GST summary (rate-wise)", "gst", "dates"), ("Customer outstanding & ageing", "out_c", ""), ("Supplier outstanding", "out_s", ""),
    ("Stock (batch-wise)", "stock", ""), ("Expiry – expired & next 3 months", "expiry", ""), ("Expiry – next 6 months", "expiry6", ""),
    ("Low stock", "low", ""), ("Customer ledger", "ledger_c", "dates+customer"), ("Supplier ledger", "ledger_s", "dates+supplier"),
    ("Salesman-wise sales", "salesman", "dates"), ("Top selling medicines", "top", "dates"),
    ("Schedule H / H1 / X register", "sched", "dates"),
]


class ReportsPage(Page):
    def __init__(self, conn, main=None):
        super().__init__(conn, main)
        self.cols, self.rows = [], []
        root = QHBoxLayout(self); root.setContentsMargins(20, 14, 20, 14); root.setSpacing(14)
        left = QVBoxLayout(); left.addLayout(self.title_bar("Reports"))
        self.list = QListWidget(); self.list.setFixedWidth(260)
        for t, k, _ in REPORTS:
            self.list.addItem(t)
        left.addWidget(self.list); root.addLayout(left)
        right = QVBoxLayout()
        bar = QHBoxLayout()
        self.d1 = date_edit(); self.d2 = date_edit()
        fy = QDate.currentDate(); self.d1.setDate(QDate(fy.year(), fy.month(), 1))
        self.cust = PartyCombo(conn, "C"); self.sup = PartyCombo(conn, "S")
        self.go = QPushButton("Show"); self.go.setObjectName("primary")
        for t, w in (("From", self.d1), ("To", self.d2), ("Customer", self.cust), ("Supplier", self.sup)):
            col = QVBoxLayout(); col.setSpacing(2); col.addWidget(label(t, "muted")); col.addWidget(w); bar.addLayout(col)
        bar.addWidget(self.go); bar.addStretch(1)
        self.b_xlsx = QPushButton("Excel"); self.b_pdf = QPushButton("PDF"); bar.addWidget(self.b_xlsx); bar.addWidget(self.b_pdf)
        right.addLayout(bar)
        self.note = QLabel(""); right.addWidget(self.note)
        self.table = make_table([""], stretch=0); right.addWidget(self.table, 1)
        root.addLayout(right, 1)
        self.list.currentRowChanged.connect(self.pick); self.go.clicked.connect(self.run)
        self.b_xlsx.clicked.connect(lambda: self.export("xlsx")); self.b_pdf.clicked.connect(lambda: self.export("pdf"))
        self.list.setCurrentRow(0)

    def refresh(self):
        self.cust.reload(); self.sup.reload(); self.d2.setDate(QDate.currentDate()); self.run()

    def pick(self, row):
        need = REPORTS[row][2] if row >= 0 else ""
        self.d1.parentWidget()
        for w, show in ((self.d1, "dates" in need), (self.d2, "dates" in need), (self.cust, "customer" in need), (self.sup, "supplier" in need)):
            w.setVisible(show)
        self.run()

    def run(self):
        row = self.list.currentRow()
        if row < 0:
            return
        k = REPORTS[row][1]
        d1, d2 = qdate_to_iso(self.d1.date()), qdate_to_iso(self.d2.date())
        c = self.conn
        try:
            if k == "sales": res = reports.sales_register(c, d1, d2, self.cust.party_id())
            elif k == "purchase": res = reports.purchase_register(c, d1, d2, self.sup.party_id())
            elif k == "gst": res = reports.gst_summary(c, d1, d2)
            elif k == "out_c": res = reports.outstanding(c, "C")
            elif k == "out_s": res = reports.outstanding(c, "S")
            elif k == "stock": res = reports.stock_report(c)
            elif k == "expiry": res = reports.expiry_report(c, 3)
            elif k == "expiry6": res = reports.expiry_report(c, 6)
            elif k == "low": res = reports.low_stock(c)
            elif k == "ledger_c":
                if not self.cust.party_id(): self.note.setText("Choose a customer above."); fill(self.table, []); return
                res = reports.party_ledger(c, self.cust.party_id(), d1, d2)
            elif k == "ledger_s":
                if not self.sup.party_id(): self.note.setText("Choose a supplier above."); fill(self.table, []); return
                res = reports.party_ledger(c, self.sup.party_id(), d1, d2)
            elif k == "salesman": res = reports.salesman_sales(c, d1, d2)
            elif k == "top": res = reports.top_items(c, d1, d2)
            else: res = reports.scheduled_register(c, d1, d2)
        except Exception as e:  # report problems must never crash the app
            self.note.setText(f"Could not build this report: {e}"); return
        self.cols, self.rows = res
        self.table.setColumnCount(len(self.cols)); self.table.setHorizontalHeaderLabels(self.cols)
        for i in range(len(self.cols)):
            self.table.setColumnWidth(i, 120 if i else 260)
        fill(self.table, self.rows)
        self.note.setText(f"{len(self.rows)} rows")

    def export(self, kind):
        if not self.rows:
            info(self, "Nothing to export – show a report first."); return
        title = REPORTS[self.list.currentRow()][0]
        safe = "".join(ch for ch in title if ch.isalnum() or ch in " -_")[:40].strip()
        path, _ = QFileDialog.getSaveFileName(self, "Save", str(paths.export_dir() / f"{safe} {today_iso()}.{kind}"), f"*.{kind}")
        if not path:
            return
        if kind == "pdf":
            ok, _ = guard(self, invoice_pdf.table_pdf, title, self.cols, self.rows, path, f"{fmt_date(qdate_to_iso(self.d1.date()))} to {fmt_date(qdate_to_iso(self.d2.date()))}")
        else:
            ok, _ = guard(self, exporter.write_table, path, self.cols, self.rows, title)
        if ok:
            open_file(path)


class DashboardPage(Page):
    def __init__(self, conn, main=None):
        super().__init__(conn, main)
        root = QVBoxLayout(self); root.setContentsMargins(24, 16, 24, 16); root.setSpacing(12)
        self.head = label("", "h1"); root.addWidget(self.head)
        self.grid = QGridLayout(); self.grid.setSpacing(12); root.addLayout(self.grid)
        self.cards = {}
        for i, (k, t) in enumerate([("today_sales", "Today's sales"), ("month_sales", "This month"), ("receivable", "To collect from customers"),
                                    ("payable", "To pay suppliers"), ("stock_value", "Stock value (cost)"), ("expired_value", "Expired stock (cost)")]):
            f = card(QVBoxLayout()); l1 = label(t, "muted"); l2 = label("", "big"); f.layout().addWidget(l1); f.layout().addWidget(l2)
            self.grid.addWidget(f, i // 3, i % 3); self.cards[k] = l2
        row = QHBoxLayout(); root.addLayout(row, 1)
        a = QVBoxLayout(); a.addWidget(label("Expiring soon / expired", "h1")); self.exp = make_table(["Medicine", "Batch", "Expiry", "Qty", "Value", "Status"], [260, 90, 70, 60, 90, 80], stretch=0)
        a.addWidget(self.exp); row.addLayout(a, 3)
        b = QVBoxLayout(); b.addWidget(label("Low stock", "h1")); self.low = make_table(["Medicine", "Min", "In stock"], [240, 60, 70], stretch=0)
        b.addWidget(self.low); row.addLayout(b, 2)
        q = QHBoxLayout()
        for t, idx in (("New sale  (F2)", 1), ("Purchase entry  (F3)", 2), ("Receipt  (F4)", 4)):
            btn = QPushButton(t); btn.setObjectName("primary" if idx == 1 else ""); btn.clicked.connect(lambda _=False, i=idx: self.main.go(i)); q.addWidget(btn)
        q.addStretch(1); root.addLayout(q)

    def refresh(self):
        d = reports.dashboard(self.conn)
        self.head.setText("Dashboard  ·  " + fmt_date(today_iso()))
        for k, l in self.cards.items():
            l.setText("₹ " + money(d[k]))
        self.cards["today_sales"].setText(f"₹ {money(d['today_sales'])}  ({d['today_bills']} bills)")
        self.cards["expired_value"].setStyleSheet(f"color:{RED if d['expired_value'] else GREEN}")
        c, r = reports.expiry_report(self.conn, 3)
        fill(self.exp, r[:60], numeric_cols=(3, 4))
        c, r = reports.low_stock(self.conn)
        fill(self.low, r[:60], numeric_cols=(1, 2))
