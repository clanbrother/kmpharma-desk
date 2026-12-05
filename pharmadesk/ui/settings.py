"""Settings: company, import (Shakthi etc.), export, backup, password, data check."""
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QFileDialog, QFormLayout, QGridLayout, QHBoxLayout, QLabel, QLineEdit, QListWidget, QPlainTextEdit,
    QPushButton, QTabWidget, QTextEdit, QVBoxLayout, QWidget,
)

from .. import auth, backup, exporter, importer, mailer, masters, paths
from ..core import BusinessError, today_iso
from .shakthi_ui import ArchiveTab, ShakthiImportTab
from .common import Page, ask, card, fill, guard, info, label, make_table, open_file, warn


class ImportTab(QWidget):
    def __init__(self, conn, main, only=None, on_done=None):
        super().__init__()
        self.on_done = on_done
        self.conn, self.main = conn, main
        self.headers, self.rows, self.combos = [], [], {}
        v = QVBoxLayout(self)
        v.addWidget(label("Bring in your data from Shakthi G-Sales (or any other software)", "h1"))
        v.addWidget(label("Ask Shakthi to export each list to Excel. Import in this order: 1 Medicines → 2 Customers → 3 Suppliers → 4 Batch-wise stock → 5 Outstanding bills. "
                          "Nothing is saved until you press Import, and a backup is taken first.", "muted"))
        top = QHBoxLayout()
        self.kind = QComboBox()
        for k, t in importer.KINDS.items():
            if only is None or k in only:
                self.kind.addItem(t, k)
        self.file = QLineEdit(); self.file.setReadOnly(True); self.file.setPlaceholderText("Choose Excel / CSV / DBF file…")
        self.browse = QPushButton("Choose file…")
        self.tpl = QPushButton("Download blank Excel sheet")
        self.tpl.clicked.connect(self.template)
        top.addWidget(label("What is in the file?")); top.addWidget(self.kind); top.addWidget(self.file, 1); top.addWidget(self.browse); top.addWidget(self.tpl)
        v.addLayout(top)
        v.addWidget(label("Check that each field matches the right column of your file (we guess it for you):", "muted"))
        self.map_box = QGridLayout(); v.addWidget(card(self.map_box))
        self.preview = make_table([""], stretch=0); self.preview.setMaximumHeight(170); v.addWidget(self.preview)
        self.result = QTextEdit(); self.result.setReadOnly(True); self.result.setMaximumHeight(140); v.addWidget(self.result)
        b = QHBoxLayout()
        self.update = QCheckBox("Update items/parties that already exist")
        self.check = QPushButton("Check file"); self.go = QPushButton("Import"); self.go.setObjectName("primary"); self.go.setEnabled(False)
        b.addWidget(self.update); b.addStretch(1); b.addWidget(self.check); b.addWidget(self.go); v.addLayout(b)
        self.browse.clicked.connect(self.choose); self.kind.currentIndexChanged.connect(self.rebuild_map)
        self.check.clicked.connect(self.analyze); self.go.clicked.connect(self.do_import)

    def template(self):
        kind = self.kind.currentData()
        if kind not in importer.TEMPLATES:
            info(self, "A blank sheet is available for Medicines and Batch-wise stock. For other lists, use the export from your old software."); return
        p, _ = QFileDialog.getSaveFileName(self, "Save blank sheet", str(Path.home() / f"import_{kind}.xlsx"), "Excel (*.xlsx)")
        if p:
            ok, _ = guard(self, importer.write_template, kind, p)
            if ok:
                info(self, "Saved. Fill it in Excel (one row per batch), then use 'Choose file…' to bring it in.")

    def choose(self):
        p, _ = QFileDialog.getOpenFileName(self, "Open data file", str(Path.home()), "Data files (*.xlsx *.xls *.csv *.dbf *.txt);;All files (*)")
        if not p:
            return
        ok, res = guard(self, importer.read_table, p)
        if not ok:
            return
        self.file.setText(p); self.headers, self.rows = res
        self.rebuild_map()
        self.result.setPlainText(f"File read: {len(self.rows)} rows, {len(self.headers)} columns. Check the matching above, then press 'Check file'.")

    def rebuild_map(self):
        while self.map_box.count():
            w = self.map_box.takeAt(0).widget()
            if w:
                w.deleteLater()
        self.combos = {}
        if not self.headers:
            return
        kind = self.kind.currentData()
        auto = importer.auto_map(self.headers, kind)
        for n, (key, lab, req) in enumerate(importer.fields_for(kind)):
            r, c = divmod(n, 3)
            self.map_box.addWidget(QLabel(lab + (" *" if req else "")), r, c * 2)
            cb = QComboBox(); cb.addItem("— not in file —", None)
            for i, h in enumerate(self.headers):
                cb.addItem(h or f"(column {i + 1})", i)
            if key in auto:
                cb.setCurrentIndex(auto[key] + 1)
            self.combos[key] = cb; self.map_box.addWidget(cb, r, c * 2 + 1)
        self.preview.setColumnCount(len(self.headers)); self.preview.setHorizontalHeaderLabels(self.headers)
        fill(self.preview, [[("" if x is None else x) for x in r] for r in self.rows[:6]])
        self.go.setEnabled(False)

    def mapping(self):
        return {k: cb.currentData() for k, cb in self.combos.items() if cb.currentData() is not None}

    def analyze(self):
        if not self.rows:
            warn(self, "Choose a file first."); return
        kind, m = self.kind.currentData(), self.mapping()
        miss = [lab for key, lab, req in importer.fields_for(kind) if req and key not in m]
        if miss:
            warn(self, "Please match these required fields: " + ", ".join(miss)); return
        a = importer.analyze(self.conn, kind, self.headers, self.rows, m)
        txt = (f"{a['total']} rows read.\n  ✔ Ready: {a['ok']}\n  ⚠ Ready with a note: {a['warn']}\n  ⟳ Already in software: {a['dup']}\n  ✖ Cannot import: {a['error']}\n")
        if a["notes"]:
            txt += "\nNotes:\n  • " + "\n  • ".join(a["notes"])
        self.result.setPlainText(txt); self.go.setEnabled(a["ok"] + a["warn"] + (a["dup"] if self.update.isChecked() else 0) > 0)

    def do_import(self):
        kind = self.kind.currentData()
        if not ask(self, f"Import {importer.KINDS[kind].lower()} now?\nA backup is saved first, so you can always go back.", yes="Import", no="Cancel"):
            return
        guard(self, backup.make_backup, self.conn, None, "before_import")
        ok, res = guard(self, importer.apply, self.conn, kind, self.rows, self.mapping(), self.update.isChecked())
        if ok:
            txt = f"Done. Imported {res['imported']}, skipped {res['skipped']}."
            if res["failed"]:
                txt += "\n\nCould not import:\n  • " + "\n  • ".join(res["failed"][:20])
            self.result.setPlainText(txt); self.go.setEnabled(False)
            self.main.toast(f"Imported {res['imported']} records")
            if self.on_done:
                self.on_done()


