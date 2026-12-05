"""Login and the main window."""
import threading

from PySide6.QtCore import QObject, Qt, QTimer, Signal
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QFrame, QStyle, QStyledItemDelegate, QDialog, QFrame, QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem, QMainWindow, QPushButton, QStackedWidget,
    QVBoxLayout, QWidget,
)

from .. import APP_NAME, APP_VERSION, auth, backup, masters, updater
from .common import GREEN, Page, label, warn
from .accounts_ui import AccountsPage
from .bills import BillsPage
from .masters import MastersPage
from .orders import OrdersPage
from .purchase import PurchasePage, ReturnsPage
from .receipts import ReceiptsPage
from .reports import DashboardPage, ReportsPage
from .sales import SalesPage
from .settings import SettingsPage
from .stock import StockPage
from .update_ui import run_update


class LoginDialog(QDialog):
    def __init__(self, conn):
        super().__init__()
        self.conn = conn
        self.setWindowTitle(APP_NAME); self.setFixedWidth(380)
        v = QVBoxLayout(self); v.setContentsMargins(30, 28, 30, 24); v.setSpacing(10)
        t = QLabel(f"<span style='font-size:24px;font-weight:700;color:{GREEN}'>{APP_NAME}</span>"); t.setAlignment(Qt.AlignCenter); v.addWidget(t)
        s = QLabel("Wholesale pharma billing"); s.setObjectName("muted"); s.setAlignment(Qt.AlignCenter); v.addWidget(s); v.addSpacing(10)
        self.user = QLineEdit("KMPHARMA"); self.pw = QLineEdit(); self.pw.setEchoMode(QLineEdit.Password); self.pw.setPlaceholderText("Password")
        v.addWidget(label("User name", "muted")); v.addWidget(self.user); v.addWidget(label("Password", "muted")); v.addWidget(self.pw)
        self.msg = QLabel(""); self.msg.setStyleSheet("color:#c0392b"); self.msg.setWordWrap(True); v.addWidget(self.msg)
        b = QPushButton("Sign in"); b.setObjectName("primary"); b.setDefault(True); v.addWidget(b)
        b.clicked.connect(self.try_login); self.pw.returnPressed.connect(self.try_login); self.pw.setFocus()

    def try_login(self):
        left = auth.lock_seconds_left()
        if left:
            self.msg.setText(f"Too many wrong tries. Please wait {left} seconds."); return
        if auth.verify_login(self.conn, self.user.text(), self.pw.text()):
            self.accept()
        else:
            left = auth.lock_seconds_left()
            self.msg.setText(f"Too many wrong tries. Please wait {left} seconds." if left else "User name or password is not correct.")
            self.pw.clear(); self.pw.setFocus()


NAV = [("Dashboard", DashboardPage, ""), ("Sales", SalesPage, "F2"), ("Purchase", PurchasePage, "F3"), ("Returns", ReturnsPage, "F5"),
       ("Saved bills", BillsPage, "F9"), ("Orders & challans", OrdersPage, "F11"), ("Receipts & Payments", ReceiptsPage, "F4"), ("Stock & Expiry", StockPage, "F6"), ("Reports", ReportsPage, "F7"),
       ("Masters", MastersPage, "F8"), ("Accounts & banking", AccountsPage, "F12"), ("Settings", SettingsPage, "")]


class NavDelegate(QStyledItemDelegate):
    """Menu row: name on the left, shortcut key on the right."""

    def paint(self, painter, option, index):
        from PySide6.QtCore import QRectF
        from PySide6.QtGui import QColor, QFont
        painter.save()
        r = QRectF(option.rect).adjusted(0, 2, 0, -2)
        sel = bool(option.state & QStyle.State_Selected)
        if sel:
            painter.setRenderHint(painter.RenderHint.Antialiasing); painter.setPen(Qt.NoPen); painter.setBrush(QColor("#25a287")); painter.drawRoundedRect(r, 10, 10)
        elif option.state & QStyle.State_MouseOver:
            painter.setRenderHint(painter.RenderHint.Antialiasing); painter.setPen(Qt.NoPen); painter.setBrush(QColor("#1f6b5a")); painter.drawRoundedRect(r, 10, 10)
        f = QFont(option.font); f.setBold(sel); painter.setFont(f)
        painter.setPen(QColor("white" if sel else "#cfe6df"))
        painter.drawText(r.adjusted(16, 0, -12, 0), Qt.AlignVCenter | Qt.AlignLeft, index.data())
        key = index.data(Qt.UserRole)
        if key:
            f.setBold(False); f.setPixelSize(12); painter.setFont(f); painter.setPen(QColor("#d6efe8" if sel else "#8fc0b2"))
            painter.drawText(r.adjusted(0, 0, -14, 0), Qt.AlignVCenter | Qt.AlignRight, key)
        painter.restore()

    def sizeHint(self, option, index):
        from PySide6.QtCore import QSize
        return QSize(100, 46)


