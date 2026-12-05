"""Purchase entry (F3) and returns (F5)."""
from PySide6.QtCore import QDate, Qt, QTimer
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QButtonGroup, QCheckBox, QComboBox, QDoubleSpinBox, QGridLayout, QHBoxLayout, QLabel, QLineEdit, QPushButton,
    QRadioButton, QSpinBox, QVBoxLayout,
)

from .. import masters, orders, trading
from ..core import BusinessError, fmt_expiry, is_interstate, parse_expiry
from .common import (
    AMBER, GREEN, RED, BatchPicker, ItemSearch, fill_editable, wire_grid, Page, PartyCombo, ask, card, date_edit, fill, guard, info, label, make_table, money,
    qdate_to_iso, warn,
)


def _banner():
    b = QLabel(""); b.setTextFormat(Qt.RichText)
    b.setStyleSheet(f"background:#fff4d6; border:1px solid {AMBER}; border-radius:8px; padding:8px 12px;")
    b.hide()
    return b


def _spin(maxv=999999, dec=0):
    s = QDoubleSpinBox() if dec else QSpinBox()
    s.setRange(0, maxv); s.setButtonSymbols(s.ButtonSymbols.NoButtons)
    if dec:
        s.setDecimals(dec)
    return s


class PurchasePage(Page):
    def __init__(self, conn, main=None):
        super().__init__(conn, main)
        self.lines, self.cur = [], None
        self.editing = None
        self.from_po = None
        root = QVBoxLayout(self); root.setContentsMargins(32, 26, 32, 24); root.setSpacing(14)
        root.addLayout(self.title_bar("Purchase entry", "Enter the supplier's bill. Stock is added batch-wise.  In the list: double-click any value to change it · Backspace removes a line · / goes to the medicine box."))
        self.banner = _banner(); root.addWidget(self.banner)
        self.banner.linkActivated.connect(lambda _: self.stop_editing())
        top = QHBoxLayout()
        self.supplier = PartyCombo(conn, "S"); self.supplier.setMinimumWidth(320)
        self.bill_no = QLineEdit(); self.bill_no.setPlaceholderText("Supplier bill no")
        self.date = date_edit()
        self.bill_total = _spin(99999999, 2)
        for t, w in (("Supplier", self.supplier), ("Supplier bill no", self.bill_no), ("Bill date", self.date), ("Bill total as printed (optional)", self.bill_total)):
            col = QVBoxLayout(); col.setSpacing(2); col.addWidget(label(t, "muted")); col.addWidget(w); top.addLayout(col, 4 if t in ('Customer', 'Supplier') else 1)
        self.imp_btn = QPushButton("⇪ Import bill from Excel / CSV…"); self.imp_btn.setToolTip("Load all lines of a supplier bill from a file")
        self.imp_btn.clicked.connect(self.import_file)
        top.addWidget(self.imp_btn, 0, Qt.AlignBottom)
        root.addWidget(card(top))

        g = QGridLayout(); g.setHorizontalSpacing(8)
        self.search = ItemSearch(conn, lambda: qdate_to_iso(self.date.date())); self.search.setMinimumWidth(300)
        self.batch = QLineEdit(); self.batch.setPlaceholderText("Batch")
        self.exp = QLineEdit(); self.exp.setPlaceholderText("MM/YY"); self.exp.setMaxLength(7)
        self.qty, self.free = _spin(), _spin()
        self.rate, self.mrp, self.ptr, self.disc = _spin(999999, 2), _spin(999999, 2), _spin(999999, 2), _spin(100, 2)
        self.gst = QComboBox(); self.gst.addItems(["0", "5", "12", "18", "28"]); self.gst.setCurrentText("12")
        self.add_btn = QPushButton("Add  ↵"); self.add_btn.setObjectName("primary")
        cols = [("Medicine", self.search), ("Batch", self.batch), ("Expiry", self.exp), ("Qty", self.qty), ("Free", self.free),
                ("Purchase rate", self.rate), ("MRP", self.mrp), ("Sale rate (PTR)", self.ptr), ("Disc %", self.disc), ("GST %", self.gst), ("", self.add_btn)]
        for i, (h, w) in enumerate(cols):
            g.addWidget(label(h, "muted"), 0, i); g.addWidget(w, 1, i)
        g.setColumnStretch(0, 3)
        root.addWidget(card(g))
        self.hint = QLabel(""); root.addWidget(self.hint)

        self.table = make_table(["#", "Medicine", "Batch", "Exp", "Qty", "Free", "Rate", "MRP", "PTR", "Disc %", "GST %", "Amount"],
                                [36, 280, 90, 60, 60, 60, 80, 80, 80, 60, 60, 100], stretch=1)
        root.addWidget(self.table, 1)
        bot = QHBoxLayout()
        self.edit_btn = QPushButton("Change line")
        self.del_btn = QPushButton("Remove line"); self.del_btn.setObjectName("danger")
        bot.addWidget(self.edit_btn); bot.addWidget(self.del_btn)
        self.td, self.cd, self.freight = _spin(100, 2), _spin(100, 2), _spin(999999, 2)
        for w in (self.td, self.cd, self.freight):
            w.setMaximumWidth(86); w.valueChanged.connect(lambda _: self.render())
        for t, w in (("Trade disc %", self.td), ("Cash disc %", self.cd), ("Freight ₹", self.freight)):
            col = QVBoxLayout(); col.setSpacing(0); col.addWidget(label(t, "muted")); col.addWidget(w); bot.addLayout(col)
        bot.addStretch(1)
        self.totals = QLabel(""); bot.addWidget(self.totals)
        self.save_btn = QPushButton("Save purchase  (F10)"); self.save_btn.setObjectName("primary")
        bot.addWidget(self.save_btn); root.addLayout(bot)

        self.search.picked.connect(self.pick)
        self.disc.lineEdit().returnPressed.connect(self.add_line)
        self.add_btn.clicked.connect(self.add_line)
        self.del_btn.clicked.connect(self.remove)
        self.edit_btn.clicked.connect(self.edit_line)
        wire_grid(self.table, {2, 3, 4, 5, 6, 7, 8, 9, 10}, self.cell_edited, self.remove, self.jump_to_search, edit_col=4)
        self.save_btn.clicked.connect(self.save)
        self.rate.valueChanged.connect(self.show_margin); self.ptr.valueChanged.connect(self.show_margin)
        for k in ("F10", "Ctrl+S"):
            QShortcut(QKeySequence(k), self, activated=self.save)
        for a, b in ((self.batch, self.exp), (self.exp, self.qty)):
            a.returnPressed.connect(lambda b=b: b.setFocus())
        for a, b in ((self.qty, self.free), (self.free, self.rate), (self.rate, self.mrp), (self.mrp, self.ptr), (self.ptr, self.disc)):
            a.lineEdit().returnPressed.connect(lambda b=b: (b.setFocus(), b.selectAll()))

    def refresh(self):
        self.supplier.reload(); self.search.setFocus()

    def interstate(self):
        pid = self.supplier.party_id()
        if not pid:
            return False
        return is_interstate(masters.get_company(self.conn)["state_code"], masters.get_party(self.conn, pid)["state_code"])

    def pick(self, x):
        self.cur = x
        self.gst.setCurrentText(f"{x['gst_rate']:g}")
        it = masters.get_item(self.conn, x["id"])
        last = trading.last_purchase_rate(self.conn, x["id"])
        self.mrp.setValue(it["mrp"] or 0); self.ptr.setValue(it["sale_rate"] or 0); self.rate.setValue(last or 0)
        self.hint.setText(f"<b>{x['name']}</b>  ·  last purchase rate {('₹ %.2f' % last) if last else 'none yet'}  ·  stock {x['stock']}")
        self.batch.setFocus()
        QTimer.singleShot(0, self.existing_batches)

    def existing_batches(self):
        """Show the batches already in stock; pick one to refill it, or choose New batch."""
        if not self.cur:
            return
        rows = trading.available_batches(self.conn, self.cur["id"], include_empty=True, include_expired=True)
        if not rows:
            return
        dlg = BatchPicker(self, f"{self.cur['name']} – existing batches", rows, allow_new=True)
        if dlg.exec() and dlg.chosen is not None:
            b = rows[dlg.chosen]
            self.batch.setText(b["batch_no"]); self.exp.setText(fmt_expiry(b["expiry"]))
            self.mrp.setValue(b["mrp"] or 0)
            if b["sale_rate"]:
                self.ptr.setValue(b["sale_rate"])
            self.qty.setFocus()
        else:
            self.batch.setFocus()

    def show_margin(self):
        if self.cur and self.rate.value() > 0 and self.ptr.value() > 0:
            m = (self.ptr.value() - self.rate.value()) / self.ptr.value() * 100
            col = RED if m < 0 else (AMBER if m < 5 else GREEN)
            self.hint.setText(self.hint.text().split("  ·  margin")[0] + f"  ·  <span style='color:{col}'>margin {m:.1f}%</span>")

    def import_file(self):
        from .purchase_import import PurchaseImportDialog
        if self.editing:
            info(self, "Finish or cancel the bill you are editing first."); return
        dlg = PurchaseImportDialog(self, self.conn, self.supplier.party_id(), self.bill_no.text(), qdate_to_iso(self.date.date()))
        if not dlg.exec() or not dlg.result_lines:
            return
        if self.lines and not ask(self, f"This bill already has {len(self.lines)} line(s).\n\nAdd the {len(dlg.result_lines)} imported line(s) to them?", "Add to this bill", "Add", "Replace them"):
            self.lines = []
        self.supplier.reload(); self.supplier.set_party(dlg.supplier.party_id())
        self.bill_no.setText(dlg.bill_no.text().strip()); self.date.setDate(dlg.date.date())
        self.lines += dlg.result_lines
        if dlg.result_cd:
            self.cd.setValue(dlg.result_cd)
        self.render()
        if self.main:
            self.main.toast(f"Imported {len(dlg.result_lines)} lines – check the total, then Save (F10)")

    def add_line(self):
        if not self.cur:
            warn(self, "Type a medicine name and pick it from the list first."); self.search.setFocus(); return
        try:
            exp = parse_expiry(self.exp.text())
        except BusinessError as e:
            warn(self, str(e)); self.exp.setFocus(); return
        if not self.batch.text().strip():
            warn(self, "Enter the batch number."); self.batch.setFocus(); return
        if self.qty.value() <= 0 or self.rate.value() <= 0:
            warn(self, "Enter quantity and purchase rate."); return
        self.lines.append(dict(item_id=self.cur["id"], name=self.cur["name"], batch_no=self.batch.text().strip().upper(), expiry=exp,
                               qty=self.qty.value(), free_qty=self.free.value(), rate=self.rate.value(), mrp=self.mrp.value(),
                               sale_rate=self.ptr.value(), disc_pct=self.disc.value(), gst_rate=float(self.gst.currentText())))
        self.cur = None
        for w in (self.batch, self.exp):
            w.clear()
        for w in (self.qty, self.free, self.rate, self.mrp, self.ptr, self.disc):
            w.setValue(0)
        self.render(); self.search.setFocus()

    def remove(self):
        r = self.table.currentRow()
        if 0 <= r < len(self.lines):
            del self.lines[r]; self.render()
            if self.lines:
                self.table.setCurrentCell(min(r, len(self.lines) - 1), 0)
            self.search.setFocus()
        else:
            info(self, "Click the line you want to remove first.")

    def jump_to_search(self):
        self.search.setFocus(); self.search.selectAll()

    def cell_edited(self, row, col, text):
        """A value was changed directly in the list."""
        if not (0 <= row < len(self.lines)):
            return
        l = self.lines[row]
        t = text.strip().replace(",", "")
        try:
            if col == 2:
                if not t:
                    raise ValueError("Batch cannot be empty.")
                l["batch_no"] = t.upper()
            elif col == 3:
                l["expiry"] = parse_expiry(t)
            elif col in (4, 5):
                v = int(float(t or 0))
                if v < 0 or (col == 4 and v <= 0):
                    raise ValueError("Quantity must be a whole number above zero." if col == 4 else "Free must be zero or more.")
                l["qty" if col == 4 else "free_qty"] = v
            elif col in (6, 7, 8, 9):
                v = float(t or 0)
                if v < 0 or (col == 6 and v <= 0) or (col == 9 and v > 100):
                    raise ValueError("Purchase rate must be above zero." if col == 6 else "Discount must be between 0 and 100." if col == 9 else "Enter a number.")
                l[{6: "rate", 7: "mrp", 8: "sale_rate", 9: "disc_pct"}[col]] = v
            elif col == 10:
                v = float(t)
                if v not in (0, 5, 12, 18, 28):
                    raise ValueError("GST must be 0, 5, 12, 18 or 28.")
                l["gst_rate"] = v
        except (ValueError, BusinessError) as e:
            msg = str(e)
            warn(self, msg if not msg.startswith("could not") and not msg.startswith("invalid literal") else "Enter a number.")
        QTimer.singleShot(0, lambda: (self.render(), self.table.setCurrentCell(row, col)))

    def edit_line(self):
        r = self.table.currentRow()
        if not (0 <= r < len(self.lines)):
            info(self, "Click the line you want to change first (or double-click it)."); return
        l = self.lines.pop(r); self.render()
        it = masters.get_item(self.conn, l["item_id"])
        self.cur = dict(it, stock=0)
        self.search.setText(l["name"])
        self.batch.setText(l["batch_no"]); self.exp.setText(fmt_expiry(l["expiry"]))
        self.qty.setValue(l["qty"]); self.free.setValue(l["free_qty"]); self.rate.setValue(l["rate"]); self.mrp.setValue(l["mrp"])
        self.ptr.setValue(l["sale_rate"]); self.disc.setValue(l["disc_pct"]); self.gst.setCurrentText(f"{l['gst_rate']:g}")
        self.hint.setText(f"<span style='color:{AMBER}'>Changing <b>{l['name']}</b> – edit the numbers and press Add (↵).</span>")
        self.qty.setFocus(); self.qty.selectAll()

    def load_bill(self, bill_id):
        b = trading.get_purchase(self.conn, bill_id)
        if b["status"] != "ACTIVE" or b.get("historical"):
            warn(self, "This purchase cannot be edited."); return
        self.editing = bill_id
        self.supplier.reload(); self.supplier.set_party(b["supplier_id"])
        self.td.blockSignals(True); self.cd.blockSignals(True); self.freight.blockSignals(True)
        self.td.setValue(b.get("td_pct") or 0); self.cd.setValue(b.get("cd_pct") or 0); self.freight.setValue(b.get("freight") or 0)
        self.td.blockSignals(False); self.cd.blockSignals(False); self.freight.blockSignals(False)
        self.bill_no.setText(b["bill_no"]); self.date.setDate(QDate.fromString(b["date"], "yyyy-MM-dd")); self.bill_total.setValue(0)
        self.lines = [dict(item_id=l["item_id"], name=l["item"], batch_no=l["batch_no"], expiry=l["expiry"], qty=l["qty"], free_qty=l["free_qty"],
                           rate=l["rate"], mrp=l["mrp"], sale_rate=l["sale_rate"] or 0, disc_pct=l["disc_pct"], gst_rate=l["gst_rate"]) for l in b["lines"]]
        self.banner.setText(f"✎ <b>Editing purchase {b['entry_no']}</b> (supplier bill {b['bill_no']}) – change, add or remove medicines, then Save. "
                            f"&nbsp; <a href='#'>Cancel editing</a>")
        self.banner.show()
        self.save_btn.setText("Save changes  (F10)")
        self.render()

    def load_order(self, order_id):
        """Receive goods against a purchase order: supplier is filled in, ordered items are listed for reference."""
        o = orders.get_order(self.conn, order_id)
        if o["status"] != "OPEN":
            warn(self, "This purchase order is already received or cancelled."); return
        self.stop_editing()
        self.supplier.reload(); self.supplier.set_party(o["party_id"])
        self.from_po = order_id
        items = "; ".join(f"{l['item']} × {l['qty']}" + (f" (+{l['free_qty']} free)" if l["free_qty"] else "") + f" @ {l['rate']:.2f}" for l in o["lines"])
        self.banner.setText(f"📄 <b>Receiving against {o['doc_no']}</b> – ordered: {items}.<br>Enter the supplier's bill and each batch received, then Save. "
                            f"The order closes once saved. &nbsp; <a href='#'>Cancel</a>")
        self.banner.show()

    def stop_editing(self):
        self.editing = None; self.from_po = None; self.banner.hide(); self.save_btn.setText("Save purchase  (F10)")
        self.lines = []; self.bill_no.clear(); self.bill_total.setValue(0); self.search.clear(); self._reset_adj(); self.render()

    def _reset_adj(self):
        for w in (self.td, self.cd, self.freight):
            w.blockSignals(True); w.setValue(0); w.blockSignals(False)

    def render(self):
        rows = []
        for i, l in enumerate(self.lines, 1):
            amt = trading.preview_totals([l], self.interstate(), self.td.value())["total"]
            rows.append([i, l["name"], l["batch_no"], fmt_expiry(l["expiry"]), l["qty"], l["free_qty"] or "", f"{l['rate']:.2f}", f"{l['mrp']:.2f}",
                         f"{l['sale_rate']:.2f}", f"{l['disc_pct']:g}" if l["disc_pct"] else "", f"{l['gst_rate']:g}", money(amt)])
        fill_editable(self.table, rows, numeric_cols=(0, 4, 5, 6, 7, 8, 9, 10, 11), editable={2, 3, 4, 5, 6, 7, 8, 9, 10})
        if self.lines:
            t = trading.preview_totals(self.lines, self.interstate(), self.td.value(), self.cd.value(), self.freight.value())
            diff = ""
            if self.bill_total.value():
                d = round(self.bill_total.value() - float(t["total"]), 2)
                diff = (f" &nbsp; <span style='color:{GREEN}'>✓ matches supplier bill</span>" if abs(d) <= 1
                        else f" &nbsp; <span style='color:{RED}'>differs from supplier bill by ₹ {abs(d):.2f}</span>")
            self.totals.setText(f"Taxable {money(t['taxable'])} &nbsp; GST {money(t['cgst'] + t['sgst'] + t['igst'])} &nbsp; "
                                f"<span style='font-size:20px'><b>₹ {money(t['total'])}</b></span>{diff}")
        else:
            self.totals.setText("")

    def save(self):
        sid = self.supplier.party_id()
        if not sid:
            warn(self, "Choose the supplier."); return
        if not self.lines:
            warn(self, "Add at least one medicine."); return
        t = trading.preview_totals(self.lines, self.interstate(), self.td.value(), self.cd.value(), self.freight.value())
        if self.bill_total.value() and abs(self.bill_total.value() - float(t["total"])) > 1:
            if not ask(self, f"Your total ₹ {money(t['total'])} differs from the supplier's bill ₹ {self.bill_total.value():,.2f}.\n\nSave anyway?", "Totals differ", "Save anyway", "Go back"):
                return
        if self.editing:
            ok, bid = guard(self, trading.edit_purchase, self.conn, self.editing, sid, self.bill_no.text(), qdate_to_iso(self.date.date()), self.lines,
                             "", self.td.value(), self.cd.value(), self.freight.value())
        else:
            ok, bid = guard(self, trading.create_purchase, self.conn, sid, self.bill_no.text(), qdate_to_iso(self.date.date()), self.lines,
                            "", None, None, self.td.value(), self.cd.value(), self.freight.value())
            if ok and self.from_po:
                orders.close_order(self.conn, self.from_po, trading.get_purchase(self.conn, bid)["entry_no"])
                self.stop_editing()
        if ok:
            if self.main:
                self.main.toast(f"Purchase {'updated' if self.editing else 'saved'}  ·  ₹ {money(t['total'])}")
            if self.editing:
                self.stop_editing()
            self.lines = []; self.bill_no.clear(); self.bill_total.setValue(0); self._reset_adj(); self.render(); self.search.setFocus()


