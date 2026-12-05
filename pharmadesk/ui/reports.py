"""Reports (F7) and Dashboard."""
from PySide6.QtCore import QDate, Qt
from PySide6.QtWidgets import QFileDialog, QFrame, QGridLayout, QHBoxLayout, QLabel, QListWidget, QPushButton, QVBoxLayout, QWidget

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
    ("GST – HSN-wise sales", "hsn_s", "dates"), ("GST – HSN-wise purchase", "hsn_p", "dates"), ("GST – day-wise sales summary", "gst_day", "dates"),
    ("GST – output vs input (net payable)", "gst_net", "dates"), ("GSTR-1 data – B2B invoices", "b2b", "dates"), ("GSTR-1 data – B2C summary", "b2c", "dates"),
    ("Sales return register (credit notes)", "srr", "dates"), ("Purchase return register (debit notes)", "prr", "dates"),
    ("Customer-wise sales", "cust_sales", "dates"), ("Supplier-wise purchase", "sup_purch", "dates"), ("Area-wise sales", "area_sales", "dates"),
    ("Receipts register (collection)", "rcpt", "dates"), ("Payments register", "pay", "dates"), ("Trial balance", "tb", ""),
    ("Item ledger (stock movement)", "item_led", "dates+item"), ("Offer / scheme list", "offers", ""),
    ("List – customers", "m_cust", ""), ("List – suppliers", "m_sup", ""), ("List – medicines", "m_items", ""),
]


