"""Shared look, helpers and the item pop-up search used on every entry screen."""
import os
import sys

from PySide6.QtCore import QDate, QEvent, QObject, QPoint, QRect, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFont, QIcon, QKeySequence, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (
    QAbstractItemView, QCalendarWidget, QComboBox, QCompleter, QDateEdit, QDialog, QFrame, QHBoxLayout, QHeaderView, QLabel,
    QLineEdit, QListWidget, QListWidgetItem, QStyledItemDelegate, QStyle, QToolButton, QMessageBox, QPushButton, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
)

from .. import masters, trading
from ..core import BusinessError, fmt_expiry, indian, month_end_iso, today_iso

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


def reveal_file(path):
    """Show a file in its folder (selected) so it can be dragged into an email."""
    try:
        if sys.platform.startswith("win"):
            os.system(f'explorer /select,"{path}"')
        elif sys.platform == "darwin":
            os.system(f'open -R "{path}"')
        else:
            os.system(f'xdg-open "{os.path.dirname(str(path))}" >/dev/null 2>&1 &')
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


def fill_editable(table, rows, numeric_cols=(), editable=()):
    """Like fill(), but only the columns in `editable` can be edited in place (double-click or F2)."""
    cur = table.currentRow()
    table.blockSignals(True)
    try:
        fill(table, rows, numeric_cols)
        for r in range(table.rowCount()):
            for c in range(table.columnCount()):
                it = table.item(r, c)
                if it is None:
                    continue
                if c in editable:
                    it.setToolTip("Double-click to change")
                else:
                    it.setFlags(it.flags() & ~Qt.ItemIsEditable)
    finally:
        table.blockSignals(False)
    if 0 <= cur < table.rowCount():
        table.setCurrentCell(cur, 0)


class _GridKeys(QObject):
    """Keys on a bill's line list: Backspace/Delete removes the line, '/' jumps to the medicine box, Enter edits the quantity."""

    def __init__(self, table, remove, jump, edit):
        super().__init__(table)
        self.table, self.remove, self.jump, self.edit = table, remove, jump, edit

    def eventFilter(self, obj, e):
        if obj is self.table and e.type() == QEvent.KeyPress and self.table.state() != QAbstractItemView.EditingState:
            k = e.key()
            if k in (Qt.Key_Backspace, Qt.Key_Delete):
                self.remove(); return True
            if k == Qt.Key_Slash:
                self.jump(); return True
            if k in (Qt.Key_Return, Qt.Key_Enter) and self.edit:
                self.edit(); return True
        return False


def wire_grid(table, editable_cols, on_edit, remove, jump, edit_col=None):
    """Make a bill's line list editable in place. on_edit(row, col, text) is called when a cell is changed."""
    table.setEditTriggers(QAbstractItemView.DoubleClicked | QAbstractItemView.EditKeyPressed)
    table.itemChanged.connect(lambda it: on_edit(it.row(), it.column(), it.text()) if it.column() in editable_cols else None)

    def edit():
        r = table.currentRow()
        if r >= 0 and edit_col is not None:
            table.setCurrentCell(r, edit_col); table.editItem(table.item(r, edit_col))
    table._grid_keys = _GridKeys(table, remove, jump, edit if edit_col is not None else None)
    table.installEventFilter(table._grid_keys)


def qdate_to_iso(qd: QDate) -> str:
    return qd.toString("yyyy-MM-dd")


def calendar_icon(color=GREEN) -> QIcon:
    pm = QPixmap(48, 48); pm.fill(Qt.transparent)
    p = QPainter(pm); p.setRenderHint(QPainter.Antialiasing)
    pen = QPen(QColor(color)); pen.setWidth(4); p.setPen(pen)
    p.drawRoundedRect(QRect(6, 10, 36, 32), 5, 5)
    p.drawLine(6, 21, 42, 21)
    p.drawLine(15, 5, 15, 15); p.drawLine(33, 5, 33, 15)
    p.setBrush(QColor(color))
    for x in (13, 22, 31):
        for y in (27, 35):
            p.drawRect(x, y, 4, 3)
    p.end()
    return QIcon(pm)