class ReturnsPage(Page):
    def __init__(self, conn, main=None):
        super().__init__(conn, main)
        self.lines, self.cur = [], None
        self.editing = None
        root = QVBoxLayout(self); root.setContentsMargins(32, 26, 32, 24); root.setSpacing(14)
        root.addLayout(self.title_bar("Returns", "Customer returns to us (credit note) or our returns to a supplier (debit note)."))
        self.banner = _banner(); root.addWidget(self.banner)
        self.banner.linkActivated.connect(lambda _: self.stop_editing())
        top = QHBoxLayout()
        self.kind = QComboBox(); self.kind.addItem("Customer return (sales return)", "SR"); self.kind.addItem("Return to supplier (purchase return)", "PR")
        self.party = PartyCombo(conn, "C"); self.party.setMinimumWidth(300)
        self.date = date_edit(); self.reason = QLineEdit(); self.reason.setPlaceholderText("Reason (expired, damaged, wrong supply…)")
        self.restock = QCheckBox("Put back in stock"); self.restock.setChecked(True)
        for t, w in (("Type", self.kind), ("Party", self.party), ("Date", self.date), ("Reason", self.reason)):
            col = QVBoxLayout(); col.setSpacing(2); col.addWidget(label(t, "muted")); col.addWidget(w); top.addLayout(col, 4 if t in ('Customer', 'Supplier') else 1)
        top.addWidget(self.restock); root.addWidget(card(top))
        g = QGridLayout()
        self.search = ItemSearch(conn, lambda: qdate_to_iso(self.date.date())); self.search.setMinimumWidth(300)
        self.batch = QComboBox(); self.batch.setMinimumWidth(240)
        self.qty = _spin(); self.mrp = _spin(999999, 2); self.rate = _spin(999999, 2); self.disc = _spin(100, 2)
        self.add_btn = QPushButton("Add  ↵"); self.add_btn.setObjectName("primary")
        for i, (h, w) in enumerate([("Medicine", self.search), ("Batch (Enter = all batches)", self.batch), ("Qty", self.qty), ("MRP", self.mrp), ("Rate", self.rate), ("Disc %", self.disc), ("", self.add_btn)]):
            g.addWidget(label(h, "muted"), 0, i); g.addWidget(w, 1, i)
        g.setColumnStretch(0, 3); root.addWidget(card(g))
        self.table = make_table(["#", "Medicine", "Batch", "Qty", "MRP", "Rate", "Disc %", "GST %", "Amount"], [36, 280, 100, 60, 80, 80, 60, 60, 100], stretch=1)
        root.addWidget(self.table, 1)
        bot = QHBoxLayout(); self.edit_btn = QPushButton("Change line"); self.del_btn = QPushButton("Remove line  (Del)"); self.del_btn.setObjectName("danger")
        self.totals = QLabel(""); self.save_btn = QPushButton("Save return"); self.save_btn.setObjectName("primary")
        bot.addWidget(self.edit_btn); bot.addWidget(self.del_btn); bot.addStretch(1); bot.addWidget(self.totals); bot.addWidget(self.save_btn); root.addLayout(bot)
        self.kind.currentIndexChanged.connect(self.kind_changed)
        self.search.picked.connect(self.pick); self.add_btn.clicked.connect(self.add_line)
        self.batch.activated.connect(self.batch_changed)
        self.del_btn.clicked.connect(self.remove); self.save_btn.clicked.connect(self.save)
        self.edit_btn.clicked.connect(self.edit_line)
        wire_grid(self.table, {3, 4, 5, 6}, self.cell_edited, self.remove, self.jump_to_search, edit_col=3)

    def refresh(self):
        self.party.reload()

    def kind_changed(self):
        self.party.ptype = "C" if self.kind.currentData() == "SR" else "S"
        self.party.reload(); self.restock.setVisible(self.kind.currentData() == "SR")
        self.lines = []; self.render()

    def pick(self, x):
        self.cur = x
        self.batch.clear()
        for b in trading.available_batches(self.conn, x["id"], include_empty=True, include_expired=True):
            self.batch.addItem(f"{b['batch_no']}  ·  exp {fmt_expiry(b['expiry'])}  ·  qty {b['qty']}  ·  MRP {b['mrp'] or 0:g}", b)
        if self.batch.count() == 0:
            warn(self, "This medicine has no batches yet."); return
        self.batch_changed()
        QTimer.singleShot(0, self.choose_batch)

    def choose_batch(self):
        if not self.cur or not self.batch.count():
            return
        rows = [self.batch.itemData(i) for i in range(self.batch.count())]
        dlg = BatchPicker(self, f"{self.cur['name']} – choose batch", rows)
        if dlg.exec() and dlg.chosen is not None:
            self.batch.setCurrentIndex(dlg.chosen)
        self.batch_changed()
        self.qty.setFocus()

    def batch_changed(self, *_):
        b = self.batch.currentData()
        if b:
            self.rate.setValue((b["sale_rate"] if self.kind.currentData() == "SR" else b["pur_rate"]) or 0)
            self.mrp.setValue(b["mrp"] or 0)

    def add_line(self):
        if not self.cur or not self.batch.currentData():
            warn(self, "Pick a medicine and batch first."); return
        if self.qty.value() <= 0:
            warn(self, "Enter the quantity."); return
        self.lines.append(dict(item_id=self.cur["id"], name=self.cur["name"], batch_id=self.batch.currentData()["id"],
                               batch_no=self.batch.currentData()["batch_no"], qty=self.qty.value(), rate=self.rate.value(),
                               disc_pct=self.disc.value(), gst_rate=self.cur["gst_rate"], mrp=self.mrp.value()))
        self.cur = None; self.batch.clear(); self.qty.setValue(0); self.mrp.setValue(0); self.rate.setValue(0); self.disc.setValue(0)
        self.render(); self.search.setFocus()

    def remove(self):
        r = self.table.currentRow()
        if 0 <= r < len(self.lines):
            del self.lines[r]; self.render()
            if self.lines:
                self.table.setCurrentCell(min(r, len(self.lines) - 1), 0)
            self.search.setFocus()
        else:
            info(self, "Click the line you want to remove first.")

    def jump_to_search(self):
        self.search.setFocus(); self.search.selectAll()

    def cell_edited(self, row, col, text):
        if not (0 <= row < len(self.lines)):
            return
        l = self.lines[row]
        t = text.strip().replace(",", "")
        try:
            v = float(t or 0)
            if v < 0 or (col == 3 and int(v) <= 0) or (col == 6 and v > 100):
                raise ValueError
            l[{3: "qty", 4: "mrp", 5: "rate", 6: "disc_pct"}[col]] = int(v) if col == 3 else v
        except ValueError:
            warn(self, "Quantity must be a whole number above zero." if col == 3 else "Discount must be between 0 and 100." if col == 6 else "Enter a number.")
        QTimer.singleShot(0, lambda: (self.render(), self.table.setCurrentCell(row, col)))

    def edit_line(self):
        r = self.table.currentRow()
        if not (0 <= r < len(self.lines)):
            info(self, "Click the line you want to change first (or double-click it)."); return
        l = self.lines.pop(r); self.render()
        self.search.setText(l["name"])
        self.pick(dict(masters.get_item(self.conn, l["item_id"]), stock=0))
        for k in range(self.batch.count()):
            if self.batch.itemData(k)["id"] == l["batch_id"]:
                self.batch.setCurrentIndex(k)
        self.qty.setValue(l["qty"]); self.mrp.setValue(l.get("mrp") or 0); self.rate.setValue(l["rate"]); self.disc.setValue(l["disc_pct"])
        self.qty.setFocus(); self.qty.selectAll()

    def load_return(self, return_id):
        r = trading.get_return(self.conn, return_id)
        if r["status"] != "ACTIVE" or r.get("historical"):
            warn(self, "This return cannot be edited."); return
        self.editing = return_id
        self.kind.blockSignals(True); self.kind.setCurrentIndex(self.kind.findData(r["kind"])); self.kind.blockSignals(False)
        self.kind.setEnabled(False)
        self.party.ptype = "C" if r["kind"] == "SR" else "S"
        self.party.reload(); self.party.set_party(r["party_id"]); self.restock.setVisible(r["kind"] == "SR")
        self.restock.setChecked(bool(r["restock"])); self.reason.setText(r["reason"] or "")
        self.date.setDate(QDate.fromString(r["date"], "yyyy-MM-dd"))
        self.lines = [dict(item_id=l["item_id"], name=l["item"], batch_id=l["batch_id"], batch_no=l["batch_no"], qty=l["qty"], rate=l["rate"],
                           disc_pct=l["disc_pct"], gst_rate=l["gst_rate"], mrp=l.get("mrp") or 0) for l in r["lines"]]
        self.banner.setText(f"✎ <b>Editing return {r['doc_no']}</b> – change, add or remove medicines, then Save. &nbsp; <a href='#'>Cancel editing</a>")
        self.banner.show()
        self.save_btn.setText("Save changes")
        self.render()

    def stop_editing(self):
        self.editing = None; self.banner.hide(); self.kind.setEnabled(True); self.save_btn.setText("Save return")
        self.lines = []; self.reason.clear(); self.search.clear(); self.render()

    def _inter(self):
        pid = self.party.party_id()
        return bool(pid) and is_interstate(masters.get_company(self.conn)["state_code"], masters.get_party(self.conn, pid)["state_code"])

    def render(self):
        rows = [[i, l["name"], l["batch_no"], l["qty"], f"{(l.get('mrp') or 0):.2f}", f"{l['rate']:.2f}", f"{l['disc_pct']:g}" if l["disc_pct"] else "", f"{l['gst_rate']:g}",
                 money(trading.preview_totals([l], self._inter())["total"])] for i, l in enumerate(self.lines, 1)]
        fill_editable(self.table, rows, numeric_cols=(0, 3, 4, 5, 6, 7, 8), editable={3, 4, 5, 6})
        self.totals.setText(f"<span style='font-size:20px'><b>₹ {money(trading.preview_totals(self.lines, self._inter())['total'])}</b></span>" if self.lines else "")

    def save(self):
        pid = self.party.party_id()
        if not pid:
            warn(self, "Choose the party."); return
        if not self.lines:
            warn(self, "Add at least one medicine."); return
        if self.editing:
            ok, rid = guard(self, trading.edit_return, self.conn, self.editing, pid, qdate_to_iso(self.date.date()), self.lines,
                            self.reason.text(), self.restock.isChecked())
        else:
            ok, rid = guard(self, trading.create_return, self.conn, self.kind.currentData(), pid, qdate_to_iso(self.date.date()), self.lines,
                            self.reason.text(), self.restock.isChecked())
        if ok:
            if self.main:
                self.main.toast("Return updated" if self.editing else "Return saved")
            if self.editing:
                self.stop_editing()
            self.lines = []; self.reason.clear(); self.render()
