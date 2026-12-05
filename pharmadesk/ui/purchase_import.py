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


class ColumnMapDialog(QDialog):
    """Pop-up shown as soon as a file is chosen: match each field of the bill to a column of the file.
    Shows the first rows of the file and a live sample next to each choice."""

    WHOLE = ("inv_no", "inv_date", "cd_pct")

    def __init__(self, parent, headers, rows, mapping, fields):
        super().__init__(parent)
        self.headers, self.rows, self.fields, self.combos, self.samples = headers, rows, fields, {}, {}
        self.setWindowTitle("Match the columns of your file"); self.resize(1100, 760)
        v = QVBoxLayout(self); v.setContentsMargins(20, 16, 20, 16); v.setSpacing(8)
        v.addWidget(label("Match the columns", "h1"))
        v.addWidget(label("This is how your file starts. For each item on the left choose the column that holds it. We have guessed – fix anything that is wrong. "
                          "Fields marked * are needed.", "muted"))
        prev = make_table([h or f"(column {i + 1})" for i, h in enumerate(headers)], [130] * len(headers), stretch=0)
        prev.setMaximumHeight(190)
        fill(prev, [[("" if c is None else str(c)) for c in r[:len(headers)]] for r in rows[:6]])
        v.addWidget(prev)
        g = QGridLayout(); g.setHorizontalSpacing(10); g.setVerticalSpacing(6)
        self.opts = ["— not in my file —"] + [h or f"(column {i + 1})" for i, h in enumerate(headers)]
        n_bill = 0
        for key, lab, req in fields:
            if key in self.WHOLE:
                continue
            self._row(g, n_bill, key, lab, req, mapping); n_bill += 1
        v.addWidget(card(g))
        v.addWidget(label("Whole-bill details (read from the first row; optional)", "muted"))
        g2 = QGridLayout(); g2.setHorizontalSpacing(10); g2.setVerticalSpacing(6)
        for n, (key, lab, req) in enumerate(f for f in fields if f[0] in self.WHOLE):
            self._row(g2, n, key, lab, req, mapping)
        v.addWidget(card(g2))
        self.remember = QCheckBox("Remember this matching for this supplier"); self.remember.setChecked(True)
        b = QHBoxLayout(); ok = QPushButton("Use this matching"); ok.setObjectName("primary"); cancel = QPushButton("Cancel")
        b.addWidget(self.remember); b.addStretch(1); b.addWidget(cancel); b.addWidget(ok); v.addLayout(b)
        ok.clicked.connect(self.try_accept); cancel.clicked.connect(self.reject)

    def _row(self, g, n, key, lab, req, mapping):
        r, c = divmod(n, 2)
        g.addWidget(QLabel(lab + (" *" if req else "")), r, c * 3)
        cb = QComboBox(); cb.addItems(self.opts); cb.setMinimumWidth(190)
        cb.setCurrentIndex(mapping[key] + 1 if key in mapping else 0)
        sm = QLabel(""); sm.setStyleSheet("color:#6b7a75"); sm.setMinimumWidth(130)
        cb.currentIndexChanged.connect(lambda _=0, k=key: self._sample(k))
        g.addWidget(cb, r, c * 3 + 1); g.addWidget(sm, r, c * 3 + 2)
        self.combos[key], self.samples[key] = cb, sm
        self._sample(key)

    def _sample(self, key):
        i = self.combos[key].currentIndex() - 1
        val = ""
        if i >= 0:
            for r in self.rows[:20]:
                if i < len(r) and r[i] not in (None, ""):
                    val = str(r[i]); break
        self.samples[key].setText(f"e.g. {val[:22]}" if val else "")

    def mapping(self):
        return {k: cb.currentIndex() - 1 for k, cb in self.combos.items() if cb.currentIndex() > 0}

    def try_accept(self):
        m = self.mapping()
        miss = [lab for k, lab, req in self.fields if req and k not in m]
        if miss:
            warn(self, "Please choose a column for: " + ", ".join(miss)); return
        used = [i for i in m.values()]
        if len(used) != len(set(used)):
            from .common import ask
            if not ask(self, "The same column is chosen for two different things. Continue anyway?", "Same column twice", "Continue", "Go back"):
                return
        self.accept()


