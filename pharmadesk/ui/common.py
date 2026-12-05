"""Shared look, helpers and the item pop-up search used on every entry screen."""
import os
import sys

from PySide6.QtCore import QDate, QEvent, QPoint, Qt, Signal
from PySide6.QtGui import QColor, QFont, QKeySequence
from PySide6.QtWidgets import (
    QAbstractItemView, QComboBox, QCompleter, QDateEdit, QDialog, QFrame, QHBoxLayout, QHeaderView, QLabel,
    QLineEdit, QMessageBox, QPushButton, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
)

from .. import trading
from ..core import BusinessError, fmt_expiry, indian

GREEN = "#1f6f5c"
GREEN_DARK = "#17584a"
GREEN_SOFT = "#e4f1ed"
RED = "#c0392b"
AMBER = "#b9770e"
INK = "#1b2b27"
MUTED = "#6a7a75"
LINE = "#d9e1de"

QSS = f"""
* {{ font-family: 'Segoe UI', 'Noto Sans', 'DejaVu Sans', sans-serif; font-size: 14px; color: {INK}; }}
QMainWindow, QDialog, QWidget#page {{ background: #f3f6f5; }}
QToolTip {{ background: white; color: {INK}; border: 1px solid {LINE}; padding: 4px; }}
QLineEdit, QComboBox, QDateEdit, QSpinBox, QDoubleSpinBox, QPlainTextEdit, QTextEdit {{
    background: white; border: 1px solid {LINE}; border-radius: 8px; padding: 7px 10px; min-height: 22px;
    selection-background-color: {GREEN}; selection-color: white; }}
QLineEdit:focus, QComboBox:focus, QDateEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus, QPlainTextEdit:focus {{ border: 2px solid {GREEN}; padding: 6px 9px; }}
QLineEdit[readOnly="true"] {{ background: #eef2f0; }}
QComboBox::drop-down, QDateEdit::drop-down {{ border: none; width: 26px; }}
QComboBox QAbstractItemView, QCompleter QAbstractItemView {{ background: white; color: {INK}; border: 1px solid {LINE};
    selection-background-color: {GREEN_SOFT}; selection-color: {INK}; outline: 0; padding: 4px; }}
QPushButton {{ background: white; border: 1px solid {LINE}; border-radius: 8px; padding: 8px 16px; min-height: 22px; }}
QPushButton:hover {{ background: {GREEN_SOFT}; }}
QPushButton:focus {{ border: 2px solid {GREEN}; padding: 7px 15px; }}
QPushButton#primary {{ background: {GREEN}; color: white; border: none; font-weight: 600; padding: 9px 20px; }}
QPushButton#primary:hover {{ background: {GREEN_DARK}; }}
QPushButton#danger {{ color: {RED}; }}
QPushButton#link {{ border: none; background: transparent; color: {GREEN}; font-weight: 600; padding: 4px 8px; }}
QPushButton:disabled {{ color: #9aa8a3; background: #eef2f0; }}
QCheckBox {{ spacing: 8px; }}
QTableWidget, QListWidget {{ background: white; border: 1px solid {LINE}; border-radius: 10px; gridline-color: #eef2f0;
    selection-background-color: {GREEN_SOFT}; selection-color: {INK}; alternate-background-color: #fafcfb; outline: 0; }}
QTableWidget::item, QListWidget::item {{ padding: 4px 8px; color: {INK}; }}
QListWidget#reportlist::item {{ padding: 10px 12px; border-radius: 6px; margin: 2px 4px; }}
QListWidget#reportlist::item:selected {{ background: {GREEN_SOFT}; color: {GREEN_DARK}; font-weight: 600; }}
QListWidget#reportlist::item:hover {{ background: #f1f6f4; }}
QHeaderView::section {{ background: #eef3f1; color: {INK}; border: none; border-bottom: 1px solid {LINE}; padding: 9px 10px; font-weight: 600; }}
QTableCornerButton::section {{ background: #eef3f1; border: none; }}
QScrollBar:vertical {{ background: transparent; width: 12px; margin: 2px; }}
QScrollBar::handle:vertical {{ background: #c5d1cd; border-radius: 5px; min-height: 30px; }}
QScrollBar:horizontal {{ background: transparent; height: 12px; margin: 2px; }}
QScrollBar::handle:horizontal {{ background: #c5d1cd; border-radius: 5px; min-width: 30px; }}
QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; height: 0; }}
QFrame#sidebar {{ background: {GREEN_DARK}; }}
QListWidget#nav {{ background: transparent; border: none; outline: 0; padding: 0 12px; }}
QListWidget#nav::item {{ color: #cfe6df; padding: 12px 14px; border-radius: 10px; margin: 2px 0; }}
QListWidget#nav::item:selected {{ background: #20917a; color: white; font-weight: 600; }}
QListWidget#nav::item:hover {{ background: #1f6b5a; }}
QFrame#card {{ background: white; border: 1px solid {LINE}; border-radius: 14px; }}
QFrame#row {{ background: #f7faf9; border: 1px solid #e6edea; border-radius: 10px; }}
QLabel {{ background: transparent; }}
QLabel#h1 {{ font-size: 22px; font-weight: 700; }}
QLabel#h2 {{ font-size: 15px; font-weight: 700; }}
QLabel#muted {{ color: {MUTED}; font-size: 13px; }}
QLabel#big {{ font-size: 24px; font-weight: 700; }}
QLabel#badge {{ border-radius: 11px; padding: 2px 9px; font-weight: 700; font-size: 12px; }}
QTabWidget::pane {{ border: 1px solid {LINE}; border-radius: 10px; background: white; top: -1px; }}
QTabBar::tab {{ padding: 10px 18px; background: transparent; color: {MUTED}; border-bottom: 3px solid transparent; margin-right: 4px; }}
QTabBar::tab:selected {{ color: {GREEN_DARK}; font-weight: 600; border-bottom: 3px solid {GREEN}; }}
QCalendarWidget QWidget {{ background: white; color: {INK}; alternate-background-color: #f3f6f5; }}
QCalendarWidget QToolButton {{ background: white; color: {INK}; border: none; padding: 6px 10px; font-weight: 600; }}
QCalendarWidget QToolButton:hover {{ background: {GREEN_SOFT}; }}
QCalendarWidget QAbstractItemView:enabled {{ color: {INK}; background: white; selection-background-color: {GREEN}; selection-color: white; }}
QCalendarWidget QAbstractItemView:disabled {{ color: #b6c2be; }}
QMenu {{ background: white; border: 1px solid {LINE}; padding: 4px; }}
QMenu::item {{ padding: 6px 20px; border-radius: 4px; }}
QMenu::item:selected {{ background: {GREEN_SOFT}; color: {INK}; }}
QMessageBox {{ background: white; }}
QProgressDialog {{ background: white; }}
QStatusBar {{ background: #e9efed; color: {MUTED}; }}
"""


