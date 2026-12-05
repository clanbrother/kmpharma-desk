"""Stock & expiry screen (F6)."""
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QComboBox, QDialog, QHBoxLayout, QLabel, QLineEdit, QPushButton, QVBoxLayout

from .. import masters, trading
from ..core import fmt_expiry, month_end_iso, today_iso
from .common import AMBER, GREEN, MUTED, RED, ItemSearch, Page, card, fill, guard, info, label, make_table, money, warn
from .forms import FormDialog


class StockPage(Page):
    def __init__(self, conn, main=None):
        super().__init__(conn, main)
        self.ids = []
        root = QVBoxLayout(self); root.setContentsMargins(32, 26, 32, 24); root.setSpacing(14)
        root.addLayout(self.title_bar("Stock & expiry", "Every batch in your godown. Red = expired, amber = expires within 3 months."))
        top = QHBoxLayout()
        self.search = QLineEdit(); self.search.setPlaceholderText("Search medicine…"); self.search.setMinimumWidth(280)
        self.filter = QComboBox()
        for l, v in (("In stock", "stock"), ("Expiring in 3 months", "exp3"), ("Expired", "expired"), ("Low stock", "low"), ("Out of stock batches", "zero")):
            self.filter.addItem(l, v)
        self.adj = QPushButton("Adjust stock…"); self.opening = QPushButton("Add opening stock…")
        self.imp = QPushButton("Import stock from Excel / CSV…"); self.imp.setObjectName("primary")
        top.addWidget(self.search); top.addWidget(self.filter); top.addStretch(1); top.addWidget(self.adj); top.addWidget(self.opening); top.addWidget(self.imp)
        root.addLayout(top)
        self.summary = QLabel(""); root.addWidget(self.summary)
        self.table = make_table(["Medicine", "Company", "Batch", "Expiry", "Qty", "MRP", "PTR", "Cost", "Value at cost", "Rack"],
                                [340, 180, 110, 80, 80, 90, 90, 90, 130, 80], stretch=0)
        root.addWidget(self.table, 1)
        self.search.textChanged.connect(self.refresh); self.filter.currentIndexChanged.connect(self.refresh)
        self.adj.clicked.connect(self.adjust); self.opening.clicked.connect(self.add_opening)
        self.imp.clicked.connect(self.import_stock)

    def import_stock(self):
        from .settings import ImportTab
        dlg = QDialog(self); dlg.setWindowTitle("Import stock from Excel / CSV"); dlg.resize(1000, 640)
        v = QVBoxLayout(dlg)
        tab = ImportTab(self.conn, self.main, only=("stock", "items"), on_done=lambda: (dlg.accept(), self.refresh()))
        v.addWidget(tab)
        dlg.exec(); self.refresh()

    def refresh(self, *_):
        today = today_iso()
        y, m = int(today[:4]), int(today[5:7]); m += 3; y += (m - 1) // 12; m = (m - 1) % 12 + 1
        lim = month_end_iso(y, m)
        f = self.filter.currentData()
        q = ("SELECT b.id, i.name, COALESCE(mf.name,'') mfr, b.batch_no, b.expiry, b.qty, b.mrp, b.sale_rate, b.pur_rate, COALESCE(i.rack,'') rack, i.min_stock, i.id item_id "
             "FROM batches b JOIN items i ON i.id=b.item_id LEFT JOIN manufacturers mf ON mf.id=i.mfr_id WHERE i.name LIKE ?")
        a = [f"%{self.search.text().strip()}%"]
        if f == "stock":
            q += " AND b.qty>0"
        elif f == "exp3":
            q += " AND b.qty>0 AND b.expiry>=? AND b.expiry<=?"; a += [today, lim]
        elif f == "expired":
            q += " AND b.qty>0 AND b.expiry<?"; a += [today]
        elif f == "zero":
            q += " AND b.qty=0"
        elif f == "low":
            q += " AND b.qty>0 AND (SELECT SUM(qty) FROM batches x WHERE x.item_id=i.id AND x.expiry>=?)<i.min_stock"; a += [today]
        rows = self.conn.execute(q + " ORDER BY i.name, b.expiry LIMIT 3000", a).fetchall()
        self.ids = [r["id"] for r in rows]
        colors, out, tv = {}, [], 0.0
        for n, r in enumerate(rows):
            v = r["qty"] * r["pur_rate"]; tv += v
            out.append([r["name"], r["mfr"], r["batch_no"], fmt_expiry(r["expiry"]), r["qty"], r["mrp"], r["sale_rate"], r["pur_rate"], v, r["rack"]])
            if r["expiry"] < today:
                colors[n] = QColor(RED)
            elif r["expiry"] <= lim:
                colors[n] = QColor(AMBER)
        fill(self.table, out, numeric_cols=(4, 5, 6, 7, 8), colors=colors)
        self.summary.setText(f"{len(rows)} batches  ·  stock value at cost <b>₹ {money(tv)}</b>")

    def adjust(self):
        r = self.table.currentRow()
        if not (0 <= r < len(self.ids)):
            warn(self, "Click a batch in the list first."); return
        name = self.table.item(r, 0).text(); batch = self.table.item(r, 2).text()
        d = FormDialog(self, f"Adjust stock – {name} / {batch}",
                       [("delta", "Add (+) or remove (−) quantity", "text", None), ("reason", "Reason", "combo",
                        [("Damaged / broken", "Damaged"), ("Expired – written off", "Expired write-off"), ("Counting correction", "Counting correction"),
                         ("Found extra", "Found extra"), ("Sample / own use", "Sample")])],
                       {"delta": "-1"}, save=lambda v: trading.adjust_stock(self.conn, self.ids[r], int(float(v["delta"] or 0)), v["reason"]))
        if d.exec():
            self.refresh()

    def add_opening(self):
        items = [(i["name"], i["id"]) for i in masters.list_items(self.conn)]
        if not items:
            warn(self, "Add medicines in Masters first (or import them from Settings)."); return
        d = FormDialog(self, "Add opening stock", [
            ("item_id", "Medicine", "combo", items), ("batch_no", "Batch no", "text", None), ("expiry", "Expiry (MM/YY)", "text", None),
            ("qty", "Quantity", "int", None), ("mrp", "MRP", "num", None), ("sale_rate", "Sale rate (PTR)", "num", None), ("pur_rate", "Purchase rate", "num", None)],
            save=lambda v: trading.add_opening_stock(self.conn, v["item_id"], v["batch_no"], v["expiry"], v["qty"], v["mrp"], v["sale_rate"], v["pur_rate"], today_iso()))
        if d.exec():
            self.refresh()