class _Bridge(QObject):
    found = Signal(object)


class MainWindow(QMainWindow):
    def __init__(self, conn):
        super().__init__()
        self.conn = conn
        self.setWindowTitle(f"{APP_NAME}  v{APP_VERSION}"); self.resize(1440, 860); self.setMinimumSize(1180, 700)
        root = QWidget(); self.setCentralWidget(root)
        h = QHBoxLayout(root); h.setContentsMargins(0, 0, 0, 0); h.setSpacing(0)
        sidebar = QFrame(); sidebar.setObjectName("sidebar"); sidebar.setFixedWidth(250)
        side = QVBoxLayout(sidebar); side.setSpacing(0); side.setContentsMargins(0, 0, 0, 0)
        brand = QHBoxLayout(); brand.setContentsMargins(20, 22, 16, 18); brand.setSpacing(12)
        badge = QLabel("KM"); badge.setAlignment(Qt.AlignCenter); badge.setFixedSize(40, 40)
        badge.setStyleSheet("background:#25a287;color:white;font-weight:700;font-size:15px;border-radius:10px;")
        from ..core import fy_of, today_iso
        self.fy_choice = fy_of(today_iso())            # "26-27" = one year, "all" = every year
        self.fy_btn = QPushButton(); self.fy_btn.setCursor(Qt.PointingHandCursor); self.fy_btn.setFlat(True)
        self.fy_btn.setStyleSheet("QPushButton{color:white;text-align:left;border:none;padding:0;background:transparent;}"
                                  "QPushButton:hover{background:transparent;}")
        self.fy_btn.clicked.connect(self.pick_fy)
        self._set_fy_text()
        brand.addWidget(badge); brand.addWidget(self.fy_btn, 1); side.addLayout(brand)
        self.nav = QListWidget(); self.nav.setObjectName("nav"); self.nav.setItemDelegate(NavDelegate(self.nav)); self.nav.setMouseTracking(True); side.addWidget(self.nav, 1)
        h.addWidget(sidebar)
        self.stack = QStackedWidget(); h.addWidget(self.stack, 1)
        self.pages = []
        for name, cls, key in NAV:
            p = cls(conn, self); self.pages.append(p); self.stack.addWidget(p)
            it = QListWidgetItem(name); it.setData(Qt.UserRole, key); self.nav.addItem(it)
            if key:
                QShortcut(QKeySequence(key), self, activated=lambda i=len(self.pages) - 1: self.go(i))
        self.update_btn = QPushButton(""); self.update_btn.setObjectName("primary"); self.update_btn.setVisible(False)
        self.update_btn.setStyleSheet("margin:10px 16px;")
        side.addWidget(self.update_btn); self.update_btn.setVisible(False)
        ver = QLabel(f"v{APP_VERSION}"); ver.setStyleSheet("color:#9fcdc0;padding:12px 20px;font-size:12px"); side.addWidget(ver)
        self._found = None
        self.update_btn.clicked.connect(lambda: run_update(self, self._found))
        self.bridge = _Bridge(); self.bridge.found.connect(self._update_found)
        self.nav.currentRowChanged.connect(self.go)
        self.nav.setCurrentRow(1)
        self.statusBar().showMessage("Ready")

    def check_updates_later(self):
        QTimer.singleShot(3000, lambda: threading.Thread(target=lambda: self.bridge.found.emit(updater.check_latest()), daemon=True).start())

    def _update_found(self, found):
        if found:
            self._found = found
            self.update_btn.setText(f"⬆  Update to v{found['version']}"); self.update_btn.setVisible(True)
            if not getattr(self, "_update_asked", False):      # pop up once per start so it is never missed
                self._update_asked = True
                QTimer.singleShot(500, lambda: run_update(self, found))

    def go(self, i):
        self.nav.blockSignals(True); self.nav.setCurrentRow(i); self.nav.blockSignals(False)
        self.stack.setCurrentIndex(i)
        self.pages[i].refresh()

    # ---- financial year switch (click the name at the top of the sidebar)
    def _set_fy_text(self):
        co = masters.get_company(self.conn)["name"]
        fy = "All years" if self.fy_choice == "all" else f"FY 20{self.fy_choice[:2]}-{self.fy_choice[3:]}"
        self.fy_btn.setText(f"{APP_NAME}\n{fy}  ▾")
        self.fy_btn.setToolTip(f"{co} - click to switch financial year or see all years")
        self.fy_btn.setStyleSheet("QPushButton{color:white;text-align:left;border:none;padding:0;background:transparent;font-size:15px;font-weight:700;}")

    def fy_dates(self):
        """(from, to) ISO dates for the chosen year, or for all years."""
        from ..core import fy_range, today_iso
        if self.fy_choice == "all":
            first = self.conn.execute("SELECT MIN(d) FROM (SELECT MIN(date) d FROM sales_invoices UNION ALL SELECT MIN(date) FROM purchase_bills)").fetchone()[0]
            return (first or "2000-04-01"), today_iso()
        y = 2000 + int(self.fy_choice[:2])
        return fy_range(f"{y}-04-01")

    def pick_fy(self):
        from PySide6.QtWidgets import QMenu
        from ..core import fy_of, today_iso
        first = self.conn.execute("SELECT MIN(d) FROM (SELECT MIN(date) d FROM sales_invoices UNION ALL SELECT MIN(date) FROM purchase_bills)").fetchone()[0]
        cur = fy_of(today_iso()); years = [cur]
        if first:
            y = 2000 + int(fy_of(first)[:2])
            while y < 2000 + int(cur[:2]):
                years.append(f"{y % 100:02d}-{(y + 1) % 100:02d}"); y += 1
        years = sorted(set(years), reverse=True)
        m = QMenu(self)
        for fy in years:
            a = m.addAction(f"FY 20{fy[:2]}-{fy[3:]}" + ("   (current year)" if fy == cur else ""))
            a.setCheckable(True); a.setChecked(self.fy_choice == fy); a.setData(fy)
        if len(years) > 1:
            m.addSeparator()
            a = m.addAction("All years together (current + previous)"); a.setCheckable(True); a.setChecked(self.fy_choice == "all"); a.setData("all")
        pick = m.exec(self.fy_btn.mapToGlobal(self.fy_btn.rect().bottomLeft()))
        if pick:
            self.fy_choice = pick.data(); self._set_fy_text()
            self.toast("Showing " + ("all years" if self.fy_choice == "all" else f"FY 20{self.fy_choice[:2]}-{self.fy_choice[3:]}"))
            self.reload_all()

    def edit_document(self, kind, doc_id):
        """Open a saved bill for changes on its entry screen."""
        idx = {"S": 1, "P": 2, "R": 3}[kind]
        self.go(idx)
        page = self.pages[idx]
        getattr(page, {"S": "load_invoice", "P": "load_bill", "R": "load_return"}[kind])(doc_id)

    def convert_order(self, order_id):
        """Turn an order / challan / pro-forma into a bill on the normal entry screen."""
        from .. import orders
        kind = orders.get_order(self.conn, order_id)["kind"]
        idx = 2 if kind == "PO" else 1
        self.go(idx)
        page = self.pages[idx]
        page.load_order(order_id)

    def toast(self, text):
        self.statusBar().showMessage("✔ " + text, 6000)

    def reload_all(self):
        self.go(self.stack.currentIndex())

    def closeEvent(self, e):
        try:
            backup.make_backup(self.conn, tag="exit")
        except Exception:
            pass
        e.accept()