def info(parent, text, title="KM Pharma Desk"):
    QMessageBox.information(parent, title, text)


def warn(parent, text, title="Please check"):
    QMessageBox.warning(parent, title, text)


def ask(parent, text, title="Please confirm", yes="Yes", no="No") -> bool:
    b = QMessageBox(QMessageBox.Question, title, text, parent=parent)
    y = b.addButton(yes, QMessageBox.YesRole)
    b.addButton(no, QMessageBox.NoRole)
    b.exec()
    return b.clickedButton() is y


def guard(parent, fn, *a, **k):
    """Run an action; show friendly errors instead of crashing. Returns (ok, result)."""
    try:
        return True, fn(*a, **k)
    except BusinessError as e:
        warn(parent, str(e))
    except ValueError as e:
        warn(parent, str(e))
    return False, None


def open_file(path):
    try:
        if sys.platform.startswith("win"):
            os.startfile(str(path))  # type: ignore[attr-defined]
        elif sys.platform == "darwin":
            os.system(f'open "{path}"')
        else:
            os.system(f'xdg-open "{path}" >/dev/null 2>&1 &')
    except Exception:
        pass


def card(layout=None):
    f = QFrame(); f.setObjectName("card")
    if layout is not None:
        layout.setContentsMargins(20, 16, 20, 16)
        f.setLayout(layout)
    return f


def label(text, obj=None, bold=False):
    l = QLabel(text)
    if obj:
        l.setObjectName(obj)
    if bold:
        f = l.font(); f.setBold(True); l.setFont(f)
    return l


def money(x):
    return indian(x)


