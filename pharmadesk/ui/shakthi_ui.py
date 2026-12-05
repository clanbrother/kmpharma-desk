"""Settings tabs: import a whole Shakthi backup, and browse everything else Shakthi stored."""
import json
import time
import traceback
from pathlib import Path

from PySide6.QtCore import QThread, QTimer, Qt, Signal
from PySide6.QtWidgets import (QProgressBar, QCheckBox, QComboBox, QFileDialog, QHBoxLayout, QLabel, QLineEdit, QListWidget, QPushButton, QTextEdit,
                               QVBoxLayout, QWidget)

from .. import backup, db, paths, shakthi_import
from ..core import BusinessError
from .common import ask, fill, guard, info, label, make_table, warn


class _Worker(QThread):
    progress = Signal(str, int)
    done = Signal(object, object)
    failed = Signal(str)

    def __init__(self, files):
        super().__init__()
        self.files = files

    def run(self):
        try:
            conn = db.connect()
            rep, notes = shakthi_import.import_backups(conn, self.files, lambda m, pct=None: self.progress.emit(m, -1 if pct is None else pct))
            conn.close()
            self.done.emit(rep, notes)
        except BusinessError as e:
            self.failed.emit(str(e))
        except Exception as e:                       # never leave the window hanging
            tb = traceback.format_exc()
            try:
                (paths.data_dir() / "import_error.log").write_text(tb, encoding="utf-8")
            except Exception:
                pass
            self.failed.emit(f"Unexpected problem: {type(e).__name__}: {e}\n\nDetails were saved to import_error.log in the app's data folder.")


class ShakthiImportTab(QWidget):
    def __init__(self, conn, main):
        super().__init__()
        self.conn, self.main, self.files, self.worker = conn, main, [], None
        v = QVBoxLayout(self)
        v.addWidget(label("Import your complete Shakthi G-Sales data from backup files (.bak)", "h1"))
        t = QLabel("Choose the backup of <b>each financial year</b> (for example the 2025-26 and the 2026-27 .bak files). We read them directly - you do not need SQL Server.<br>"
                   "Brought in: medicines, schemes, companies, salesmen, customers and suppliers (every field), batch-wise stock, all sales / purchase bills with items, returns, "
                   "receipts, payments, the full party ledger and outstanding. Everything else Shakthi keeps (purchase orders, sales orders, delivery challans, audit trail, HSN list "
                   "and more) is saved in the <b>Shakthi archive</b>. Login passwords are never copied.")
        t.setWordWrap(True); t.setTextFormat(Qt.RichText); v.addWidget(t)
        row = QHBoxLayout()
        self.lst = QListWidget(); self.lst.setMaximumHeight(90)
        col = QVBoxLayout(); add = QPushButton("Add backup file…"); clr = QPushButton("Clear"); col.addWidget(add); col.addWidget(clr); col.addStretch(1)
        row.addWidget(self.lst, 1); row.addLayout(col); v.addLayout(row)
        self.wipe = QCheckBox("Erase the medicines, parties, stock and bills currently in this software first (needed if you have test data)")
        v.addWidget(self.wipe)
        self.go = QPushButton("Import everything"); self.go.setObjectName("primary"); self.go.setEnabled(False)
        v.addWidget(self.go, 0, Qt.AlignLeft)
        self.bar = QProgressBar(); self.bar.setRange(0, 100); self.bar.setTextVisible(True); self.bar.setFormat("%p%"); self.bar.hide(); v.addWidget(self.bar)
        self.status = QLabel(""); self.status.setObjectName("muted"); v.addWidget(self.status)
        self.log = QTextEdit(); self.log.setReadOnly(True); v.addWidget(self.log, 1)
        self.tick = QTimer(self); self.tick.setInterval(500); self.tick.timeout.connect(self._tick); self.t0 = 0; self.stage = ""
        add.clicked.connect(self.add); clr.clicked.connect(self.clear); self.go.clicked.connect(self.start)

    def add(self):
        ps, _ = QFileDialog.getOpenFileNames(self, "Shakthi backup files", str(Path.home()), "SQL Server backup (*.bak);;All files (*)")
        for p in ps:
            if p not in self.files:
                self.files.append(p); self.lst.addItem(p)
        self.go.setEnabled(bool(self.files))

    def clear(self):
        self.files = []; self.lst.clear(); self.go.setEnabled(False)

    def start(self):
        if shakthi_import.has_business_data(self.conn):
            if not self.wipe.isChecked():
                warn(self, "This software already has medicines / parties / bills. Tick 'Erase ... first' to replace them with the Shakthi data (a backup is saved first)."); return
            if not ask(self, "This will ERASE all medicines, parties, stock and bills now in the software and replace them with the Shakthi data.\n\nA backup is saved first.\n\nContinue?",
                       "Erase and import", "Erase and import", "Cancel"):
                return
        elif not ask(self, "Import the Shakthi backup now? This can take a minute or two.", "Import", "Import", "Cancel"):
            return
        ok, _ = guard(self, backup.make_backup, self.conn, None, "before_shakthi_import")
        if not ok:
            return
        if self.wipe.isChecked() and shakthi_import.has_business_data(self.conn):
            ok, _ = guard(self, shakthi_import.reset_business_data, self.conn)
            if not ok:
                return
        self.go.setEnabled(False); self.log.setPlainText("Starting … please keep this window open. This usually takes 1 to 3 minutes.")
        self.bar.setValue(1); self.bar.show(); self.t0 = time.time(); self.stage = "Starting …"; self.tick.start()
        self.worker = _Worker(list(self.files))
        self.worker.progress.connect(self.on_progress)
        self.worker.done.connect(self.finished); self.worker.failed.connect(self.failed)
        self.worker.start()

    def on_progress(self, msg, pct):
        self.stage = msg
        if pct >= 0:
            self.bar.setValue(pct)
            self.log.append(f"[{pct}%] {msg}")
        self._tick()

    def _tick(self):
        e = int(time.time() - self.t0)
        self.status.setText(f"Working … {e // 60}:{e % 60:02d}   |   {self.stage}   (it is still running - do not close)")

    def failed(self, msg):
        self.tick.stop(); self.bar.hide(); self.status.setText("")
        self.go.setEnabled(True)
        self.log.append("\n✖ " + msg)
        warn(self, msg + "\n\nNothing was imported. Your earlier data is in the automatic backup.")

    def finished(self, rep, notes):
        self.tick.stop(); self.bar.setValue(100); self.status.setText("Done.")
        self.go.setEnabled(True)
        lines = ["\n✔ Import finished.\n"] + [f"  {k}: {v:,}" for k, v in sorted(rep.items())]
        if notes:
            lines += ["", "Notes:"] + ["  • " + n for n in notes]
        self.log.append("\n".join(lines))
        self.main.toast("Shakthi data imported")
        self.main.reload_all()