class DateField(QDateEdit):
    """dd/mm/yyyy field with a calendar icon at the right; click the icon (or press F4) to pick from a calendar."""

    def __init__(self):
        super().__init__()
        self.setCalendarPopup(False)
        self.setButtonSymbols(QDateEdit.NoButtons)
        self.setDisplayFormat("dd/MM/yyyy")
        self.setMinimumWidth(150)
        self.btn = QToolButton(self)
        self.btn.setIcon(calendar_icon()); self.btn.setIconSize(QSize(20, 20))
        self.btn.setCursor(Qt.PointingHandCursor); self.btn.setToolTip("Pick date  (F4)")
        self.btn.setStyleSheet("QToolButton { border: none; background: transparent; padding: 2px; }"
                               f"QToolButton:hover {{ background: {GREEN_SOFT}; border-radius: 6px; }}")
        self.btn.setFocusPolicy(Qt.NoFocus)
        self.btn.clicked.connect(self.open_calendar)
        self.lineEdit().setTextMargins(0, 0, 30, 0)
        self.cal = QCalendarWidget()
        self.cal.setWindowFlags(Qt.Popup)
        self.cal.setGridVisible(False)
        self.cal.setVerticalHeaderFormat(QCalendarWidget.NoVerticalHeader)
        self.cal.setFirstDayOfWeek(Qt.Monday)
        self.cal.clicked.connect(self._picked)
        self.cal.activated.connect(self._picked)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self.btn.setGeometry(self.width() - 34, 3, 30, self.height() - 6)

    def open_calendar(self):
        self.cal.setSelectedDate(self.date())
        self.cal.move(self.mapToGlobal(QPoint(0, self.height() + 2)))
        self.cal.show(); self.cal.setFocus()

    def _picked(self, d):
        self.setDate(d); self.cal.hide()

    def keyPressEvent(self, e):
        if e.key() == Qt.Key_F4:
            self.open_calendar(); return
        super().keyPressEvent(e)


def date_edit(iso=None):
    d = DateField()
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
        cur = self.party_id()
        self.clear()
        self.addItem("", None)
        for p in masters.list_parties(self.conn, self.ptype):
            self.addItem(masters.party_label(p), p["id"])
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


class _ItemDelegate(QStyledItemDelegate):
    """Two-line card per medicine: name + offer chip on top; pack/company, stock, expiry and rate below."""
    H = 54

    def sizeHint(self, option, index):
        return QSize(option.rect.width(), self.H)

    def paint(self, p, option, index):
        x = index.data(Qt.UserRole)
        p.save(); p.setRenderHint(QPainter.Antialiasing)
        r = option.rect
        sel = bool(option.state & QStyle.State_Selected)
        p.fillRect(r, QColor(GREEN_SOFT) if sel else QColor("white"))
        if sel:
            p.fillRect(QRect(r.x(), r.y(), 4, r.height()), QColor(GREEN))
        p.setPen(QColor(LINE)); p.drawLine(r.x(), r.bottom(), r.right(), r.bottom())
        out = x["stock"] <= 0
        f = QFont(option.font); f.setPointSizeF(10.5); f.setBold(True); p.setFont(f)
        p.setPen(QColor(MUTED if out else INK))
        right = r.right() - 14
        # offer chip
        if x["offer"]:
            chip = x["offer"]; fm = p.fontMetrics(); cw = fm.horizontalAdvance(chip) + 18
            cr = QRect(right - cw, r.y() + 8, cw, 22)
            p.setBrush(QColor(GREEN)); p.setPen(Qt.NoPen); p.drawRoundedRect(cr, 11, 11)
            p.setPen(QColor("white")); p.drawText(cr, Qt.AlignCenter, chip)
            right = cr.left() - 10
        p.setPen(QColor(MUTED if out else INK)); p.setFont(f)
        p.drawText(QRect(r.x() + 16, r.y() + 6, right - r.x() - 16, 24), Qt.AlignVCenter | Qt.AlignLeft,
                   p.fontMetrics().elidedText(x["name"], Qt.ElideRight, right - r.x() - 16))
        f2 = QFont(option.font); f2.setPointSizeF(9); p.setFont(f2)
        bits = []
        if x.get("pack"): bits.append(x["pack"])
        if x.get("mfr"): bits.append(x["mfr"])
        left = "   ·   ".join(bits)
        p.setPen(QColor(MUTED)); p.drawText(QRect(r.x() + 16, r.y() + 30, 260, 20), Qt.AlignVCenter, left)
        stock = f"Stock {x['stock']}" if x["stock"] > 0 else "Out of stock"
        p.setPen(QColor(RED if out else GREEN)); f3 = QFont(f2); f3.setBold(True); p.setFont(f3)
        p.drawText(QRect(r.x() + 280, r.y() + 30, 110, 20), Qt.AlignVCenter, stock)
        p.setFont(f2); p.setPen(QColor(MUTED))
        exp = f"Exp {fmt_expiry(x['exp'])}" if x["exp"] else ""
        p.drawText(QRect(r.x() + 395, r.y() + 30, 100, 20), Qt.AlignVCenter, exp)
        rate = f"PTR ₹{x['ptr']:.2f}" if x["ptr"] else ""
        p.drawText(QRect(r.x() + 490, r.y() + 30, r.right() - r.x() - 504, 20), Qt.AlignVCenter | Qt.AlignRight, rate)
        p.restore()


