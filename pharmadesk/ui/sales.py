"""Sales billing screen (F2)."""
from PySide6.QtCore import QDate, Qt, QTimer
from PySide6.QtGui import QColor, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDoubleSpinBox, QGridLayout, QHBoxLayout, QLabel, QLineEdit, QPushButton, QSpinBox,
    QVBoxLayout,
)

from .. import accounts, invoice_pdf, mailer, masters, trading
from ..core import BusinessError, calc_line, fmt_expiry, is_interstate, today_iso
from .common import (
    AMBER, GREEN, MUTED, RED, ItemSearch, Page, PartyCombo, ask, card, date_edit, fill, guard, info, label,
    make_table, money, open_file, qdate_to_iso, reveal_file, warn,
)


class SalesPage(Page):
    def __init__(self, conn, main=None):
        super().__init__(conn, main)
        self.lines = []
        self.cur_item = None
        self.free_touched = False
        self.cust = None
        self.editing = None      # invoice id while editing a saved bill
        self.credit = {}         # batch_id -> qty held by the bill being edited

        root = QVBoxLayout(self); root.setContentsMargins(32, 26, 32, 24); root.setSpacing(14)
        root.addLayout(self.title_bar("New sale", "Type the first letters of a medicine, press Enter, enter the quantity."))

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
        self.rate = QDoubleSpinBox(); self.rate.setRange(0, 999999); self.rate.setDecimals(2); self.rate.setButtonSymbols(QDoubleSpinBox.NoButtons)
        self.disc = QDoubleSpinBox(); self.disc.setRange(0, 100); self.disc.setDecimals(2); self.disc.setButtonSymbols(QDoubleSpinBox.NoButtons)
        self.add_btn = QPushButton("Add  ↵"); self.add_btn.setObjectName("primary")
        heads = ["Medicine", "Batch no. (nearest expiry first)", "Qty", "Free", "Rate (PTR)", "Disc %", ""]
        ws = [self.search, self.batch, self.qty, self.free, self.rate, self.disc, self.add_btn]
        for i, (h, w) in enumerate(zip(heads, ws)):
            ent.addWidget(label(h, "muted"), 0, i); ent.addWidget(w, 1, i)
        ent.setColumnStretch(0, 3); ent.setColumnStretch(1, 2)
        root.addWidget(card(ent))
        self.item_info = QLabel("Tip: type the first 2–3 letters of a medicine, use ↑ ↓ and Enter to pick."); self.item_info.setObjectName("muted"); root.addWidget(self.item_info)

        self.table = make_table(["#", "Medicine", "Batch", "Exp", "Qty", "Free", "Rate", "Disc %", "GST %", "Amount"],
                                [44, 300, 110, 80, 80, 80, 100, 80, 80, 130], stretch=1)
        root.addWidget(self.table, 1)

        bot = QHBoxLayout()
        self.edit_btn = QPushButton("Change line")
        self.del_btn = QPushButton("Remove line  (Del)"); self.del_btn.setObjectName("danger")
        self.clear_btn = QPushButton("Clear bill")
        bot.addWidget(self.edit_btn); bot.addWidget(self.del_btn); bot.addWidget(self.clear_btn); bot.addWidget(self.give_free); bot.addStretch(1)
        self.totals = QLabel(""); self.totals.setTextFormat(Qt.RichText)
        bot.addWidget(self.totals)
        self.save_btn = QPushButton("Save  (F10)"); self.save_btn.setObjectName("primary")
        self.print_btn = QPushButton("Save && Print")
        bot.addWidget(self.print_btn); bot.addWidget(self.save_btn)
        root.addLayout(bot)

        self.search.picked.connect(self.pick_item)
        self.batch.currentIndexChanged.connect(self.batch_changed)
        self.batch.activated.connect(self.batch_chosen)
        self.qty.valueChanged.connect(self.qty_changed)
        self.free.valueChanged.connect(lambda v: None)
        self.free.lineEdit().textEdited.connect(lambda _: setattr(self, "free_touched", True))
        self.qty.lineEdit().returnPressed.connect(lambda: self.free.setFocus() or self.free.selectAll())
        self.free.lineEdit().returnPressed.connect(lambda: self.rate.setFocus() or self.rate.selectAll())
        self.rate.lineEdit().returnPressed.connect(lambda: self.disc.setFocus() or self.disc.selectAll())
        self.disc.lineEdit().returnPressed.connect(self.add_line)
        self.add_btn.clicked.connect(self.add_line)
        self.del_btn.clicked.connect(self.remove_line)
        self.edit_btn.clicked.connect(self.edit_line)
        self.table.cellDoubleClicked.connect(lambda *_: self.edit_line())
        self.clear_btn.clicked.connect(self.clear)
        self.save_btn.clicked.connect(lambda: self.save(False))
        self.print_btn.clicked.connect(lambda: self.save(True))
        self.customer.currentIndexChanged.connect(self.customer_changed)
        self.customer.lineEdit().editingFinished.connect(self.customer_changed)
        self.give_free.toggled.connect(lambda _: self.recalc_free())
        self.date.dateChanged.connect(lambda _: self.customer_changed())
        for k in ("F10", "Ctrl+S"):
            QShortcut(QKeySequence(k), self, activated=lambda: self.save(False))
        QShortcut(QKeySequence("Delete"), self.table, activated=self.remove_line)
        QShortcut(QKeySequence("Return"), self.table, activated=self.edit_line)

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
        bal = accounts.party_balance(self.conn, pid)
        lim = self.cust["credit_limit"] or 0
        txt = f"Outstanding <b>₹ {money(bal)}</b>"
        if lim:
            txt += f" &nbsp;·&nbsp; Credit limit ₹ {money(lim)}"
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
            QTimer.singleShot(0, self.batch.showPopup)

    def batch_chosen(self, *_):
        self.qty.setFocus(); self.qty.selectAll()

    def batch_changed(self, *_):
        b = self.batch.currentData()
        if b:
            self.rate.setValue(b["sale_rate"] or (self.cur_item or {}).get("item_ptr") or 0)

    def qty_changed(self, q):
        if not self.free_touched:
            self.recalc_free()

    def recalc_free(self):
        if not self.cur_item:
            return
        f = 0
        if self.give_free.isChecked():
            f = trading.scheme_free(self.cur_item["scheme_buy"], self.cur_item["scheme_free"], self.qty.value())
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
                                   expiry=b["expiry"], qty=tp, free=tf, rate=self.rate.value(), mrp=b["mrp"], disc=self.disc.value(),
                                   gst=gst, amount=float(c["amount"])))
        if len(new) > 1:
            self.item_info.setText(f"<span style='color:{AMBER}'>Quantity was split across {len(new)} batches (nearest expiry first).</span>")
        self.cur_item = None; self.batch.clear(); self.qty.setValue(0); self.free.setValue(0); self.rate.setValue(0); self.disc.setValue(0)
        self.render(); self.search.setFocus()

    def remove_line(self):
        r = self.table.currentRow()
        if 0 <= r < len(self.lines):
            del self.lines[r]; self.render()
        else:
            info(self, "Click the line you want to remove first.")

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
        self.qty.setValue(l["qty"]); self.free.setValue(l["free"]); self.rate.setValue(l["rate"]); self.disc.setValue(l["disc"])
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

    def clear_entry(self):
        self.cur_item = None; self.batch.clear(); self.search.clear()
        for w in (self.qty, self.free, self.rate, self.disc):
            w.setValue(0)

    def stop_editing(self):
        self.editing = None; self.credit = {}; self.banner.hide()
        self.save_btn.setText("Save  (F10)"); self.print_btn.setText("Save && Print")
        self.lines = []; self.clear_entry(); self.render(); self.item_info.setText("")

    def render(self):
        rows = [[i + 1, l["name"], l["batch_no"], fmt_expiry(l["expiry"]), l["qty"], l["free"] or "", f"{l['rate']:.2f}",
                 f"{l['disc']:g}" if l["disc"] else "", f"{l['gst']:g}", f"{l['amount']:.2f}"] for i, l in enumerate(self.lines)]
        fill(self.table, rows, numeric_cols=(0, 4, 5, 6, 7, 8, 9))
        self.update_totals()

    def update_totals(self):
        if not self.lines:
            self.totals.setText(""); return
        t = trading.preview_totals([dict(qty=l["qty"], rate=l["rate"], disc_pct=l["disc"], gst_rate=l["gst"]) for l in self.lines], self.interstate())
        self.totals.setText(f"Items {len(self.lines)} &nbsp; Taxable {money(t['taxable'])} &nbsp; GST {money(t['cgst'] + t['sgst'] + t['igst'])} &nbsp; "
                            f"<span style='font-size:20px'><b>₹ {money(t['total'])}</b></span>")

    def clear(self):
        self.lines = []; self.render(); self.item_info.setText(""); self.search.setFocus()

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
        t = trading.preview_totals([dict(qty=l["qty"], rate=l["rate"], disc_pct=l["disc"], gst_rate=l["gst"]) for l in self.lines], self.interstate())
        mode = {"Credit": "CREDIT", "Cash": "CASH", "UPI": "UPI", "Card": "CARD"}[self.paymode.currentText()]
        if mode == "CREDIT" and not self.editing:
            cc = trading.credit_check(self.conn, self.cust["id"], float(t["total"]))
            if cc["exceeded"] and not ask(self, f"This bill takes {self.cust['name']} to ₹ {money(cc['after'])}, above the credit limit of ₹ {money(cc['limit'])}.\n\nSave anyway?",
                                          "Credit limit", "Save anyway", "Go back"):
                return
        lines = [dict(item_id=l["item_id"], batch_id=l["batch_id"], qty=l["qty"], free_qty=l["free"], rate=l["rate"], mrp=l["mrp"],
                      disc_pct=l["disc"], gst_rate=l["gst"]) for l in self.lines]
        if self.editing:
            ok, inv_id = guard(self, trading.edit_sale, self.conn, self.editing, self.cust["id"], qdate_to_iso(self.date.date()), lines,
                               self.salesman.currentData(), mode)
        else:
            ok, inv_id = guard(self, trading.create_sale, self.conn, self.cust["id"], qdate_to_iso(self.date.date()), lines,
                               self.salesman.currentData(), mode)
        if not ok:
            return
        was_edit = bool(self.editing)
        if was_edit:
            self.stop_editing()
        inv = trading.get_invoice(self.conn, inv_id)
        if self.main:
            self.main.toast(f"{'Updated' if was_edit else 'Saved'} {inv['inv_no']}  ·  ₹ {money(inv['total'])}")
        if do_print:
            ok, p = guard(self, invoice_pdf.invoice_pdf, self.conn, inv_id)
            if ok:
                open_file(p)
        self.offer_email(inv_id, inv)
        self.lines = []; self.cust = None; self.item_info.setText(""); self.customer.setCurrentIndex(0); self.render()
        self.cust_info.setText(f"<span style='color:{GREEN}'>✓ Saved {inv['inv_no']} – ₹ {money(inv['total'])}. Ready for the next bill.</span>")
        self.search.setFocus()
