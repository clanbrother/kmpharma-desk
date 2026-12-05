"""Import a supplier's bill (Excel / CSV) into the purchase entry screen."""
from pathlib import Path

from PySide6.QtCore import QDate, Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QDoubleSpinBox, QFileDialog, QGridLayout, QHBoxLayout, QLabel, QLineEdit, QPushButton, QVBoxLayout,
)

from .. import importer
from ..core import fmt_expiry
from .common import AMBER, GREEN, RED, PartyCombo, card, date_edit, fill, guard, info, label, make_table, qdate_to_iso, warn


class PurchaseImportDialog(QDialog):
    """Choose supplier + bill no + file, check the column matching, and the bill's lines are loaded into the purchase screen."""

    def __init__(self, parent, conn, supplier_id=None, bill_no="", date_iso=None):
        super().__init__(parent)
        self.conn = conn
        self.setWindowTitle("Import purchase bill from Excel / CSV"); self.resize(1080, 720)
        self.headers, self.rows, self.combos, self.prepared = [], [], {}, []
        self.result_lines = None
        v = QVBoxLayout(self); v.setContentsMargins(20, 16, 20, 16); v.setSpacing(8)
        v.addWidget(label("Import a supplier's bill", "h1"))
        v.addWidget(label("1  Choose the supplier and bill no.   2  Choose the file.   3  Check the matching and the preview.   4  Import – the lines appear on the purchase screen for you to review and save.", "muted"))
        top = QHBoxLayout()
        self.supplier = PartyCombo(conn, "S"); self.supplier.setMinimumWidth(320)
        if supplier_id:
            self.supplier.set_party(supplier_id)
        self.bill_no = QLineEdit(bill_no); self.bill_no.setPlaceholderText("Supplier bill no")
        self.date = date_edit(date_iso)
        for t, w in (("Supplier", self.supplier), ("Supplier bill no", self.bill_no), ("Bill date", self.date)):
            col = QVBoxLayout(); col.setSpacing(2); col.addWidget(label(t + " *", "muted")); col.addWidget(w); top.addLayout(col, 3 if t == "Supplier" else 1)
        v.addWidget(card(top))
        fr = QHBoxLayout()
        self.file = QLineEdit(); self.file.setReadOnly(True); self.file.setPlaceholderText("Choose Excel / CSV file of the bill…")
        self.browse = QPushButton("Choose file…"); self.browse.setObjectName("primary"); self.tpl = QPushButton("Blank sheet")
        fr.addWidget(self.file, 1); fr.addWidget(self.browse); fr.addWidget(self.tpl); v.addLayout(fr)
        self.map_box = QGridLayout(); v.addWidget(card(self.map_box))
        self.table = make_table(["Row", "Medicine", "Batch", "Expiry", "Qty", "Free", "Rate", "MRP", "PTR", "Disc %", "GST %", "Check"],
                                [50, 300, 100, 70, 60, 50, 80, 80, 80, 60, 60, 260], stretch=1)
        v.addWidget(self.table, 1)
        self.summary = QLabel(""); self.summary.setTextFormat(Qt.RichText); v.addWidget(self.summary)
        b = QHBoxLayout()
        self.create = QCheckBox("Add medicines that are not in my list yet"); self.create.setChecked(True)
        self.go = QPushButton("Import into purchase bill"); self.go.setObjectName("primary"); self.go.setEnabled(False)
        cancel = QPushButton("Cancel")
        b.addWidget(self.create); b.addStretch(1); b.addWidget(cancel); b.addWidget(self.go); v.addLayout(b)
        self.browse.clicked.connect(self.choose); self.tpl.clicked.connect(self.template); self.go.clicked.connect(self.do_import); cancel.clicked.connect(self.reject)
        self.create.toggled.connect(self.check)

    def template(self):
        p, _ = QFileDialog.getSaveFileName(self, "Save blank sheet", str(Path.home() / "purchase_bill.xlsx"), "Excel (*.xlsx)")
        if not p:
            return
        import openpyxl
        wb = openpyxl.Workbook(); ws = wb.active; ws.title = "Purchase bill"
        ws.append([lab for _k, lab, _r in importer.FIELDS["purchase"]])
        ws.append(["DOLO 650 TAB", "A1234", "03/28", 100, 18.5, 10, 32.0, 24.0, 0, 12, "3004", "15 TAB"])
        wb.save(p); info(self, "Saved. Replace the sample row with the bill's lines.")

    def choose(self):
        p, _ = QFileDialog.getOpenFileName(self, "Open supplier bill file", str(Path.home()), "Data files (*.xlsx *.xls *.csv *.txt);;All files (*)")
        if not p:
            return
        ok, res = guard(self, importer.read_table, p)
        if not ok:
            return
        self.file.setText(p); self.headers, self.rows = res
        self.rebuild_map(); self.check()

    def rebuild_map(self):
        while self.map_box.count():
            w = self.map_box.takeAt(0).widget()
            if w:
                w.deleteLater()
        self.combos = {}
        auto = importer.auto_map(self.headers, "purchase")
        for n, (key, lab, req) in enumerate(importer.fields_for("purchase")):
            r, c = divmod(n, 4)
            self.map_box.addWidget(QLabel(lab + (" *" if req else "")), r, c * 2)
            cb = QComboBox(); cb.addItem("— not in file —", None)
            for i, h in enumerate(self.headers):
                cb.addItem(h or f"(column {i + 1})", i)
            if key in auto:
                cb.setCurrentIndex(auto[key] + 1)
            cb.currentIndexChanged.connect(self.check)
            self.map_box.addWidget(cb, r, c * 2 + 1); self.combos[key] = cb

    def mapping(self):
        return {k: cb.currentData() for k, cb in self.combos.items() if cb.currentData() is not None}

    def check(self, *_):
        if not self.rows:
            return
        m = self.mapping()
        missing = [lab for k, lab, req in importer.fields_for("purchase") if req and k not in m]
        if missing:
            self.prepared = []; fill(self.table, [])
            self.summary.setText(f"<span style='color:{RED}'>Match these columns first: {', '.join(missing)}</span>"); self.go.setEnabled(False); return
        self.prepared = importer.prepare_purchase(self.conn, self.rows, m)
        out, colors = [], {}
        for n, (st, msg, rec) in enumerate(self.prepared):
            if st == "skip":
                continue
            if rec:
                row = [n + 2, rec["name"], rec["batch_no"], fmt_expiry(rec["expiry"]), rec["qty"], rec["free_qty"] or "", f"{rec['rate']:.2f}", f"{rec['mrp']:.2f}",
                       f"{rec['sale_rate']:.2f}", f"{rec['disc_pct']:g}" if rec["disc_pct"] else "", f"{rec['gst_rate']:g}", msg]
            else:
                row = [n + 2, "", "", "", "", "", "", "", "", "", "", msg]
            colors[len(out)] = QColor(RED if st == "error" else AMBER if st == "new" else GREEN)
            out.append(row)
        fill(self.table, out, numeric_cols=(0, 4, 5, 6, 7, 8, 9, 10), colors=colors)
        ok = sum(1 for s, *_ in self.prepared if s == "ok"); new = sum(1 for s, *_ in self.prepared if s == "new"); bad = sum(1 for s, *_ in self.prepared if s == "error")
        usable = ok + (new if self.create.isChecked() else 0)
        self.summary.setText(f"<b>{ok}</b> lines ready &nbsp;·&nbsp; <span style='color:{AMBER}'><b>{new}</b> new medicines</span> &nbsp;·&nbsp; "
                             f"<span style='color:{RED}'><b>{bad}</b> with problems (skipped)</span>")
        self.go.setEnabled(usable > 0)

    def do_import(self):
        pid = self.supplier.party_id()
        if not pid:
            warn(self, "Choose the supplier first."); return
        if not self.bill_no.text().strip():
            warn(self, "Enter the supplier's bill no."); self.bill_no.setFocus(); return
        bad = sum(1 for s, *_ in self.prepared if s == "error")
        if bad:
            from .common import ask
            if not ask(self, f"{bad} row(s) have problems and will be left out.\n\nImport the rest?", "Some rows skipped", "Import the rest", "Go back"):
                return
        ok, lines = guard(self, importer.purchase_lines, self.conn, self.prepared, self.create.isChecked())
        if not ok:
            return
        if not lines:
            warn(self, "Nothing to import."); return
        self.result_lines = lines
        self.accept()