class ItemSearch(QLineEdit):
    """Type letters -> a pop-up list of every medicine containing them, with stock, expiry, rate and offer.
    Up/Down to move, Enter to pick, Esc to close."""
    picked = Signal(dict)

    def __init__(self, conn, date_getter, parent=None, placeholder="Type medicine name (e.g. DOL)…"):
        super().__init__(parent)
        self.conn, self.date_getter = conn, date_getter
        self.setPlaceholderText(placeholder)
        self.pop = QListWidget(self)
        self.pop.setWindowFlags(Qt.ToolTip)
        self.pop.setFocusPolicy(Qt.NoFocus)
        self.pop.setItemDelegate(_ItemDelegate(self.pop))
        self.pop.setVerticalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        self.pop.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.pop.setStyleSheet(f"QListWidget {{ background: white; border: 2px solid {GREEN}; border-radius: 10px; outline: 0; }}"
                               "QListWidget::item { border: none; }")
        self.pop.itemClicked.connect(lambda it: self._choose(self.pop.row(it)))
        self.pop.hide()
        self._rows = []
        self._sel = 0
        self.textEdited.connect(self._search)
        self.returnPressed.connect(self._enter_fallback)

    def _search(self, text):
        if not text.strip():
            self._rows = []; self.pop.hide(); return
        self._sel = 0
        self._rows = trading.search_items(self.conn, text, self.date_getter())
        self.pop.clear()
        for x in self._rows:
            it = QListWidgetItem(); it.setData(Qt.UserRole, x); it.setSizeHint(QSize(100, _ItemDelegate.H))
            self.pop.addItem(it)
        if not self._rows:
            self.pop.hide(); return
        w = max(self.width(), 640)
        n = min(len(self._rows), 7)
        self.pop.setFixedSize(w, n * _ItemDelegate.H + 6)
        self.pop.move(self.mapToGlobal(QPoint(0, self.height() + 4)))
        self.pop.setCurrentRow(0)
        self.pop.show()

    def _choose(self, row):
        if 0 <= row < len(self._rows):
            x = self._rows[row]
            self._rows = []
            self.pop.hide()
            self.clear()
            self.picked.emit(x)

    def _enter_fallback(self):
        """Enter always picks the highlighted (or first) medicine, even if the list window lost focus."""
        if self._rows and self.text().strip():
            self._choose(self._sel)

    def keyPressEvent(self, e):
        k = e.key()
        if self._rows and self.text().strip():
            n = len(self._rows)
            if k == Qt.Key_Down:
                self._sel = min(self._sel + 1, n - 1); self.pop.setCurrentRow(self._sel)
                if not self.pop.isVisible():
                    self._search(self.text()) if False else self.pop.show()
                return
            if k == Qt.Key_Up:
                self._sel = max(self._sel - 1, 0); self.pop.setCurrentRow(self._sel); return
            if k in (Qt.Key_Return, Qt.Key_Enter, Qt.Key_Tab):
                self._choose(self._sel); return
            if k == Qt.Key_Escape:
                self.pop.hide(); return
        super().keyPressEvent(e)

    def event(self, e):
        # Tab is normally eaten by focus handling; let it pick the medicine too
        if e.type() == e.Type.KeyPress and e.key() == Qt.Key_Tab and self._rows and self.text().strip():
            self._choose(self._sel); return True
        return super().event(e)

    def focusOutEvent(self, e):
        if not self.pop.underMouse():
            self.pop.hide()
        super().focusOutEvent(e)