class ReportsPage(Page):
    def __init__(self, conn, main=None):
        super().__init__(conn, main)
        self.cols, self.rows = [], []
        root = QHBoxLayout(self); root.setContentsMargins(32, 26, 32, 24); root.setSpacing(20)
        left = QVBoxLayout(); left.setSpacing(12); left.addLayout(self.title_bar("Reports", "Pick a report on the left"))
        self.list = QListWidget(); self.list.setObjectName("reportlist"); self.list.setFixedWidth(280)
        for t, k, _ in REPORTS:
            self.list.addItem(t)
        left.addWidget(self.list); root.addLayout(left)
        right = QVBoxLayout()
        bar = QHBoxLayout()
        self.d1 = date_edit(); self.d2 = date_edit()
        fy = QDate.currentDate(); self.d1.setDate(QDate(fy.year(), fy.month(), 1))
        self.cust = PartyCombo(conn, "C"); self.sup = PartyCombo(conn, "S")
        self.go = QPushButton("Show"); self.go.setObjectName("primary")
        self.boxes = {}
        from .common import ItemSearch
        self.item_id = None
        self.item = ItemSearch(conn, lambda: today_iso()); self.item.setMinimumWidth(260)
        self.item.picked.connect(lambda x: (setattr(self, "item_id", x["id"]), self.item.setText(x["name"]), self.run()))
        for t, w in (("From", self.d1), ("To", self.d2), ("Customer", self.cust), ("Supplier", self.sup), ("Medicine", self.item)):
            holder = QWidget(); col = QVBoxLayout(holder); col.setContentsMargins(0, 0, 0, 0); col.setSpacing(2)
            col.addWidget(label(t, "muted")); col.addWidget(w); bar.addWidget(holder); self.boxes[w] = holder
        bar.addWidget(self.go); bar.addStretch(1)
        self.b_xlsx = QPushButton("Excel"); self.b_pdf = QPushButton("PDF"); bar.addWidget(self.b_xlsx); bar.addWidget(self.b_pdf)
        right.addLayout(bar)
        self.note = QLabel(""); right.addWidget(self.note)
        self.table = make_table([""], stretch=0); right.addWidget(self.table, 1)
        root.addLayout(right, 1)
        self.list.currentRowChanged.connect(self.pick); self.go.clicked.connect(self.run)
        self.b_xlsx.clicked.connect(lambda: self.export("xlsx")); self.b_pdf.clicked.connect(lambda: self.export("pdf"))
        self.table.cellDoubleClicked.connect(self.open_row)
        self.list.setCurrentRow(0)

    def open_row(self, r, _c=0):
        """Double-click a line (invoice, purchase, ledger entry…) to see the whole bill."""
        from .bills import find_doc_by_no, show_document
        for c in range(self.table.columnCount()):
            it = self.table.item(r, c)
            hit = find_doc_by_no(self.conn, it.text()) if it and it.text() else None
            if hit:
                if show_document(self, self.conn, hit[0], hit[1], self.main):
                    self.run()
                return
        self.note.setText("This line is not a bill, so there is nothing more to open.")

    def refresh(self):
        self.cust.reload(); self.sup.reload()
        if self.main:
            a, b = self.main.fy_dates()
            self.d1.setDate(QDate.fromString(a, "yyyy-MM-dd")); self.d2.setDate(QDate.fromString(min(b, today_iso()), "yyyy-MM-dd"))
        else:
            self.d2.setDate(QDate.currentDate())
        self.run()

    def pick(self, row):
        need = REPORTS[row][2] if row >= 0 else ""
        self.d1.parentWidget()
        for w, show in ((self.d1, "dates" in need), (self.d2, "dates" in need), (self.cust, "customer" in need), (self.sup, "supplier" in need), (self.item, "item" in need)):
            self.boxes[w].setVisible(show)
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
            elif k == "hsn_s": res = reports.hsn_sales(c, d1, d2)
            elif k == "hsn_p": res = reports.hsn_purchase(c, d1, d2)
            elif k == "gst_day": res = reports.gst_daywise(c, d1, d2)
            elif k == "gst_net": res = reports.gst_net_payable(c, d1, d2)
            elif k == "b2b": res = reports.gstr1_b2b(c, d1, d2)
            elif k == "b2c": res = reports.gstr1_b2c(c, d1, d2)
            elif k == "srr": res = reports.sales_return_register(c, d1, d2)
            elif k == "prr": res = reports.purchase_return_register(c, d1, d2)
            elif k == "cust_sales": res = reports.customerwise_sales(c, d1, d2)
            elif k == "sup_purch": res = reports.supplierwise_purchase(c, d1, d2)
            elif k == "area_sales": res = reports.areawise_sales(c, d1, d2)
            elif k == "rcpt": res = reports.collection_register(c, d1, d2, "RC")
            elif k == "pay": res = reports.collection_register(c, d1, d2, "PY")
            elif k == "tb": res = reports.trial_balance(c, d2)
            elif k == "item_led":
                if not self.item_id: self.note.setText("Type a medicine name above and pick it."); fill(self.table, []); return
                res = reports.item_ledger(c, self.item_id, d1, d2)
            elif k == "offers": res = reports.offer_list(c)
            elif k == "m_cust": res = reports.masters_listing(c, "customers")
            elif k == "m_sup": res = reports.masters_listing(c, "suppliers")
            elif k == "m_items": res = reports.masters_listing(c, "items")
            else: res = reports.scheduled_register(c, d1, d2)
        except Exception as e:  # report problems must never crash the app
            self.note.setText(f"Could not build this report: {e}"); return
        self.cols, self.rows = res
        self.table.setColumnCount(len(self.cols)); self.table.setHorizontalHeaderLabels(self.cols)
        from PySide6.QtWidgets import QHeaderView
        hh = self.table.horizontalHeader()
        for i in range(len(self.cols)):
            hh.setSectionResizeMode(i, QHeaderView.ResizeToContents)
        hh.setStretchLastSection(True)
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