def make_table(columns, widths=None, stretch=0, select_rows=True):
    t = QTableWidget(0, len(columns))
    t.setHorizontalHeaderLabels(columns)
    t.verticalHeader().setVisible(False)
    t.setAlternatingRowColors(True)
    t.setEditTriggers(QAbstractItemView.NoEditTriggers)
    if select_rows:
        t.setSelectionBehavior(QAbstractItemView.SelectRows)
        t.setSelectionMode(QAbstractItemView.SingleSelection)
    t.verticalHeader().setDefaultSectionSize(38)
    t.setShowGrid(False)
    h = t.horizontalHeader()
    h.setStretchLastSection(False)
    h.setMinimumSectionSize(70)
    for i in range(len(columns)):
        h.setSectionResizeMode(i, QHeaderView.Interactive)
    if widths:
        for i, w in enumerate(widths):
            t.setColumnWidth(i, w)
    h.setSectionResizeMode(stretch, QHeaderView.Stretch)
    return t


def fill(table, rows, numeric_cols=(), colors=None):
    """rows: list of lists. numeric_cols are right aligned. colors: {row: QColor} text colour."""
    table.setRowCount(0)
    table.setRowCount(len(rows))
    for r, row in enumerate(rows):
        for c, v in enumerate(row):
            if isinstance(v, float):
                txt = f"{v:,.2f}"
            else:
                txt = "" if v is None else str(v)
            it = QTableWidgetItem(txt)
            if c in numeric_cols or isinstance(v, (int, float)):
                it.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
            if colors and r in colors:
                it.setForeground(colors[r])
            table.setItem(r, c, it)


def qdate_to_iso(qd: QDate) -> str:
    return qd.toString("yyyy-MM-dd")


def date_edit(iso=None):
    d = QDateEdit()
    d.setCalendarPopup(True)
    d.setDisplayFormat("dd/MM/yyyy")
    d.setDate(QDate.fromString(iso, "yyyy-MM-dd") if iso else QDate.currentDate())
    return d


class PartyCombo(QComboBox):
    """Type a few letters of the name; pick from the list."""

    def __init__(self, conn, ptype, parent=None):
        super().__init__(parent)
        self.conn, self.ptype = conn, ptype
        self.setEditable(True)
        self.setInsertPolicy(QComboBox.NoInsert)
        self.reload()

    def reload(self):
        from .. import masters
        cur = self.party_id()
        self.clear()
        self.addItem("", None)
        for p in masters.list_parties(self.conn, self.ptype):
            self.addItem(p["name"] + (f"  ·  {p['city']}" if p.get("city") else ""), p["id"])
        c = QCompleter([self.itemText(i) for i in range(self.count())], self)
        c.setCaseSensitivity(Qt.CaseInsensitive)
        c.setFilterMode(Qt.MatchContains)
        self.setCompleter(c)
        if cur:
            self.set_party(cur)
        else:
            self.setCurrentIndex(0)

    def party_id(self):
        i = self.findText(self.currentText(), Qt.MatchFixedString | Qt.MatchCaseSensitive)
        if i < 0:
            i = self.findText(self.currentText(), Qt.MatchFixedString)
        return self.itemData(i) if i >= 0 else None

    def set_party(self, pid):
        i = self.findData(pid)
        self.setCurrentIndex(i if i >= 0 else 0)