class BatchPicker(QDialog):
    """Large list of every batch of a medicine – ↑ ↓ and Enter to choose. `rows` are batch dicts (qty already adjusted)."""

    def __init__(self, parent, title, rows, allow_new=False):
        super().__init__(parent)
        self.rows, self.chosen, self.new = rows, None, False
        self.setWindowTitle("Choose batch"); self.resize(900, 460)
        v = QVBoxLayout(self); v.setContentsMargins(20, 16, 20, 16); v.setSpacing(8)
        v.addWidget(label(title, "h1"))
        v.addWidget(label("Nearest expiry is first. ↑ ↓ to move, Enter to choose, Esc to cancel.", "muted"))
        self.t = make_table(["Batch", "Expiry", "Stock", "MRP", "PTR (sale)", "Cost"], [180, 100, 100, 110, 110, 110], stretch=0)
        today = today_iso()
        cols = {}
        for i, b in enumerate(rows):
            if b["expiry"] < today:
                cols[i] = QColor(RED)
            elif b["expiry"] <= month_end_iso(*_plus_months(today, 3)):
                cols[i] = QColor(AMBER)
        fill(self.t, [[b["batch_no"], fmt_expiry(b["expiry"]), b["qty"], f"{b['mrp'] or 0:.2f}", f"{b['sale_rate'] or 0:.2f}", f"{b['pur_rate'] or 0:.2f}"] for b in rows],
             numeric_cols=(2, 3, 4, 5), colors=cols)
        self.t.setStyleSheet("QTableWidget { font-size: 15px; } QTableWidget::item { padding: 6px; }")
        self.t.verticalHeader().setDefaultSectionSize(42)
        v.addWidget(self.t, 1)
        b = QHBoxLayout()
        if allow_new:
            nb = QPushButton("New batch (not in this list)"); nb.clicked.connect(self._new); b.addWidget(nb)
        b.addStretch(1)
        c = QPushButton("Cancel"); c.clicked.connect(self.reject)
        ok = QPushButton("Choose  ↵"); ok.setObjectName("primary"); ok.clicked.connect(self._ok); b.addWidget(c); b.addWidget(ok)
        v.addLayout(b)
        self.t.cellDoubleClicked.connect(lambda *_: self._ok())
        if rows:
            self.t.selectRow(0)
        self.t.setFocus()

    def keyPressEvent(self, e):
        if e.key() in (Qt.Key_Return, Qt.Key_Enter):
            self._ok(); return
        super().keyPressEvent(e)

    def _ok(self):
        r = self.t.currentRow()
        if 0 <= r < len(self.rows):
            self.chosen = r; self.accept()

    def _new(self):
        self.new = True; self.accept()


def _plus_months(iso, n):
    y, m = int(iso[:4]), int(iso[5:7]) + n
    return y + (m - 1) // 12, (m - 1) % 12 + 1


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