class SettingsPage(Page):
    def __init__(self, conn, main=None):
        super().__init__(conn, main)
        root = QVBoxLayout(self); root.setContentsMargins(32, 26, 32, 24)
        root.addLayout(self.title_bar("Settings"))
        self.tabs = QTabWidget(); root.addWidget(self.tabs)
        self.tabs.addTab(self._company_tab(), "Company && invoice")
        self.shakthi_tab = ShakthiImportTab(conn, main); self.tabs.addTab(self.shakthi_tab, "Import Shakthi backup")
        self.import_tab = ImportTab(conn, main); self.tabs.addTab(self.import_tab, "Import Excel / CSV")
        self.archive_tab = ArchiveTab(conn, main); self.tabs.addTab(self.archive_tab, "Shakthi archive")
        self.tabs.addTab(self._export_tab(), "Export data")
        self.tabs.addTab(self._email_tab(), "Email")
        self.tabs.addTab(self._backup_tab(), "Backup && restore")
        self.tabs.addTab(self._security_tab(), "Password && data check")
        self.tabs.addTab(self._about_tab(), "About && updates")

    # ---- company
    def _company_tab(self):
        w = QWidget(); v = QVBoxLayout(w); f = QFormLayout(); v.addLayout(f)
        self.co = {}
        for key, lab in (("name", "Company name"), ("address", "Address"), ("city", "City"), ("state_code", "State code (Tamil Nadu = 33)"), ("gstin", "GSTIN"),
                         ("phone", "Phone"), ("dl_no", "Drug licence numbers"), ("email", "Email"), ("bank_details", "Bank details (printed on invoice)"), ("terms", "Invoice terms")):
            e = QLineEdit(); self.co[key] = e; f.addRow(lab, e)
        b = QPushButton("Save company details"); b.setObjectName("primary"); b.clicked.connect(self.save_company)
        v.addWidget(b, 0, Qt.AlignLeft); v.addStretch(1)
        return w

    def save_company(self):
        ok, _ = guard(self, masters.save_company, self.conn, {k: e.text().strip() for k, e in self.co.items()})
        if ok:
            self.main.toast("Company details saved")

    # ---- email
    def _email_tab(self):
        w = QWidget(); v = QVBoxLayout(w)
        v.addWidget(label("Send invoices by email", "h2"))
        n = QLabel("Fill this once and every invoice can be emailed to the customer with the PDF attached, straight after billing.<br>"
                   "For Gmail: turn on 2-step verification, then create an <b>App password</b> (Google Account &gt; Security &gt; App passwords) and paste it below. "
                   "Use host <b>smtp.gmail.com</b>, port <b>587</b>. (Your normal Gmail password will not work.)")
        n.setWordWrap(True); n.setTextFormat(Qt.RichText); v.addWidget(n)
        f = QFormLayout(); v.addLayout(f)
        self.em = {}
        for key, lab, ph in (("smtp_host", "Mail server", "smtp.gmail.com"), ("smtp_port", "Port", "587"), ("smtp_user", "Your email address", "you@gmail.com"),
                             ("smtp_password", "App password", ""), ("smtp_from_name", "Sender name (optional)", "KM Pharma")):
            e = QLineEdit(); e.setPlaceholderText(ph); self.em[key] = e; f.addRow(lab, e)
        self.em["smtp_password"].setEchoMode(QLineEdit.Password)
        row = QHBoxLayout()
        b = QPushButton("Save email settings"); b.setObjectName("primary"); b.clicked.connect(self.save_email)
        t = QPushButton("Send a test email to myself"); t.clicked.connect(self.test_email)
        row.addWidget(b); row.addWidget(t); row.addStretch(1); v.addLayout(row)
        v.addStretch(1)
        return w

    def save_email(self):
        ok, _ = guard(self, mailer.save_config, self.conn, {k: e.text() for k, e in self.em.items()})
        if ok:
            self.main.toast("Email settings saved")

    def test_email(self):
        mailer.save_config(self.conn, {k: e.text() for k, e in self.em.items()})
        me = self.em["smtp_user"].text().strip()
        import tempfile, os
        fd, tmp = tempfile.mkstemp(suffix=".pdf"); os.write(fd, b"%PDF-1.4\n%test\n"); os.close(fd)
        ok, _ = guard(self, mailer.send_smtp, self.conn, me, "KM Pharma Desk test", "Email is working.", tmp)
        os.unlink(tmp)
        if ok:
            info(self, f"Test email sent to {me}. Check your inbox.")

    # ---- export
    def _export_tab(self):
        w = QWidget(); v = QVBoxLayout(w)
        v.addWidget(label("Your data is always yours", "h1"))
        v.addWidget(label("Export everything to one Excel file (medicines, customers, suppliers, stock, outstanding, sales, purchases). Individual reports can be exported as Excel/PDF from the Reports screen.", "muted"))
        b = QPushButton("Export everything to Excel…"); b.setObjectName("primary"); b.clicked.connect(self.export_all)
        v.addWidget(b, 0, Qt.AlignLeft); v.addStretch(1)
        return w

    def export_all(self):
        p, _ = QFileDialog.getSaveFileName(self, "Save", str(paths.export_dir() / f"KM Pharma data {today_iso()}.xlsx"), "*.xlsx")
        if p:
            ok, _ = guard(self, exporter.export_everything, self.conn, p)
            if ok:
                info(self, "Exported."); open_file(p)

    # ---- backup
    def _backup_tab(self):
        w = QWidget(); v = QVBoxLayout(w)
        v.addWidget(label("Backups", "h1"))
        v.addWidget(label("A backup is saved automatically every time you close the app (last 30 are kept). Keep a second copy on a pen drive or another folder.", "muted"))
        self.bk_list = QListWidget(); v.addWidget(self.bk_list, 1)
        h = QHBoxLayout()
        for t, fn, prim in (("Backup now", self.backup_now, True), ("Copy backup to pen drive / folder…", self.backup_other, False), ("Restore selected backup…", self.restore, False), ("Restore from a file…", self.restore_file, False)):
            b = QPushButton(t); b.clicked.connect(fn); b.setObjectName("primary" if prim else ""); h.addWidget(b)
        h.addStretch(1); v.addLayout(h)
        return w

    def backup_now(self):
        ok, p = guard(self, backup.make_backup, self.conn)
        if ok:
            self.main.toast(f"Backup saved: {p.name}"); self.refresh()

    def backup_other(self):
        d = QFileDialog.getExistingDirectory(self, "Choose folder or pen drive")
        if d:
            ok, p = guard(self, backup.make_backup, self.conn, d)
            if ok:
                info(self, f"Backup saved to\n{p}")

    def restore(self):
        i = self.bk_list.currentRow()
        files = backup.list_backups()
        if i < 0 or i >= len(files):
            warn(self, "Click a backup in the list first."); return
        self._restore(files[i])

    def restore_file(self):
        p, _ = QFileDialog.getOpenFileName(self, "Choose backup file", str(Path.home()), "Backups (*.db)")
        if p:
            self._restore(Path(p))

    def _restore(self, f):
        if ask(self, f"Replace ALL current data with this backup?\n\n{f.name}\n\nYour current data is saved as a backup first.", yes="Restore", no="Cancel"):
            ok, _ = guard(self, backup.restore_backup, self.conn, f)
            if ok:
                info(self, "Restored. The app will now reload."); self.main.reload_all()

    def _about_tab(self):
        from .. import APP_NAME, APP_VERSION
        from .update_ui import check_now
        w = QWidget(); v = QVBoxLayout(w)
        v.addWidget(label(f"{APP_NAME}  v{APP_VERSION}", "h1"))
        v.addWidget(label("The program checks for new versions by itself when it starts (internet needed only for this). Your bills and stock are never touched by an update.", "muted"))
        b = QPushButton("Check for updates now"); b.setObjectName("primary"); b.clicked.connect(lambda: check_now(self.main)); v.addWidget(b, 0, Qt.AlignLeft)
        v.addStretch(1)
        return w

    # ---- security
    def _security_tab(self):
        w = QWidget(); v = QVBoxLayout(w); f = QFormLayout(); v.addLayout(f)
        self.old, self.new1, self.new2 = QLineEdit(), QLineEdit(), QLineEdit()
        for e in (self.old, self.new1, self.new2):
            e.setEchoMode(QLineEdit.Password)
        f.addRow("Current password", self.old); f.addRow("New password", self.new1); f.addRow("Repeat new password", self.new2)
        b = QPushButton("Change password"); b.clicked.connect(self.change_pw); v.addWidget(b, 0, Qt.AlignLeft)
        v.addSpacing(20); v.addWidget(label("Data check", "h1"))
        v.addWidget(label("Confirms that stock and accounts add up. Run it now and then.", "muted"))
        c = QPushButton("Run data check"); c.clicked.connect(self.run_check); v.addWidget(c, 0, Qt.AlignLeft)
        self.check_out = QTextEdit(); self.check_out.setReadOnly(True); self.check_out.setMaximumHeight(160); v.addWidget(self.check_out); v.addStretch(1)
        return w

    def change_pw(self):
        if self.new1.text() != self.new2.text():
            warn(self, "The two new passwords are not the same."); return
        ok, _ = guard(self, auth.change_password, self.conn, self.old.text(), self.new1.text())
        if ok:
            self.old.clear(); self.new1.clear(); self.new2.clear(); self.main.toast("Password changed")

    def run_check(self):
        p = backup.integrity_report(self.conn)
        self.check_out.setPlainText("✔ Everything adds up. No problems found." if not p else "\n".join("• " + x for x in p))

    def refresh(self):
        self.archive_tab.refresh()
        c = masters.get_company(self.conn)
        for k, e in self.co.items():
            e.setText(str(c.get(k) or ""))
        cfg = mailer.get_config(self.conn)
        for k, e in self.em.items():
            e.setText(cfg.get(k, ))
        self.bk_list.clear()
        for f in backup.list_backups():
            self.bk_list.addItem(f"{f.name}    ({f.stat().st_size // 1024} KB)")
