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
from .masters import MastersPage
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
       ("Receipts & Payments", ReceiptsPage, "F4"), ("Stock & Expiry", StockPage, "F6"), ("Reports", ReportsPage, "F7"),
       ("Masters", MastersPage, "F8"), ("Settings", SettingsPage, "")]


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
        bt = QLabel(f"<div style='color:white;font-size:15px;font-weight:700'>{APP_NAME}</div><div style='color:#9fcdc0;font-size:12px'>FY {fy_of(today_iso())} · {masters.get_company(conn)['name']}</div>")
        brand.addWidget(badge); brand.addWidget(bt, 1); side.addLayout(brand)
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

    def go(self, i):
        self.nav.blockSignals(True); self.nav.setCurrentRow(i); self.nav.blockSignals(False)
        self.stack.setCurrentIndex(i)
        self.pages[i].refresh()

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