class BarChart(QWidget):
    """Seven simple bars; the latest day is highlighted."""

    def __init__(self):
        super().__init__()
        self.data = []
        self.setMinimumHeight(200)

    def set_data(self, data):
        self.data = data; self.update()

    def paintEvent(self, e):
        from PySide6.QtCore import QRectF
        from PySide6.QtGui import QColor, QFont, QPainter
        p = QPainter(self); p.setRenderHint(QPainter.Antialiasing)
        if not self.data:
            return
        w, h = self.width(), self.height()
        top, bottom = 24, 30
        mx = max(v for _, v in self.data) or 1
        n = len(self.data); gap = 18; bw = max(20, (w - gap * (n + 1)) / n)
        f = QFont(self.font()); f.setPixelSize(12); p.setFont(f)
        for i, (d, v) in enumerate(self.data):
            x = gap + i * (bw + gap)
            bh = max(3, (h - top - bottom) * v / mx) if v else 3
            last = i == n - 1
            p.setPen(Qt.NoPen); p.setBrush(QColor("#1f6f5c" if last else "#a9d3c6"))
            p.drawRoundedRect(QRectF(x, h - bottom - bh, bw, bh), 6, 6)
            p.setPen(QColor("#6a7a75"))
            p.drawText(QRectF(x - 10, h - bottom + 6, bw + 20, 20), Qt.AlignCenter, f"{d[8:10]}/{d[5:7]}")
            if v:
                p.setPen(QColor("#1b2b27"))
                p.drawText(QRectF(x - 14, h - bottom - bh - 20, bw + 28, 18), Qt.AlignCenter, f"{v / 1000:.1f}k" if v >= 1000 else f"{v:.0f}")