class PurchaseImportDialog(QDialog):
    """Choose supplier + bill no + file, check the column matching, and the bill's lines are loaded into the purchase screen."""

    def __init__(self, parent, conn, supplier_id=None, bill_no="", date_iso=None):
        super().__init__(parent)
        self.conn = conn
        self.setWindowTitle("Import purchase bill from Excel / CSV"); self.resize(1080, 720)
        self.headers, self.rows, self.combos, self.prepared = [], [], {}, []
        self.result_lines = None; self.result_cd = 0; self.cd = 0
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
        mr = QHBoxLayout(); self.map_info = QLabel(""); self.map_info.setTextFormat(Qt.RichText)
        self.remap = QPushButton("Change column matching…"); self.remap.setEnabled(False)
        mr.addWidget(self.map_info, 1); mr.addWidget(self.remap); v.addLayout(mr)
        self.map = {}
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
        self.create.toggled.connect(self.check); self.remap.clicked.connect(self.open_map)

    def template(self):
        p, _ = QFileDialog.getSaveFileName(self, "Save blank sheet", str(Path.home() / "purchase_bill.xlsx"), "Excel (*.xlsx)")
        if not p:
            return
        import openpyxl
        wb = openpyxl.Workbook(); ws = wb.active; ws.title = "Purchase bill"
        ws.append([lab for _k, lab, _r in importer.FIELDS["purchase"]])
        ws.append(["DOLO 650 TAB", "A1234", "03/28", 100, 18.5, 10, 32.0, 24.0, 0, 12, "3004", "15 TAB"])
        wb.save(p); info(self, "Saved. Replace the sample row with the bill's lines.")

    def _key(self):
        pid = self.supplier.party_id()
        return f"purchase_map:{pid}" if pid else None

    def _saved_map(self):
        import json
        k = self._key()
        if not k:
            return None
        r = self.conn.execute("SELECT value FROM settings WHERE key=?", (k,)).fetchone()
        try:
            saved = json.loads(r["value"]) if r else None
        except ValueError:
            return None
        if not saved:
            return None
        low = {h.strip().lower(): i for i, h in enumerate(self.headers)}
        m = {f: low[h.strip().lower()] for f, h in saved.items() if h.strip().lower() in low}
        return m if len(m) >= max(3, len(saved) - 2) else None     # only if the file looks like the same layout

    def _remember(self):
        import json
        k = self._key()
        if k and getattr(self, "_do_remember", True):
            data = {f: self.headers[i] for f, i in self.map.items() if i < len(self.headers)}
            self.conn.execute("INSERT INTO settings(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (k, json.dumps(data)))
            self.conn.commit()

    def choose(self):
        p, _ = QFileDialog.getOpenFileName(self, "Open supplier bill file", str(Path.home()), "Data files (*.xlsx *.xls *.csv *.txt);;All files (*)")
        if not p:
            return
        ok, res = guard(self, importer.read_table, p)
        if not ok:
            return
        self.file.setText(p); self.headers, self.rows = res
        self.map = self._saved_map() or importer.auto_map(self.headers, "purchase")
        self.remap.setEnabled(True)
        self.open_map(first=True)

    def open_map(self, first=False):
        dlg = ColumnMapDialog(self, self.headers, self.rows, self.map, importer.fields_for("purchase"))
        if dlg.exec():
            self.map = dlg.mapping(); self._do_remember = dlg.remember.isChecked()
        elif first and not any(k in self.map for k in ("item", "batch_no", "qty")):
            return
        meta = importer.purchase_meta(self.rows, self.map)
        if meta.get("inv_no") and not self.bill_no.text().strip():
            self.bill_no.setText(meta["inv_no"])
        if meta.get("inv_date"):
            self.date.setDate(QDate.fromString(meta["inv_date"], "yyyy-MM-dd"))
        self.cd = meta.get("cd_pct") or 0
        self.check()

    def mapping(self):
        return {k: v for k, v in self.map.items() if k in {f[0] for f in importer.fields_for("purchase")}}

    def check(self, *_):
        if not self.rows:
            return
        m = self.mapping()
        missing = [lab for k, lab, req in importer.fields_for("purchase") if req and k not in m]
        if missing:
            self.prepared = []; fill(self.table, [])
            self.summary.setText(f"<span style='color:{RED}'>Match these columns first: {', '.join(missing)}</span>"); self.go.setEnabled(False); return
        used = [k for k in m if k not in ("inv_no", "inv_date", "cd_pct")]
        self.map_info.setText(f"{len(used)} columns matched" + (f" &nbsp;·&nbsp; bill no <b>{self.bill_no.text()}</b>" if self.bill_no.text() else "")
                              + (f" &nbsp;·&nbsp; cash discount <b>{self.cd:g}%</b>" if getattr(self, "cd", 0) else ""))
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
        self.result_cd = getattr(self, "cd", 0)
        self._remember()
        self.accept()