class ItemSearch(QLineEdit):
    """Type letters -> a pop-up list of every medicine containing them, with stock, expiry, rate and offer.
    Up/Down to move, Enter to pick, Esc to close."""
    picked = Signal(dict)

    def __init__(self, conn, date_getter, parent=None, placeholder="Type medicine name (e.g. DOL)…"):
        super().__init__(parent)
        self.conn, self.date_getter = conn, date_getter
        self.setPlaceholderText(placeholder)
        self.pop = QTableWidget(0, 6, self)
        self.pop.setWindowFlags(Qt.ToolTip)
        self.pop.setFocusPolicy(Qt.NoFocus)
        self.pop.setHorizontalHeaderLabels(["Medicine", "Pack", "Stock", "Exp", "Rate", "Offer"])
        self.pop.verticalHeader().setVisible(False)
        self.pop.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.pop.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.pop.setSelectionMode(QAbstractItemView.SingleSelection)
        self.pop.verticalHeader().setDefaultSectionSize(28)
        for i, w in enumerate([300, 70, 70, 60, 80, 70]):
            self.pop.setColumnWidth(i, w)
        self.pop.setFixedWidth(sum([300, 70, 70, 60, 80, 70]) + 4)
        self.pop.setStyleSheet(f"QTableWidget {{ background: white; border: 2px solid {GREEN}; }}"
                               f"QTableWidget::item:selected {{ background: {GREEN_SOFT}; color: {INK}; }}")
        self.pop.cellClicked.connect(lambda r, c: self._choose(r))
        self.pop.hide()
        self._rows = []
        self.textEdited.connect(self._search)

    def _search(self, text):
        if not text.strip():
            self.pop.hide(); return
        self._rows = trading.search_items(self.conn, text, self.date_getter())
        self.pop.setRowCount(len(self._rows))
        for r, x in enumerate(self._rows):
            vals = [x["name"], x["pack"] or "", str(x["stock"]), fmt_expiry(x["exp"]) if x["exp"] else "-",
                    f"{x['ptr']:.2f}" if x["ptr"] else "-", x["offer"]]
            for c, v in enumerate(vals):
                it = QTableWidgetItem(v)
                if c in (2, 4):
                    it.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
                if x["stock"] <= 0:
                    it.setForeground(QColor(MUTED))
                if c == 5 and v:
                    it.setForeground(QColor(GREEN)); f = it.font(); f.setBold(True); it.setFont(f)
                self.pop.setItem(r, c, it)
        if not self._rows:
            self.pop.hide(); return
        self.pop.setFixedHeight(min(len(self._rows), 8) * 28 + 28)
        self.pop.move(self.mapToGlobal(QPoint(0, self.height() + 2)))
        self.pop.selectRow(0)
        self.pop.show()

    def _choose(self, row):
        if 0 <= row < len(self._rows):
            x = self._rows[row]
            self.pop.hide()
            self.clear()
            self.picked.emit(x)

    def keyPressEvent(self, e):
        if self.pop.isVisible():
            k = e.key()
            cur = self.pop.currentRow()
            if k == Qt.Key_Down:
                self.pop.selectRow(min(cur + 1, self.pop.rowCount() - 1)); return
            if k == Qt.Key_Up:
                self.pop.selectRow(max(cur - 1, 0)); return
            if k in (Qt.Key_Return, Qt.Key_Enter, Qt.Key_Tab):
                self._choose(max(cur, 0)); return
            if k == Qt.Key_Escape:
                self.pop.hide(); return
        super().keyPressEvent(e)

    def focusOutEvent(self, e):
        if not self.pop.underMouse():
            self.pop.hide()
        super().focusOutEvent(e)


class Page(QWidget):
    """Base for every screen. `refresh()` is called whenever it is shown."""

    def __init__(self, conn, main=None):
        super().__init__()
        self.setObjectName("page")
        self.conn, self.main = conn, main

    def refresh(self):
        pass

    def title_bar(self, title, subtitle=""):
        box = QVBoxLayout()
        box.addWidget(label(title, "h1"))
        if subtitle:
            box.addWidget(label(subtitle, "muted"))
        return box


def apply_theme(app):
    """Always light and identical on every PC, whatever Windows' dark/light setting is."""
    from PySide6.QtGui import QPalette
    app.setStyle("Fusion")
    pal = QPalette()
    for role, col in ((QPalette.Window, "#f3f6f5"), (QPalette.WindowText, INK), (QPalette.Base, "#ffffff"), (QPalette.AlternateBase, "#fafcfb"),
                      (QPalette.Text, INK), (QPalette.Button, "#ffffff"), (QPalette.ButtonText, INK), (QPalette.ToolTipBase, "#ffffff"),
                      (QPalette.ToolTipText, INK), (QPalette.Highlight, GREEN), (QPalette.HighlightedText, "#ffffff"),
                      (QPalette.PlaceholderText, "#8fa09a"), (QPalette.Link, GREEN)):
        pal.setColor(role, QColor(col))
    for role in (QPalette.Text, QPalette.WindowText, QPalette.ButtonText):
        pal.setColor(QPalette.Disabled, role, QColor("#9aa8a3"))
    app.setPalette(pal)
    app.setStyleSheet(QSS)