class ArchiveTab(QWidget):
    """Browse / export everything from Shakthi that has no screen of its own."""

    def __init__(self, conn, main):
        super().__init__()
        self.conn, self.main = conn, main
        v = QVBoxLayout(self)
        v.addWidget(label("Shakthi archive", "h1"))
        v.addWidget(label("Everything else your Shakthi system stored (purchase orders, sales orders, delivery challans, audit trail, HSN list, reports setup …). Read-only.", "muted"))
        top = QHBoxLayout()
        self.tbl = QComboBox(); self.search = QLineEdit(); self.search.setPlaceholderText("Search inside this list…")
        self.export = QPushButton("Export to Excel")
        top.addWidget(self.tbl, 1); top.addWidget(self.search, 2); top.addWidget(self.export); v.addLayout(top)
        self.table = make_table([""], stretch=0); v.addWidget(self.table, 1)
        self.info = QLabel(""); self.info.setObjectName("muted"); v.addWidget(self.info)
        self.tbl.currentIndexChanged.connect(self.load); self.search.returnPressed.connect(self.load); self.export.clicked.connect(self.do_export)
        self.cols, self.rows = [], []

    def refresh(self):
        cur = self.tbl.currentData()
        self.tbl.blockSignals(True); self.tbl.clear()
        for r in self.conn.execute("SELECT tbl, COUNT(*) n FROM shakthi_archive GROUP BY tbl ORDER BY tbl"):
            self.tbl.addItem(f"{r['tbl']}  ({r['n']:,})", r["tbl"])
        i = self.tbl.findData(cur); self.tbl.setCurrentIndex(max(i, 0)); self.tbl.blockSignals(False)
        self.load()

    def load(self, *_):
        t = self.tbl.currentData()
        if not t:
            self.table.setRowCount(0); self.info.setText("Nothing archived yet - import a Shakthi backup first."); return
        q = self.search.text().strip()
        sql, args = "SELECT fy, data FROM shakthi_archive WHERE tbl=?", [t]
        if q:
            sql += " AND data LIKE ?"; args.append(f"%{q}%")
        rows = [(r["fy"], json.loads(r["data"])) for r in self.conn.execute(sql + " ORDER BY id LIMIT 2000", args)]
        cols = []
        for _, d in rows:
            for k in d:
                if k not in cols:
                    cols.append(k)
        self.cols, self.rows = ["Year"] + cols, [[fy] + [d.get(c, "") for c in cols] for fy, d in rows]
        self.table.setColumnCount(len(self.cols)); self.table.setHorizontalHeaderLabels(self.cols)
        fill(self.table, self.rows[:500])
        self.info.setText(f"Showing {min(len(self.rows), 500)} of {len(self.rows)}{'+' if len(self.rows) >= 2000 else ''} records. Use Export to get all of them.")

    def do_export(self):
        t = self.tbl.currentData()
        if not t:
            return
        p, _ = QFileDialog.getSaveFileName(self, "Save", str(paths.export_dir() / f"Shakthi {t}.xlsx"), "*.xlsx")
        if not p:
            return
        import openpyxl
        rows = [(r["fy"], json.loads(r["data"])) for r in self.conn.execute("SELECT fy,data FROM shakthi_archive WHERE tbl=? ORDER BY id", (t,))]
        cols = []
        for _x, d in rows:
            for k in d:
                if k not in cols:
                    cols.append(k)
        wb = openpyxl.Workbook(write_only=True); ws = wb.create_sheet(t[:30]); ws.append(["Year"] + cols)
        for fy, d in rows:
            ws.append([fy] + [d.get(c, "") for c in cols])
        wb.save(p); info(self, f"Saved {len(rows):,} records.")
