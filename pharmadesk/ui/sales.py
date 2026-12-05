"""Sales billing screen (F2)."""
from PySide6.QtCore import QDate, Qt, QTimer
from PySide6.QtGui import QColor, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDoubleSpinBox, QGridLayout, QHBoxLayout, QLabel, QLineEdit, QPushButton, QSpinBox,
    QVBoxLayout,
)

from .. import accounts, invoice_pdf, mailer, masters, orders, trading
from ..core import BusinessError, calc_line, eff_disc, fmt_expiry, is_interstate, today_iso
from .common import (
    AMBER, GREEN, MUTED, RED, BatchPicker, ItemSearch, fill_editable, wire_grid, Page, PartyCombo, ask, card, date_edit, fill, guard, info, label,
    make_table, money, open_file, qdate_to_iso, reveal_file, warn,
)


class SalesPage(Page):
    def __init__(self, conn, main=None):
        super().__init__(conn, main)
        self.lines = []
        self.cur_item = None
        self.free_touched = False
        self.cust = None
        self.overdue_days = 0
        self.editing = None      # invoice id while editing a saved bill
        self.from_order = None   # order / challan / pro-forma being billed
        self.credit = {}         # batch_id -> qty held by the bill being edited

        root = QVBoxLayout(self); root.setContentsMargins(32, 26, 32, 24); root.setSpacing(14)
        root.addLayout(self.title_bar("New sale", "Type the first letters of a medicine, press Enter, enter the quantity.  In the list: double-click Qty / Rate / Disc to change · Backspace removes a line · / goes to the medicine box."))

        self.banner = QLabel(""); self.banner.setTextFormat(Qt.RichText); self.banner.hide()
        self.banner.setStyleSheet(f"background:#fff4d6; border:1px solid {AMBER}; border-radius:8px; padding:8px 12px;")
        root.addWidget(self.banner)
        self.banner.linkActivated.connect(lambda _: self.stop_editing())
        top = QHBoxLayout()
        self.customer = PartyCombo(conn, "C"); self.customer.setMinimumWidth(320)
        self.date = date_edit()
        self.salesman = QComboBox()
        self.paymode = QComboBox(); self.paymode.addItems(["Credit", "Cash", "UPI", "Card"])
        self.give_free = QCheckBox("Give free scheme on this bill"); self.give_free.setChecked(True)
        for t, w in (("Customer", self.customer), ("Date", self.date), ("Salesman", self.salesman), ("Payment", self.paymode)):
            col = QVBoxLayout(); col.setSpacing(2); col.addWidget(label(t, "muted")); col.addWidget(w); top.addLayout(col, 4 if t in ('Customer', 'Supplier') else 1)
        root.addWidget(card(top))
        self.cust_info = QLabel(""); root.addWidget(self.cust_info); self.cust_info.setMinimumHeight(0)

        # entry row
        ent = QGridLayout(); ent.setHorizontalSpacing(8)
        self.search = ItemSearch(conn, lambda: qdate_to_iso(self.date.date())); self.search.setMinimumWidth(340)
        self.batch = QComboBox(); self.batch.setMinimumWidth(190)
        self.qty = QSpinBox(); self.qty.setRange(0, 999999); self.qty.setButtonSymbols(QSpinBox.NoButtons)
        self.free = QSpinBox(); self.free.setRange(0, 999999); self.free.setButtonSymbols(QSpinBox.NoButtons)
        self.mrp = QDoubleSpinBox(); self.mrp.setRange(0, 999999); self.mrp.setDecimals(2); self.mrp.setButtonSymbols(QDoubleSpinBox.NoButtons)
        self.rate = QDoubleSpinBox(); self.rate.setRange(0, 999999); self.rate.setDecimals(2); self.rate.setButtonSymbols(QDoubleSpinBox.NoButtons)
        self.disc = QDoubleSpinBox(); self.disc.setRange(0, 100); self.disc.setDecimals(2); self.disc.setButtonSymbols(QDoubleSpinBox.NoButtons)
        self.add_btn = QPushButton("Add  ↵"); self.add_btn.setObjectName("primary")
        heads = ["Medicine", "Batch (press Enter to see all)", "Qty", "Free", "MRP", "Rate (PTR)", "Disc %", ""]
        ws = [self.search, self.batch, self.qty, self.free, self.mrp, self.rate, self.disc, self.add_btn]
        for i, (h, w) in enumerate(zip(heads, ws)):
            ent.addWidget(label(h, "muted"), 0, i); ent.addWidget(w, 1, i)
        ent.setColumnStretch(0, 3); ent.setColumnStretch(1, 2)
        root.addWidget(card(ent))
        self.item_info = QLabel("Tip: type the first 2–3 letters of a medicine, use ↑ ↓ and Enter to pick."); self.item_info.setObjectName("muted"); root.addWidget(self.item_info)

        self.table = make_table(["#", "Medicine", "Batch", "Exp", "Qty", "Free", "MRP", "Rate", "Disc %", "GST %", "Amount"],
                                [44, 280, 110, 80, 70, 70, 90, 90, 70, 70, 120], stretch=1)
        root.addWidget(self.table, 1)

        bot = QHBoxLayout(); bot2 = QHBoxLayout()
        self.edit_btn = QPushButton("Change line")
        self.del_btn = QPushButton("Remove line"); self.del_btn.setObjectName("danger")
        self.del_btn.setToolTip("Delete key")
        self.clear_btn = QPushButton("Clear bill")
        self.give_free.setText("Free scheme")
        self.td = QDoubleSpinBox(); self.cd = QDoubleSpinBox(); self.freight = QDoubleSpinBox(); self.tcs = QDoubleSpinBox()
        for w, mx in ((self.td, 100), (self.cd, 100), (self.freight, 999999), (self.tcs, 10)):
            w.setRange(0, mx); w.setDecimals(2); w.setButtonSymbols(QDoubleSpinBox.NoButtons); w.setMaximumWidth(86)
            w.valueChanged.connect(lambda _: self.render())
        bot.addWidget(self.edit_btn); bot.addWidget(self.del_btn); bot.addWidget(self.clear_btn); bot.addSpacing(12); bot.addWidget(self.give_free); bot.addStretch(1)
        for t, w in (("Trade disc %", self.td), ("Cash disc %", self.cd), ("Freight ₹", self.freight), ("TCS %", self.tcs)):
            col = QVBoxLayout(); col.setSpacing(0); col.addWidget(label(t, "muted")); col.addWidget(w); bot.addLayout(col)
        self.totals = QLabel(""); self.totals.setTextFormat(Qt.RichText)
        bot2.addStretch(1); bot2.addWidget(self.totals)
        self.save_btn = QPushButton("Save  (F10)"); self.save_btn.setObjectName("primary")
        self.print_btn = QPushButton("Save && Print")
        bot2.addWidget(self.print_btn); bot2.addWidget(self.save_btn)
        root.addLayout(bot); root.addLayout(bot2)

        self.search.picked.connect(self.pick_item)
        self.batch.currentIndexChanged.connect(self.batch_changed)
        self.batch.activated.connect(self.batch_chosen)
        QShortcut(QKeySequence("F4"), self.batch, activated=self.choose_batch) if False else None
        self.qty.valueChanged.connect(self.qty_changed)
        self.free.valueChanged.connect(lambda v: None)
        self.free.lineEdit().textEdited.connect(lambda _: setattr(self, "free_touched", True))
        self.qty.lineEdit().returnPressed.connect(lambda: self.free.setFocus() or self.free.selectAll())
        self.free.lineEdit().returnPressed.connect(lambda: self.mrp.setFocus() or self.mrp.selectAll())
        self.mrp.lineEdit().returnPressed.connect(lambda: self.rate.setFocus() or self.rate.selectAll())
        self.rate.lineEdit().returnPressed.connect(lambda: self.disc.setFocus() or self.disc.selectAll())
        self.disc.lineEdit().returnPressed.connect(self.add_line)
        self.add_btn.clicked.connect(self.add_line)
        self.del_btn.clicked.connect(self.remove_line)
        self.edit_btn.clicked.connect(self.edit_line)
        self.table.cellDoubleClicked.connect(self.cell_double)
        wire_grid(self.table, {4, 5, 6, 7, 8}, self.cell_edited, self.remove_line, self.jump_to_search, edit_col=4)
        self.clear_btn.clicked.connect(self.clear)
        self.save_btn.clicked.connect(lambda: self.save(False))
        self.print_btn.clicked.connect(lambda: self.save(True))
        self.customer.currentIndexChanged.connect(self.customer_changed)
        self.customer.lineEdit().editingFinished.connect(self.customer_changed)
        self.give_free.toggled.connect(lambda _: self.recalc_free())
        self.date.dateChanged.connect(lambda _: self.customer_changed())
        for k in ("F10", "Ctrl+S"):
            QShortcut(QKeySequence(k), self, activated=lambda: self.save(False))

    # ------------------------------------------------------------ helpers
    def refresh(self):
        self.customer.reload()
        self.salesman.clear(); self.salesman.addItem("", None)
        for s in masters.list_salesmen(self.conn):
            self.salesman.addItem(s["name"], s["id"])
        self.customer_changed()
        self.search.setFocus()

    def interstate(self):
        if not self.cust:
            return False
        return is_interstate(masters.get_company(self.conn)["state_code"], self.cust["state_code"])

    def customer_changed(self, *_):
        pid = self.customer.party_id()
        if not pid:
            self.cust = None; self.cust_info.setText(""); return
        if self.cust and self.cust["id"] == pid:
            return
        self.cust = masters.get_party(self.conn, pid)
        if self.cust.get("salesman_id"):
            i = self.salesman.findData(self.cust["salesman_id"])
            if i >= 0:
                self.salesman.setCurrentIndex(i)
        self.give_free.setChecked(bool(self.cust["give_free"]))
        if not self.editing:
            self.cd.blockSignals(True); self.cd.setValue(float(self.cust.get("cd_percent") or 0)); self.cd.blockSignals(False)
        self.overdue_days = 0
        if self.cust.get("stop_days"):
            pend = accounts.pending_bills(self.conn, pid)
            self.overdue_days = max([b["age_days"] for b in pend], default=0)
        bal = accounts.party_balance(self.conn, pid)
        lim = self.cust["credit_limit"] or 0
        txt = f"Outstanding <b>₹ {money(bal)}</b>"
        if lim:
            txt += f" &nbsp;·&nbsp; Credit limit ₹ {money(lim)}"
        if self.cust.get("stop_days") and self.overdue_days > self.cust["stop_days"]:
            txt += f" &nbsp;·&nbsp; <span style='color:{RED}'><b>Oldest bill {self.overdue_days} days old (stop limit {self.cust['stop_days']})</b></span>"
        if not self.cust["give_free"]:
            txt += " &nbsp;·&nbsp; <span style='color:%s'><b>No free scheme for this customer</b></span>" % AMBER
        if lim and bal > lim:
            txt = f"<span style='color:{RED}'>{txt} &nbsp; ⚠ over limit</span>"
        self.cust_info.setText(txt)
        self.update_totals()

    def batches(self, item_id, on):
        """Saleable batches; while editing a saved bill its own quantities count as available again."""
        out = []
        for b in trading.available_batches(self.conn, item_id, on, include_empty=bool(self.credit)):
            b["qty"] += self.credit.get(b["id"], 0)
            if b["qty"] > 0:
                out.append(b)
        return out

    def pick_item(self, x, popup=True):
        self.cur_item = x
        today = qdate_to_iso(self.date.date())
        bs = self.batches(x["id"], today)
        self.batch.blockSignals(True); self.batch.clear()
        for b in bs:
            b["qty"] -= self.reserved(b["id"])
            self.batch.addItem(f"{b['batch_no']}  ·  exp {fmt_expiry(b['expiry'])}  ·  qty {b['qty']}  ·  MRP {b['mrp'] or 0:g}", b)
        self.batch.blockSignals(False)
        offer = f"  ·  offer <b style='color:{GREEN}'>{x['offer']}</b>" if x["offer"] else ""
        if not bs:
            self.item_info.setText(f"<span style='color:{RED}'><b>{x['name']}</b> – no saleable stock (nothing in stock or all expired)</span>")
            self.cur_item = None; self.search.setFocus(); return
        self.item_info.setText(f"<b>{x['name']}</b> {x['pack'] or ''}  ·  stock {x['stock']}{offer}  ·  GST {x['gst_rate']:g}%")
        self.free_touched = False
        self.batch_changed()
        self.qty.setValue(0); self.free.setValue(0)
        # ask for the batch: open the list (nearest expiry is pre-selected, Enter accepts it)
        self.batch.setFocus()
        if popup:
            QTimer.singleShot(0, self.choose_batch)

    def choose_batch(self):
        """Big table of every batch of the medicine."""
        if not self.cur_item or not self.batch.count():
            return
        rows = [self.batch.itemData(i) for i in range(self.batch.count())]
        dlg = BatchPicker(self, f"{self.cur_item['name']} – choose batch", rows)
        if dlg.exec() and dlg.chosen is not None:
            self.batch.setCurrentIndex(dlg.chosen)
            self.batch_chosen()
        else:
            self.batch.setFocus()

    def batch_chosen(self, *_):
        self.qty.setFocus(); self.qty.selectAll()

    def batch_changed(self, *_):
        b = self.batch.currentData()
        if b:
            self.rate.setValue(b["sale_rate"] or (self.cur_item or {}).get("item_ptr") or 0)
            self.mrp.setValue(b["mrp"] or 0)

    def qty_changed(self, q):
        if not self.free_touched:
            self.recalc_free()

    def recalc_free(self):
        if not self.cur_item:
            return
        f = 0
        if self.give_free.isChecked():
            sb, sf = trading.best_scheme(self.conn, self.cur_item["id"], qdate_to_iso(self.date.date()))
            f = trading.scheme_free(sb, sf, self.qty.value())
        self.free.blockSignals(True); self.free.setValue(f); self.free.blockSignals(False)

    def reserved(self, batch_id):
        return sum(l["qty"] + l["free"] for l in self.lines if l["batch_id"] == batch_id)

    def add_line(self):
        if not self.cur_item:
            warn(self, "Type a medicine name and pick it from the list first."); self.search.setFocus(); return
        qty, free = self.qty.value(), self.free.value()
        if qty <= 0:
            warn(self, "Enter the quantity."); self.qty.setFocus(); return
        if self.rate.value() <= 0 and not ask(self, "Rate is zero. Add this line anyway?"):
            self.rate.setFocus(); return
        today = qdate_to_iso(self.date.date())
        chosen = self.batch.currentData()
        batches = self.batches(self.cur_item["id"], today)
        order = [b for b in batches if b["id"] == chosen["id"]] + [b for b in batches if b["id"] != chosen["id"]]
        paid_left, free_left, new = qty, free, []
        for b in order:
            room = b["qty"] - self.reserved(b["id"])
            if room <= 0:
                continue
            tp = min(paid_left, room); tf = min(free_left, room - tp)
            if tp + tf:
                new.append((b, tp, tf)); paid_left -= tp; free_left -= tf
            if paid_left == 0 and free_left == 0:
                break
        if paid_left or free_left:
            warn(self, f"Only {qty + free - paid_left - free_left} available across batches of {self.cur_item['name']}. Reduce the quantity.")
            return
        for b, tp, tf in new:
            gst = self.cur_item["gst_rate"]
            c = calc_line(tp, self.rate.value(), self.disc.value(), gst, self.interstate())
            self.lines.append(dict(item_id=self.cur_item["id"], name=self.cur_item["name"], batch_id=b["id"], batch_no=b["batch_no"],
                                   expiry=b["expiry"], qty=tp, free=tf, rate=self.rate.value(),
                                   mrp=(self.mrp.value() if b["id"] == chosen["id"] and self.mrp.value() > 0 else b["mrp"]), disc=self.disc.value(),
                                   gst=gst, amount=float(c["amount"])))
        if len(new) > 1:
            self.item_info.setText(f"<span style='color:{AMBER}'>Quantity was split across {len(new)} batches (nearest expiry first).</span>")
        self.cur_item = None; self.batch.clear(); self.qty.setValue(0); self.free.setValue(0); self.mrp.setValue(0); self.rate.setValue(0); self.disc.setValue(0)
        self.render(); self.search.setFocus()

    def remove_line(self):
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
        """A number was changed directly in the list."""
        if not (0 <= row < len(self.lines)):
            return
        l = self.lines[row]
        key = {4: "qty", 5: "free", 6: "mrp", 7: "rate", 8: "disc"}[col]
        t = text.strip().replace(",", "")
        try:
            v = float(t) if t else 0.0
            if v < 0:
                raise ValueError
            if key in ("qty", "free"):
                v = int(v)
            if key == "qty" and v <= 0:
                raise ValueError
            if key == "disc" and v > 100:
                raise ValueError
        except ValueError:
            warn(self, {"qty": "Quantity must be a whole number above zero.", "free": "Free must be a whole number.", "disc": "Discount must be between 0 and 100."}.get(key, "Enter a number."))
            QTimer.singleShot(0, self.render); return
        if key in ("qty", "free"):
            other = l["free"] if key == "qty" else l["qty"]
            room = (self.conn.execute("SELECT qty FROM batches WHERE id=?", (l["batch_id"],)).fetchone()["qty"] + self.credit.get(l["batch_id"], 0)
                    - (self.reserved(l["batch_id"]) - l["qty"] - l["free"]))
            if v + other > room:
                warn(self, f"Only {room} in stock in batch {l['batch_no']}. Use the Batch column to pick another batch, or reduce the quantity.")
                QTimer.singleShot(0, self.render); return
        l[key] = v
        QTimer.singleShot(0, lambda: (self.render(), self.table.setCurrentCell(row, col)))

    def cell_double(self, row, col):
        """Double-click on the batch / expiry cell: pick another batch from the big list."""
        if col not in (2, 3) or not (0 <= row < len(self.lines)):
            return
        l = self.lines[row]
        today = qdate_to_iso(self.date.date())
        rows = []
        for b in self.batches(l["item_id"], today):
            b = dict(b); b["qty"] = b["qty"] - self.reserved(b["id"]) + (l["qty"] + l["free"] if b["id"] == l["batch_id"] else 0)
            rows.append(b)
        if not rows:
            return
        dlg = BatchPicker(self, f"{l['name']} – choose batch", rows)
        if not dlg.exec() or dlg.chosen is None:
            return
        b = rows[dlg.chosen]
        if b["qty"] < l["qty"] + l["free"]:
            warn(self, f"Batch {b['batch_no']} has only {b['qty']} – reduce the quantity first, or add the rest as a new line."); return
        l.update(batch_id=b["id"], batch_no=b["batch_no"], expiry=b["expiry"], mrp=b["mrp"] or l.get("mrp") or 0)
        QTimer.singleShot(0, lambda: (self.render(), self.table.setCurrentCell(row, 2)))

    def edit_line(self):
        """Take the selected line back into the entry row so quantity, batch, rate or discount can be changed."""
        r = self.table.currentRow()
        if not (0 <= r < len(self.lines)):
            info(self, "Click the line you want to change first (or double-click it)."); return
        l = self.lines.pop(r); self.render()
        today = qdate_to_iso(self.date.date())
        x = next((i for i in trading.search_items(self.conn, l["name"], today) if i["id"] == l["item_id"]), None)
        if x is None:
            it = masters.get_item(self.conn, l["item_id"])
            x = dict(it, stock=0, offer="")
        self.search.setText(l["name"])
        self.pick_item(x, popup=False)
        i = -1
        for k in range(self.batch.count()):
            if self.batch.itemData(k)["id"] == l["batch_id"]:
                i = k
        if i >= 0:
            self.batch.setCurrentIndex(i)
        self.free_touched = True
        self.qty.setValue(l["qty"]); self.free.setValue(l["free"]); self.mrp.setValue(l.get("mrp") or 0); self.rate.setValue(l["rate"]); self.disc.setValue(l["disc"])
        self.item_info.setText(f"<span style='color:{AMBER}'>Changing <b>{l['name']}</b> – edit the numbers and press Add (↵). It goes back into the bill.</span>")
        self.qty.setFocus(); self.qty.selectAll()

    # ------------------------------------------------------ editing a saved bill
    def load_invoice(self, inv_id):
        inv = trading.get_invoice(self.conn, inv_id)
        if inv["status"] != "ACTIVE" or inv.get("historical"):
            warn(self, "This bill cannot be edited."); return
        self.clear_entry()
        self.editing = inv_id
        self.credit = {}
        for l in inv["lines"]:
            self.credit[l["batch_id"]] = self.credit.get(l["batch_id"], 0) + l["qty"] + l["free_qty"]
        self.customer.reload(); self.customer.set_party(inv["customer_id"])
        self.cust = None; self.customer_changed()
        self.date.setDate(QDate.fromString(inv["date"], "yyyy-MM-dd"))
        i = self.salesman.findData(inv["salesman_id"]); self.salesman.setCurrentIndex(max(i, 0))
        self.paymode.setCurrentText({"CREDIT": "Credit", "CASH": "Cash", "UPI": "UPI", "CARD": "Card"}.get(inv["pay_mode"], "Credit"))
        self.lines = []
        for w in (self.td, self.cd, self.freight, self.tcs):
            w.blockSignals(True)
        self.td.setValue(inv.get("td_pct") or 0); self.cd.setValue(inv.get("cd_pct") or 0); self.freight.setValue(inv.get("freight") or 0); self.tcs.setValue(inv.get("tcs_pct") or 0)
        for w in (self.td, self.cd, self.freight, self.tcs):
            w.blockSignals(False)
        for l in inv["lines"]:
            c = calc_line(l["qty"], l["rate"], l["disc_pct"], l["gst_rate"], bool(inv["interstate"]))
            self.lines.append(dict(item_id=l["item_id"], name=l["item"], batch_id=l["batch_id"], batch_no=l["batch_no"], expiry=l["expiry"],
                                   qty=l["qty"], free=l["free_qty"], rate=l["rate"], mrp=l["mrp"], disc=l["disc_pct"], gst=l["gst_rate"],
                                   amount=float(c["amount"])))
        self.banner.setText(f"✎ <b>Editing bill {inv['inv_no']}</b> – change, add or remove medicines, then press Save. "
                            f"The bill keeps the same number. &nbsp; <a href='#'>Cancel editing</a>")
        self.banner.show()
        self.save_btn.setText("Save changes  (F10)"); self.print_btn.setText("Save changes && Print")
        self.render()

    def reset_adj(self):
        for w in (self.td, self.cd, self.freight, self.tcs):
            w.blockSignals(True); w.setValue(0); w.blockSignals(False)

    def load_order(self, order_id):
        """Bill a sales order, pro-forma or delivery challan."""
        o = orders.get_order(self.conn, order_id)
        if o["status"] != "OPEN":
            warn(self, "This document is already billed or cancelled."); return
        self.stop_editing()
        self.customer.reload(); self.customer.set_party(o["party_id"]); self.cust = None; self.customer_changed()
        today = qdate_to_iso(self.date.date())
        self.lines, self.credit, short = [], {}, []
        for l in o["lines"]:
            it = masters.get_item(self.conn, l["item_id"])
            if o["kind"] == "DC":
                self.credit[l["batch_id"]] = self.credit.get(l["batch_id"], 0) + l["qty"] + l["free_qty"]
                b = conn_b = self.conn.execute("SELECT * FROM batches WHERE id=?", (l["batch_id"],)).fetchone()
                parts = [(dict(b), l["qty"], l["free_qty"])]
            else:
                parts, pl, fl = [], l["qty"], l["free_qty"]
                for b in trading.available_batches(self.conn, l["item_id"], today):
                    if pl <= 0 and fl <= 0:
                        break
                    tp = min(pl, b["qty"]); tf = min(fl, b["qty"] - tp)
                    if tp + tf:
                        parts.append((b, tp, tf)); pl -= tp; fl -= tf
                if pl > 0 or fl > 0:
                    short.append(f"{it['name']}: short by {pl + fl}")
            for b, tp, tf in parts:
                c = calc_line(tp, l["rate"], l["disc_pct"], l["gst_rate"], self.interstate())
                self.lines.append(dict(item_id=l["item_id"], name=it["name"], batch_id=b["id"], batch_no=b["batch_no"], expiry=b["expiry"], qty=tp, free=tf,
                                       rate=l["rate"], mrp=b["mrp"], disc=l["disc_pct"], gst=l["gst_rate"], amount=float(c["amount"])))
        self.from_order = order_id
        self.banner.setText(f"📄 <b>Billing {orders.KINDS[o['kind']].lower()} {o['doc_no']}</b> – check the lines, then Save. The document closes once billed. &nbsp; <a href='#'>Cancel</a>"
                            + (f"<br><span style='color:{RED}'>Not enough stock: {'; '.join(short)}</span>" if short else ""))
        self.banner.show(); self.render()

    def clear_entry(self):
        self.cur_item = None; self.batch.clear(); self.search.clear()
        for w in (self.qty, self.free, self.rate, self.disc):
            w.setValue(0)

    def stop_editing(self):
        self.editing = None; self.from_order = None; self.credit = {}; self.banner.hide()
        self.save_btn.setText("Save  (F10)"); self.print_btn.setText("Save && Print")
        self.lines = []; self.clear_entry(); self.reset_adj(); self.render(); self.item_info.setText("")

    def line_amount(self, l):
        return float(calc_line(l["qty"], l["rate"], eff_disc(l["disc"], self.td.value()), l["gst"], self.interstate())["amount"])

    def render(self):
        rows = [[i + 1, l["name"], l["batch_no"], fmt_expiry(l["expiry"]), l["qty"], l["free"] or "", f"{(l['mrp'] or 0):.2f}", f"{l['rate']:.2f}",
                 f"{l['disc']:g}" if l["disc"] else "", f"{l['gst']:g}", f"{self.line_amount(l):.2f}"] for i, l in enumerate(self.lines)]
        fill_editable(self.table, rows, numeric_cols=(0, 4, 5, 6, 7, 8, 9, 10), editable={4, 5, 6, 7, 8})
        self.update_totals()

    def bill_t(self):
        return trading.preview_totals([dict(qty=l["qty"], rate=l["rate"], disc_pct=l["disc"], gst_rate=l["gst"]) for l in self.lines],
                                      self.interstate(), self.td.value(), self.cd.value(), self.freight.value(), self.tcs.value())

    def update_totals(self):
        if not self.lines:
            self.totals.setText(""); return
        t = self.bill_t()
        extra = (f" &nbsp; Cash disc −{money(t['cd_amt'])}" if t["cd_amt"] else "") + (f" &nbsp; Freight +{money(t['freight'])}" if t["freight"] else "") + (f" &nbsp; TCS +{money(t['tcs_amt'])}" if t["tcs_amt"] else "")
        self.totals.setText(f"Items {len(self.lines)} &nbsp; Taxable {money(t['taxable'])} &nbsp; GST {money(t['cgst'] + t['sgst'] + t['igst'])}{extra} &nbsp; "
                            f"<span style='font-size:20px'><b>₹ {money(t['total'])}</b></span>")

    def clear(self):
        self.lines = []; self.reset_adj(); self.render(); self.item_info.setText(""); self.search.setFocus()

    def offer_email(self, inv_id, inv):
        """After billing: if the customer has an email, offer to send the invoice PDF."""
        to = (inv.get("cust_email") or "").strip()
        if not to:
            return
        co = masters.get_company(self.conn).get("name") or "KM Pharma"
        subject, body = mailer.default_subject_body(inv, co)
        if mailer.is_configured(self.conn):
            if not ask(self, f"Email invoice {inv['inv_no']} to {to}?\n\nThe PDF will be attached automatically.", "Email invoice", "Send email", "Not now"):
                return
            ok, pdf = guard(self, invoice_pdf.invoice_pdf, self.conn, inv_id)
            if not ok:
                return
            ok, _ = guard(self, mailer.send_smtp, self.conn, to, subject, body, pdf)
            if ok and self.main:
                self.main.toast(f"Invoice emailed to {to}")
        else:
            if not ask(self, f"Open your email program to send invoice {inv['inv_no']} to {to}?\n\n"
                             "The invoice PDF will be shown in its folder – drag it into the email.\n"
                             "(To send with the PDF attached automatically, set up email once in Settings > Email.)",
                       "Email invoice", "Open email", "Not now"):
                return
            ok, pdf = guard(self, invoice_pdf.invoice_pdf, self.conn, inv_id)
            if not ok:
                return
            import webbrowser
            webbrowser.open(mailer.mailto_url(to, subject, body))
            reveal_file(pdf)

    def save(self, do_print):
        if not self.cust:
            warn(self, "Choose the customer first."); self.customer.setFocus(); return
        if not self.lines:
            warn(self, "Add at least one medicine."); self.search.setFocus(); return
        t = self.bill_t()
        if self.cust.get("stop_days") and self.overdue_days > self.cust["stop_days"] and not self.editing:
            if not ask(self, f"{self.cust['name']} has a bill {self.overdue_days} days old, beyond the stop limit of {self.cust['stop_days']} days.\n\n"
                             "Collect payment first, or bill anyway?", "Overdue customer", "Bill anyway", "Go back"):
                return
        mode = {"Credit": "CREDIT", "Cash": "CASH", "UPI": "UPI", "Card": "CARD"}[self.paymode.currentText()]
        if mode == "CREDIT" and not self.editing:
            cc = trading.credit_check(self.conn, self.cust["id"], float(t["total"]))
            if cc["exceeded"] and not ask(self, f"This bill takes {self.cust['name']} to ₹ {money(cc['after'])}, above the credit limit of ₹ {money(cc['limit'])}.\n\nSave anyway?",
                                          "Credit limit", "Save anyway", "Go back"):
                return
        lines = [dict(item_id=l["item_id"], batch_id=l["batch_id"], qty=l["qty"], free_qty=l["free"], rate=l["rate"], mrp=l["mrp"],
                      disc_pct=l["disc"], gst_rate=l["gst"]) for l in self.lines]
        if self.from_order:
            o = orders.get_order(self.conn, self.from_order)
            if o["kind"] == "DC":
                ok, inv_id = guard(self, orders.challan_to_sale, self.conn, self.from_order, self.cust["id"], qdate_to_iso(self.date.date()), lines,
                                   self.salesman.currentData(), mode, "", self.td.value(), self.cd.value(), self.freight.value(), self.tcs.value())
            else:
                ok, inv_id = guard(self, trading.create_sale, self.conn, self.cust["id"], qdate_to_iso(self.date.date()), lines,
                                   self.salesman.currentData(), mode, "", None, self.td.value(), self.cd.value(), self.freight.value(), self.tcs.value())
                if ok:
                    orders.close_order(self.conn, self.from_order, trading.get_invoice(self.conn, inv_id)["inv_no"])
        elif self.editing:
            ok, inv_id = guard(self, trading.edit_sale, self.conn, self.editing, self.cust["id"], qdate_to_iso(self.date.date()), lines,
                               self.salesman.currentData(), mode, "", self.td.value(), self.cd.value(), self.freight.value(), self.tcs.value())
        else:
            ok, inv_id = guard(self, trading.create_sale, self.conn, self.cust["id"], qdate_to_iso(self.date.date()), lines,
                               self.salesman.currentData(), mode, "", None, self.td.value(), self.cd.value(), self.freight.value(), self.tcs.value())
        if not ok:
            return
        was_edit = bool(self.editing)
        if was_edit or self.from_order:
            self.stop_editing()
        inv = trading.get_invoice(self.conn, inv_id)
        if self.main:
            self.main.toast(f"{'Updated' if was_edit else 'Saved'} {inv['inv_no']}  ·  ₹ {money(inv['total'])}")
        if do_print:
            ok, p = guard(self, invoice_pdf.invoice_pdf, self.conn, inv_id)
            if ok:
                open_file(p)
        self.offer_email(inv_id, inv)
        self.lines = []; self.cust = None; self.item_info.setText(""); self.customer.setCurrentIndex(0); self.reset_adj(); self.render()
        self.cust_info.setText(f"<span style='color:{GREEN}'>✓ Saved {inv['inv_no']} – ₹ {money(inv['total'])}. Ready for the next bill.</span>")
        self.search.setFocus()
