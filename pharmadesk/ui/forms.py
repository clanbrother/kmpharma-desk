"""A tiny form builder used by masters and stock dialogs."""
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox, QFormLayout, QLineEdit, QPlainTextEdit, QSpinBox,
    QVBoxLayout,
)

from ..core import BusinessError
from .common import warn


class FormDialog(QDialog):
    """fields: (key, label, kind, extra). kind: text | multiline | num | int | combo | check. combo extra = [(label, value)]"""

    def __init__(self, parent, title, fields, values=None, save=None, width=460):
        super().__init__(parent)
        self.setWindowTitle(title); self.setMinimumWidth(width)
        self.fields, self.save_fn, self.w = fields, save, {}
        lay = QVBoxLayout(self); form = QFormLayout(); form.setVerticalSpacing(8); lay.addLayout(form)
        values = values or {}
        for key, lab, kind, extra in fields:
            if kind == "text":
                w = QLineEdit(str(values.get(key) or ""))
            elif kind == "multiline":
                w = QPlainTextEdit(str(values.get(key) or "")); w.setFixedHeight(64)
            elif kind == "num":
                w = QDoubleSpinBox(); w.setRange(0, 99999999); w.setDecimals(2); w.setValue(float(values.get(key) or 0)); w.setButtonSymbols(w.ButtonSymbols.NoButtons)
            elif kind == "int":
                w = QSpinBox(); w.setRange(0, 99999999); w.setValue(int(values.get(key) or 0)); w.setButtonSymbols(w.ButtonSymbols.NoButtons)
            elif kind == "combo":
                w = QComboBox()
                for l, v in extra:
                    w.addItem(l, v)
                i = w.findData(values.get(key))
                w.setCurrentIndex(max(i, 0))
            else:
                w = QCheckBox(); w.setChecked(bool(values.get(key, True)))
            self.w[key] = w
            form.addRow(lab, w)
        bb = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        bb.button(QDialogButtonBox.Save).setObjectName("primary")
        bb.accepted.connect(self.try_save); bb.rejected.connect(self.reject)
        lay.addWidget(bb)
        self.result_value = None

    def values(self):
        out = {}
        for key, _l, kind, _e in self.fields:
            w = self.w[key]
            out[key] = (w.text().strip() if kind == "text" else w.toPlainText().strip() if kind == "multiline" else w.value() if kind in ("num", "int")
                        else w.currentData() if kind == "combo" else w.isChecked())
        return out

    def try_save(self):
        try:
            self.result_value = self.save_fn(self.values()) if self.save_fn else self.values()
            self.accept()
        except (BusinessError, ValueError) as e:
            warn(self, str(e))