class DashboardPage(Page):
    def __init__(self, conn, main=None):
        super().__init__(conn, main)
        root = QVBoxLayout(self); root.setContentsMargins(32, 26, 32, 24); root.setSpacing(18)
        head = QHBoxLayout()
        hv = QVBoxLayout(); hv.setSpacing(2)
        self.head = label("", "h1"); self.sub = label("", "muted"); hv.addWidget(self.head); hv.addWidget(self.sub)
        head.addLayout(hv); head.addStretch(1)
        for t, idx, prim in (("New sales bill · F2", 1, True), ("New purchase · F3", 2, False), ("Receive payment · F4", 6, False)):
            b = QPushButton(t); b.setObjectName("primary" if prim else ""); b.clicked.connect(lambda _=False, i=idx: self.main.go(i)); head.addWidget(b)
        root.addLayout(head)

        kp = QHBoxLayout(); kp.setSpacing(16); self.k = {}
        for key, t in (("today", "Today's sales"), ("month", "This month"), ("collect", "To collect"), ("pay", "To pay"), ("stock", "Stock value")):
            f = QFrame(); f.setObjectName("card"); v = QVBoxLayout(f); v.setContentsMargins(20, 16, 20, 16); v.setSpacing(4)
            a, b, c = label(t, "muted"), label("", "big"), label("", "muted"); v.addWidget(a); v.addWidget(b); v.addWidget(c)
            kp.addWidget(f, 1); self.k[key] = (b, c)
        root.addLayout(kp)

        mid = QHBoxLayout(); mid.setSpacing(16)
        cf = QFrame(); cf.setObjectName("card"); cv = QVBoxLayout(cf); cv.setContentsMargins(22, 18, 22, 14)
        ch = QHBoxLayout(); ch.addWidget(label("Sales, last 7 days", "h2")); ch.addStretch(1); self.week_total = label("", "muted"); ch.addWidget(self.week_total)
        cv.addLayout(ch); self.chart = BarChart(); cv.addWidget(self.chart, 1)
        mid.addWidget(cf, 3)
        af = QFrame(); af.setObjectName("card"); av = QVBoxLayout(af); av.setContentsMargins(22, 18, 22, 18); av.setSpacing(10)
        av.addWidget(label("Needs attention", "h2")); self.attn = QVBoxLayout(); self.attn.setSpacing(10); av.addLayout(self.attn); av.addStretch(1)
        mid.addWidget(af, 2)
        root.addLayout(mid, 3)

        bot = QHBoxLayout(); bot.setSpacing(16)
        ef = QFrame(); ef.setObjectName("card"); ev = QVBoxLayout(ef); ev.setContentsMargins(22, 18, 22, 18)
        ev.addWidget(label("Expiring within 90 days", "h2"))
        self.exp = make_table(["Item", "Batch", "Expiry", "Qty", "Value"], [220, 90, 70, 60, 90], stretch=0)
        self.exp.setFrameShape(QFrame.NoFrame); ev.addWidget(self.exp, 1); bot.addWidget(ef, 1)
        ff = QFrame(); ff.setObjectName("card"); fv = QVBoxLayout(ff); fv.setContentsMargins(22, 18, 22, 18)
        fv.addWidget(label("Customers to follow up", "h2"))
        self.fol = make_table(["Customer", "Overdue", "Days", "Salesman"], [220, 100, 60, 100], stretch=0)
        self.fol.setFrameShape(QFrame.NoFrame); fv.addWidget(self.fol, 1); bot.addWidget(ff, 1)
        root.addLayout(bot, 3)

    def _attn_row(self, n, title, sub, color, bg, go):
        r = QFrame(); r.setObjectName("row"); h = QHBoxLayout(r); h.setContentsMargins(12, 10, 12, 10); h.setSpacing(12)
        b = QLabel(str(n)); b.setObjectName("badge"); b.setAlignment(Qt.AlignCenter); b.setMinimumWidth(26)
        b.setStyleSheet(f"background:{bg};color:{color};")
        v = QVBoxLayout(); v.setSpacing(0); v.addWidget(label(title, bold=True)); v.addWidget(label(sub, "muted"))
        h.addWidget(b); h.addLayout(v, 1)
        btn = QPushButton("View"); btn.setObjectName("link"); btn.clicked.connect(lambda: self.main.go(go)); h.addWidget(btn)
        return r

    def refresh(self):
        from ..core import fmt_date
        d = reports.dashboard(self.conn)
        co = masters.get_company(self.conn)["name"]
        from datetime import datetime
        hr = datetime.now().hour
        self.head.setText(f"Good {'morning' if hr < 12 else 'afternoon' if hr < 17 else 'evening'}, {co}")
        self.sub.setText(datetime.now().strftime("%A, %d %B %Y"))
        self.k["today"][0].setText("₹ " + money(d["today_sales"])); self.k["today"][1].setText(f"{d['today_bills']} bills")
        self.k["month"][0].setText("₹ " + money(d["month_sales"])); self.k["month"][1].setText(f"{d['month_bills']} bills")
        self.k["collect"][0].setText("₹ " + money(d["receivable"])); self.k["collect"][1].setText(f"{d['receivable_parties']} customers")
        self.k["pay"][0].setText("₹ " + money(d["payable"])); self.k["pay"][1].setText(f"{d['payable_parties']} suppliers")
        self.k["stock"][0].setText("₹ " + money(d["stock_value"])); self.k["stock"][1].setText("at purchase rate")
        wk = reports.sales_last_days(self.conn); self.chart.set_data(wk); self.week_total.setText("Total ₹ " + money(sum(v for _, v in wk)))
        while self.attn.count():
            w = self.attn.takeAt(0).widget()
            if w:
                w.deleteLater()
        rows = [(d["expired_count"], "Expired batches", f"₹ {money(d['expired_value'])} to return or write off", RED, "#fbe3df", 7),
                (d["expiring_3m"], "Expiring in 90 days", f"₹ {money(d['expiring_value'])} at risk", AMBER, "#fbefd5", 7),
                (d["low_stock"], "Below reorder level", "Make a purchase list", AMBER, "#fbefd5", 7),
                (d["overdue60_count"], "Overdue over 60 days", f"₹ {money(d['overdue60_amount'])} outstanding", RED, "#fbe3df", 8)]
        for r in rows:
            self.attn.addWidget(self._attn_row(*r))
        c, r = reports.expiry_report(self.conn, 3)
        fill(self.exp, [[x[0], x[1], x[2], x[3], x[4]] for x in r[:12]], numeric_cols=(3, 4))
        fl = reports.follow_up(self.conn)
        fill(self.fol, [[x["name"], x["overdue"], x["days"], x["salesman"]] for x in fl], numeric_cols=(1, 2))
