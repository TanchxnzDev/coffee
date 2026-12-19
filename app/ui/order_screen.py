"""หน้าขาย (หน้าหลัก)

คีย์ลัด (ใช้คีย์บอร์ดล้วนได้):
  F2  ช่องสแกนบาร์โค้ด      F3  ค้นหาเมนู         F4  ชำระเงิน
  F5  พักบิล                F6  เรียกบิลพัก       F8  ยกเลิกบิล
  ↑/↓ เลือกรายการในบิล       + / −  เพิ่ม/ลดจำนวน   Delete  ลบรายการ
  Esc กลับช่องสแกน

ปืนบาร์โค้ด (HID): ยิงเข้าช่องสแกนได้เลย หรือยิงตอน focus อยู่ที่อื่นก็ได้ (ตรวจจากความเร็วการพิมพ์)
"""
from __future__ import annotations

import logging
import tkinter as tk
from typing import TYPE_CHECKING, Any

import ttkbootstrap as tb

from app import constants as C
from app.models import category as category_model
from app.models import order as order_model
from app.models import product as product_model
from app.models import setting
from app.models.product import Product
from app.services.barcode import BarcodeBuffer
from app.services.cart import Cart, CartItem, ChosenOption
from app.services import cart_store
from app.services.display_bus import bus
from app.services.sound import player as sound
from app.ui.common import (BaseScreen, ModalDialog, ScrollFrame, ask_yes_no, guard, make_tree, run_async,
                           show_error, show_warning)
from app.ui.theme import FONTS, big
from app.ui.widgets.cart_table import CartTable
from app.ui.widgets.option_dialog import ask_options
from app.ui.widgets.payment_dialog import ask_payment
from app.ui.widgets.product_card import ProductCard
from app.utils import receipt
from app.utils.formatting import money, thai_datetime

if TYPE_CHECKING:
    from app.ui.main_window import MainWindow

log = logging.getLogger(__name__)


class OrderScreen(BaseScreen):
    title_text = "ขายหน้าร้าน"

    def __init__(self, master: tk.Misc, app: "MainWindow") -> None:
        super().__init__(master, app, show_back=False)
        self.cart = Cart()
        self._autosave_ready = False   # ยังไม่บันทึกจนกว่าจะถามเรื่องกู้คืนตะกร้าค้างก่อน (กันลบไฟล์ทิ้ง)
        self.products: list[Product] = []
        self.cards: list[ProductCard] = []
        self.category_id: int | None = None
        self.barcode_buf = BarcodeBuffer()
        self._search_job: str | None = None
        self._columns = 0

        self.content.columnconfigure(0, weight=3, uniform="o")
        self.content.columnconfigure(1, weight=2, uniform="o")
        self.content.rowconfigure(0, weight=1)
        self._build_menu_side()
        self._build_cart_side()
        self._bind_keys()
        self.render_cart()

    # =========================================================== layout
    def _build_menu_side(self) -> None:
        left = tb.Frame(self.content)
        left.grid(row=0, column=0, sticky="nsew", padx=(0, C.PAD_M))
        top = tb.Frame(left)
        top.pack(fill="x", pady=(0, C.PAD_S))
        tb.Label(top, text="🔍", font=FONTS.large).pack(side="left")
        self.search_var = tk.StringVar()
        self.e_search = tb.Entry(top, textvariable=self.search_var, font=FONTS.body, width=22)
        self.e_search.pack(side="left", padx=(C.PAD_S, 0))
        tb.Label(top, text="F3", font=FONTS.small, foreground=C.COLOR_MUTED).pack(side="left", padx=4)
        self.search_var.trace_add("write", lambda *_: self._schedule_filter())
        self.e_search.bind("<Return>", self._search_enter)
        self.e_search.bind("<Down>", lambda e: self._focus_first_card())

        self.cat_bar = tb.Frame(left)
        self.cat_bar.pack(fill="x", pady=(0, C.PAD_S))
        self.cat_var = tk.StringVar(value="0")

        self.grid_area = ScrollFrame(left)
        self.grid_area.pack(fill="both", expand=True)
        self.grid_area.inner.bind("<Configure>", self._on_grid_resize, add="+")
        self.empty_label = tb.Label(self.grid_area.inner, text="ไม่พบเมนู", font=FONTS.large,
                                    foreground=C.COLOR_MUTED)

    def _build_cart_side(self) -> None:
        right = tb.Frame(self.content)
        right.grid(row=0, column=1, sticky="nsew")

        scan = tb.Labelframe(right, text="สแกนบาร์โค้ด (F2)", padding=C.PAD_S)
        scan.pack(fill="x")
        self.scan_var = tk.StringVar()
        self.e_scan = tb.Entry(scan, textvariable=self.scan_var, font=FONTS.large)
        self.e_scan.pack(fill="x")
        self.e_scan.bind("<Return>", self._scan_enter)
        self.e_scan.bind("<KP_Enter>", self._scan_enter)
        self.e_scan.bind("<Up>", lambda e: (self.cart_table.move(-1), "break")[1])
        self.e_scan.bind("<Down>", lambda e: (self.cart_table.move(1), "break")[1])
        for k in ("plus", "KP_Add"):
            self.e_scan.bind(f"<{k}>", lambda e: self._qty_key(1))
        for k in ("minus", "KP_Subtract"):
            self.e_scan.bind(f"<{k}>", lambda e: self._qty_key(-1))
        self.e_scan.bind("<Delete>", self._delete_key)
        self.scan_msg = tb.Label(scan, text="", font=FONTS.small)
        self.scan_msg.pack(anchor="w")

        head = tb.Frame(right)
        head.pack(fill="x", pady=(C.PAD_S, 4))
        self.bill_label = tb.Label(head, text="บิลใหม่", font=FONTS.body_bold)
        self.bill_label.pack(side="left")
        self.count_label = tb.Label(head, text="", font=FONTS.body, foreground=C.COLOR_MUTED)
        self.count_label.pack(side="right")

        # ส่วนล่าง (ปุ่มชำระเงิน) pack ก่อนด้วย side="bottom" เพื่อให้มองเห็นเสมอแม้จอเตี้ย
        brow = tb.Frame(right)
        brow.pack(side="bottom", fill="x", pady=(C.PAD_S, 0))
        tb.Button(brow, text="⏸ พักบิล (F5)", bootstyle="info", takefocus=False,
                  command=self.hold).pack(side="left", fill="x", expand=True, padx=(0, 2))
        self.btn_recall = tb.Button(brow, text="📂 เรียกบิล (F6)", bootstyle="info-outline", takefocus=False,
                                    command=self.recall)
        self.btn_recall.pack(side="left", fill="x", expand=True, padx=2)
        tb.Button(brow, text="✖ ยกเลิก (F8)", bootstyle="danger", takefocus=False,
                  command=self.cancel_bill).pack(side="left", fill="x", expand=True, padx=(2, 0))
        tb.Button(right, text="💳  ชำระเงิน (F4)", style=big("warning"), takefocus=False,
                  command=self.checkout).pack(side="bottom", fill="x")

        tot = tb.Frame(right, padding=(0, 4))
        tot.pack(side="bottom", fill="x")
        tb.Label(tot, text="ยอดรวม", font=FONTS.large).pack(side="left")
        self.total_label = tb.Label(tot, text=money(0), font=FONTS.huge, bootstyle="success")
        self.total_label.pack(side="right")

        qrow = tb.Frame(right)
        qrow.pack(side="bottom", fill="x", pady=4)
        tb.Button(qrow, text="−  ลด", bootstyle="dark-outline", takefocus=False,
                  command=lambda: self.change_qty(-1)).pack(side="left", fill="x", expand=True, padx=(0, 2))
        tb.Button(qrow, text="+  เพิ่ม", bootstyle="dark-outline", takefocus=False,
                  command=lambda: self.change_qty(1)).pack(side="left", fill="x", expand=True, padx=2)
        tb.Button(qrow, text="🗑 ลบรายการ (Del)", bootstyle="danger-outline", takefocus=False,
                  command=self.remove_selected).pack(side="left", fill="x", expand=True, padx=(2, 0))

        self.cart_table = CartTable(right)
        self.cart_table.pack(fill="both", expand=True)
        self.cart_table.tree.bind("<Delete>", self._delete_key)
        for k in ("plus", "KP_Add"):
            self.cart_table.tree.bind(f"<{k}>", lambda e: self._qty_key(1))
        for k in ("minus", "KP_Subtract"):
            self.cart_table.tree.bind(f"<{k}>", lambda e: self._qty_key(-1))

    # =========================================================== keys
    def _bind_keys(self) -> None:
        top = self.winfo_toplevel()
        self._key_ids: list[tuple[str, str]] = []
        mapping = {"<F2>": self.focus_scan, "<F3>": self.focus_search, "<F4>": self.checkout,
                   "<F5>": self.hold, "<F6>": self.recall, "<F8>": self.cancel_bill}
        for seq, fn in mapping.items():
            fid = top.bind(seq, lambda e, f=fn: self._route(e, f), add="+")
            self._key_ids.append((seq, fid))
        fid = top.bind("<Key>", self._global_key, add="+")
        self._key_ids.append(("<Key>", fid))

    def unbind_keys(self) -> None:
        top = self.winfo_toplevel()
        for seq, fid in self._key_ids:
            try:
                top.unbind(seq, fid)
            except tk.TclError:
                pass

    def _active(self, event: tk.Event) -> bool:
        try:
            return (self.app.current_key == "order" and not self.app.locked and self.winfo_ismapped()
                    and event.widget.winfo_toplevel() is self.winfo_toplevel())
        except (tk.TclError, AttributeError):
            return False

    def _route(self, event: tk.Event, fn: Any) -> str | None:
        if self._active(event):
            fn()
            return "break"
        return None

    def _global_key(self, event: tk.Event) -> None:
        """จับบาร์โค้ดที่ยิงมาตอน focus ไม่อยู่ในช่องกรอก"""
        if not self._active(event) or isinstance(event.widget, (tk.Entry, tb.Entry, tk.Text)):
            return
        if event.keysym in ("Return", "KP_Enter"):
            code = self.barcode_buf.finish()
            if code:
                self.handle_barcode(code)
        elif event.char and event.char.isprintable() and len(event.char) == 1:
            self.barcode_buf.feed(event.char)

    def on_escape(self) -> bool:
        self.search_var.set("")
        self.focus_scan()
        return True

    def focus_scan(self) -> None:
        self.e_scan.focus_set()
        self.e_scan.select_range(0, "end")

    def focus_search(self) -> None:
        self.e_search.focus_set()
        self.e_search.select_range(0, "end")

    def has_open_cart(self) -> bool:
        return not self.cart.is_empty()

    # =========================================================== data
    def on_show(self) -> None:
        self.reload_menu()
        self._refresh_held_count()
        if not self._autosave_ready:
            self._autosave_ready = True
            self.after(200, self._offer_restore)
        self.after(50, self.focus_scan)

    def _offer_restore(self) -> None:
        """ไฟดับ/โปรแกรมปิดกลางคัน → ถามว่าจะกู้คืนตะกร้าที่ค้างไหม"""
        saved = cart_store.load()
        if saved is None:
            return
        cart = saved.cart
        ids = {i.product_id for i in cart.items}
        alive = {p.id for p in guard(self, product_model.list_products) or []}
        cart.items = [i for i in cart.items if i.product_id in alive]   # เมนูที่ถูกลบไปแล้วตัดทิ้ง
        if cart.held_order_id and not any(o.id == cart.held_order_id for o in (guard(self, order_model.list_held) or [])):
            cart.held_order_id = cart.held_order_no = None               # บิลพักนั้นถูกปิดไปแล้วจากที่อื่น
        if cart.is_empty():
            cart_store.clear()
            return
        lost = len(ids - alive)
        who = f" โดย {saved.username}" if saved.username else ""
        msg = (f"พบตะกร้าที่ยังไม่ได้ชำระ จากเวลา {saved.saved_at:%d/%m %H:%M}{who}\n"
               f"{cart.count} ชิ้น • {money(cart.total)}\n\nต้องการกู้คืนตะกร้านี้หรือไม่?")
        if lost:
            msg += f"\n(มี {lost} รายการที่เมนูถูกลบไปแล้ว จะไม่ถูกกู้คืน)"
        if ask_yes_no(self, msg, "กู้คืนตะกร้า", yes="กู้คืน", no="ทิ้งตะกร้านี้"):
            self.cart = cart
            self.render_cart()
            setting.audit(self.app.user.id, "cart_restored", {"items": cart.count, "from_user": saved.username})
        else:
            cart_store.clear()
        self.focus_scan()

    def reload_menu(self) -> None:
        cats = guard(self, category_model.list_all, True)
        prods = guard(self, product_model.list_products, None, "", True, True)
        if cats is None or prods is None:
            return
        for w in self.cat_bar.winfo_children():
            w.destroy()
        ids = {str(c.id) for c in cats}
        if self.cat_var.get() not in ids:
            self.cat_var.set("0")
        tb.Radiobutton(self.cat_bar, text="ทั้งหมด", value="0", variable=self.cat_var, bootstyle="primary-outline-toolbutton",
                       takefocus=False, command=self.apply_filter).pack(side="left", padx=2, ipady=4, ipadx=6)
        for c in cats:
            tb.Radiobutton(self.cat_bar, text=c.name, value=str(c.id), variable=self.cat_var,
                           bootstyle="primary-outline-toolbutton", takefocus=False,
                           command=self.apply_filter).pack(side="left", padx=2, ipady=4, ipadx=6)
        self.products = prods
        for card in self.cards:
            card.destroy()
        self.cards = [ProductCard(self.grid_area.inner, p, self.pick_product) for p in prods]
        for card in self.cards:
            card.bind("<FocusIn>", lambda e, w=card: self.grid_area.see(w), add="+")
        self._columns = 0
        self.apply_filter()

    def _schedule_filter(self) -> None:
        if self._search_job:
            self.after_cancel(self._search_job)
        self._search_job = self.after(150, self.apply_filter)

    def _visible_cards(self) -> list[ProductCard]:
        cat = int(self.cat_var.get() or 0)
        q = self.search_var.get().strip().lower()
        out = []
        for card in self.cards:
            p = card.product
            if cat and p.category_id != cat:
                continue
            if q and q not in p.name.lower() and q not in (p.barcode or "").lower():
                continue
            out.append(card)
        return out

    def apply_filter(self) -> None:
        self._search_job = None
        self._layout_cards(force=True)
        self.grid_area.scroll_top()

    def _on_grid_resize(self, event: tk.Event) -> None:
        cols = max(1, event.width // (C.CARD_WIDTH + 8))
        if cols != self._columns:
            self._columns = cols
            self._layout_cards()

    def _layout_cards(self, force: bool = False) -> None:
        cols = self._columns or max(1, self.grid_area.inner.winfo_width() // (C.CARD_WIDTH + 8))
        for card in self.cards:
            card.grid_remove()
        visible = self._visible_cards()
        for i, card in enumerate(visible):
            card.grid(row=i // cols, column=i % cols, sticky="nsew", padx=4, pady=4)
        for c in range(12):
            self.grid_area.inner.columnconfigure(c, weight=1 if c < cols else 0, uniform="card" if c < cols else "")
        if visible:
            self.empty_label.grid_remove()
        else:
            self.empty_label.grid(row=0, column=0, columnspan=cols, pady=C.PAD_L)

    def _search_enter(self, event: tk.Event) -> str:
        visible = self._visible_cards()
        if visible:
            self.pick_product(visible[0].product)
        else:
            sound.error()
        return "break"

    def _focus_first_card(self) -> str:
        visible = self._visible_cards()
        if visible:
            visible[0].focus_set()
        return "break"

    # =========================================================== cart actions
    def pick_product(self, product: Product) -> None:
        """คลิกการ์ดเมนู → ถ้ามีตัวเลือกให้เลือกก่อน"""
        if product.options:
            item = ask_options(self, product)
            if item is None:
                self.focus_scan()
                return
        else:
            item = CartItem(product_id=product.id or 0, name=product.name, base_price=product.price,
                            unit_cost=product.cost, quantity=1, track_stock=product.track_stock)
        self.add_item(item, product)
        self.search_var.set("")
        self.focus_scan()

    def add_item(self, item: CartItem, product: Product) -> None:
        idx, merged = self.cart.add(item)
        self.render_cart(select=idx)
        if merged:
            sound.duplicate()
            self._scan_note(f"เพิ่มจำนวน {item.name} → {self.cart.items[idx].quantity}", "info")
        else:
            sound.ok()
            self._scan_note(f"เพิ่ม {item.display_name}", "success")
        if product.track_stock:
            in_cart = sum(i.quantity for i in self.cart.items if i.product_id == product.id)
            if in_cart > product.stock_qty:
                self._scan_note(f"⚠️ {product.name} สต็อกในระบบเหลือ {product.stock_qty:,.0f}", "danger")

    def _scan_enter(self, event: tk.Event | None = None) -> str:
        code = self.scan_var.get().strip()
        self.scan_var.set("")
        self.barcode_buf.finish()
        if code:
            self.handle_barcode(code)
        return "break"

    def handle_barcode(self, code: str) -> None:
        product = guard(self, product_model.find_by_barcode, code)
        if product is None:
            sound.error()
            self._scan_note(f"❌ ไม่พบสินค้าบาร์โค้ด {code}", "danger")
            self.focus_scan()
            return
        if not product.is_active:
            sound.error()
            self._scan_note(f"❌ {product.name} ปิดขายอยู่", "danger")
            self.focus_scan()
            return
        # ยิงบาร์โค้ด = เพิ่มทันทีด้วยตัวเลือกเริ่มต้น (ไม่ถามซ้ำ ให้ขายเร็ว)
        opts: list[ChosenOption] = []
        for otype in ("size", "sweetness"):
            choices = product.options_of(otype)
            if choices:
                o = next((x for x in choices if x.price_delta == 0), choices[0])
                opts.append(ChosenOption(otype, o.option_name, o.price_delta))
        item = CartItem(product_id=product.id or 0, name=product.name, base_price=product.price,
                        unit_cost=product.cost, options=tuple(opts), quantity=1, track_stock=product.track_stock)
        self.add_item(item, product)
        self.focus_scan()

    def _scan_note(self, text: str, style: str) -> None:
        self.scan_msg.configure(text=text, bootstyle=style)

    def _qty_key(self, delta: int) -> str | None:
        if self.scan_var.get():  # กำลังพิมพ์บาร์โค้ด ปล่อยให้พิมพ์ตามปกติ
            return None
        self.change_qty(delta)
        return "break"

    def _delete_key(self, event: tk.Event) -> str | None:
        if event.widget is self.e_scan and self.scan_var.get():
            return None
        self.remove_selected()
        return "break"

    def change_qty(self, delta: int) -> None:
        idx = self.cart_table.selected_index()
        if idx is None:
            return
        self.cart.change_quantity(idx, delta)
        self.render_cart(select=idx)

    def remove_selected(self) -> None:
        idx = self.cart_table.selected_index()
        if idx is None:
            return
        self.cart.remove(idx)
        self.render_cart(select=idx)
        self.focus_scan()

    def render_cart(self, select: int | None = None) -> None:
        self.cart_table.render(self.cart, select)
        self.total_label.configure(text=money(self.cart.total))
        self.count_label.configure(text=f"{self.cart.count} ชิ้น" if self.cart.count else "")
        if self.cart.held_order_no:
            self.bill_label.configure(text=f"บิลพัก {self.cart.held_order_no}", bootstyle="info")
        else:
            self.bill_label.configure(text="บิลใหม่", bootstyle="default")
        self.publish_cart()
        if self._autosave_ready:
            cart_store.save(self.cart, self.app.user.username)

    def publish_cart(self) -> None:
        """ส่งรายการในตะกร้าไปจอลูกค้า"""
        if self.cart.is_empty():
            bus.publish("idle")
            return
        bus.publish("cart", total=self.cart.total, count=self.cart.count, items=[
            {"name": it.display_name, "qty": it.quantity, "price": it.unit_price, "subtotal": it.subtotal}
            for it in self.cart.items])

    def _reset(self) -> None:
        self.cart = Cart()
        self.render_cart()
        self._refresh_held_count()
        self.reload_menu()  # อัปเดตยอดสต็อกบนการ์ด
        self.focus_scan()

    def _refresh_held_count(self) -> None:
        held = guard(self, order_model.list_held) or []
        self.btn_recall.configure(text=f"📂 เรียกบิล (F6){f'  [{len(held)}]' if held else ''}")

    # =========================================================== bill actions
    def checkout(self) -> None:
        if self.cart.is_empty():
            sound.error()
            show_warning(self, "ยังไม่มีสินค้าในบิล")
            self.focus_scan()
            return
        payment = ask_payment(self, self.cart.total, self.app.cfg.shop,
                              on_update=lambda d: bus.publish("payment", **d))
        if payment is None:
            self.publish_cart()  # ยกเลิกชำระ → จอลูกค้ากลับไปแสดงรายการ
            self.focus_scan()
            return
        result = guard(self, order_model.save_order, self.cart, self.app.user.id, "completed", payment)
        if result is None:  # บันทึกไม่ได้ (เช่น DB หลุด) — ตะกร้ายังอยู่ ลองใหม่ได้
            sound.error()
            self.publish_cart()
            self.focus_scan()
            return
        order_id, order_no = result
        sound.paid()
        bus.publish("paid", method=payment.method, grand=payment.grand_total, change=payment.change,
                    order_no=order_no)
        self.app.set_message(f"✅ บันทึกบิล {order_no} แล้ว")
        if self.app.cfg.app.print_receipt:
            self._print_receipt(order_id, silent=True)
        from app.models import shop_info

        on_invoice = (lambda: self._tax_invoice(order_id)) if shop_info.vat_registered(self.app.cfg.shop) else None
        PaidDialog(self, order_no, payment.method, payment.grand_total, payment.change,
                   lambda: self._print_receipt(order_id), on_invoice).show()
        self._reset()

    def _print_receipt(self, order_id: int, silent: bool = False) -> None:
        """พิมพ์ในพื้นหลัง — เครื่องพิมพ์ช้า/ออฟไลน์ไม่ทำให้หน้าขายค้าง"""
        cfg = self.app.cfg

        def work() -> str:
            order = order_model.get_order(order_id)
            receipt.print_order(order, cfg)
            return order.order_no

        def failed(exc: BaseException) -> None:
            if not self.winfo_exists():
                return
            if silent:
                self.app.set_message("⚠️ พิมพ์ใบเสร็จไม่สำเร็จ (ดูที่หน้ารายงาน → พิมพ์ซ้ำ)")
            else:
                show_error(self, exc)

        run_async(work, lambda no: self.winfo_exists() and self.app.set_message(f"🖨 ส่งพิมพ์บิล {no} แล้ว"),
                  failed)

    def _tax_invoice(self, order_id: int) -> None:
        from app.ui.widgets.tax_invoice_dialog import issue_flow

        inv = issue_flow(self, order_id, self.app.cfg, self.app.user.id)
        if inv:
            self.app.set_message(f"🧾 ออกใบกำกับภาษี {inv.invoice_no} แล้ว")

    def hold(self) -> None:
        if self.cart.is_empty():
            sound.error()
            self._scan_note("ยังไม่มีสินค้าให้พักบิล", "danger")
            return
        result = guard(self, order_model.save_order, self.cart, self.app.user.id, "held")
        if result:
            self.app.set_message(f"⏸ พักบิล {result[1]} แล้ว (กด F6 เพื่อเรียกคืน)")
            sound.ok()
            self._reset()

    def recall(self) -> None:
        held = guard(self, order_model.list_held)
        if not held:
            show_warning(self, "ไม่มีบิลที่พักไว้")
            self.focus_scan()
            return
        if not self.cart.is_empty():
            if not ask_yes_no(self, "บิลปัจจุบันยังไม่ชำระ\nต้องการพักบิลปัจจุบันไว้ก่อน แล้วเรียกบิลอื่นหรือไม่?"):
                self.focus_scan()
                return
            if guard(self, order_model.save_order, self.cart, self.app.user.id, "held") is None:
                return
            held = guard(self, order_model.list_held) or []
        chosen = HeldBillsDialog(self, held).show()
        if chosen:
            cart = guard(self, order_model.load_into_cart, chosen)
            if cart:
                self.cart = cart
                self.render_cart()
        self._refresh_held_count()
        self.focus_scan()

    def cancel_bill(self) -> None:
        if self.cart.is_empty():
            self.focus_scan()
            return
        msg = "ยกเลิกบิลนี้ทั้งหมด?"
        if self.cart.held_order_id:
            msg = f"ยกเลิกบิลพัก {self.cart.held_order_no} ทั้งหมด?\n(บิลนี้จะถูกบันทึกว่ายกเลิก)"
        if not ask_yes_no(self, msg, yes="ยกเลิกบิล", no="กลับไปขายต่อ", danger=True):
            self.focus_scan()
            return
        if self.cart.held_order_id:
            guard(self, order_model.discard_held, self.cart.held_order_id, self.app.user.id)
        self._reset()


class PaidDialog(ModalDialog):
    """แสดงเงินทอนตัวใหญ่หลังชำระเงิน"""

    def __init__(self, parent: tk.Misc, order_no: str, method: str, grand: Any, change: Any,
                 on_print: Any, on_invoice: Any = None) -> None:
        super().__init__(parent, "ชำระเงินสำเร็จ", padding=C.PAD_L)
        tb.Label(self.body, text="✅ ชำระเงินสำเร็จ", font=FONTS.title, bootstyle="success").pack()
        tb.Label(self.body, text=f"บิล {order_no} • {C.PAYMENT_METHODS[method]} • {money(grand)}",
                 font=FONTS.body).pack(pady=(C.PAD_S, C.PAD_M))
        if method == "cash":
            tb.Label(self.body, text="เงินทอน", font=FONTS.large).pack()
            tb.Label(self.body, text=money(change), font=(FONTS.family, 44, "bold"), bootstyle="warning").pack()
        bar = tb.Frame(self.body)
        bar.pack(fill="x", pady=(C.PAD_L, 0))
        b = tb.Button(bar, text="บิลถัดไป (Enter)", style=big("success"), command=self.ok)
        b.pack(side="right")
        tb.Button(bar, text="🖨 พิมพ์ใบเสร็จ (P)", bootstyle="info-outline", command=on_print).pack(
            side="right", padx=C.PAD_S)
        if on_invoice:
            def invoice() -> None:
                self.ok()
                on_invoice()
            tb.Button(bar, text="🧾 ใบกำกับภาษีเต็มรูป (T)", bootstyle="dark-outline", command=invoice).pack(
                side="right")
            self.bind("<t>", lambda e: invoice())
        self.bind("<Return>", lambda e: self.ok())
        self.bind("<KP_Enter>", lambda e: self.ok())
        self.bind("<p>", lambda e: on_print())
        self.after(50, b.focus_set)


class HeldBillsDialog(ModalDialog):
    def __init__(self, parent: tk.Misc, held: list[order_model.Order]) -> None:
        super().__init__(parent, "เรียกบิลพัก", padding=C.PAD_L)
        tb.Label(self.body, text="เลือกบิลที่พักไว้ (↑/↓ แล้ว Enter)", font=FONTS.body).pack(anchor="w")
        self.tree, frame = make_tree(self.body, [
            ("no", "เลขบิล", 130, "w"), ("time", "เวลา", 170, "w"),
            ("user", "พนักงาน", 110, "w"), ("total", "ยอด", 100, "e")], height=8)
        frame.pack(fill="both", expand=True, pady=C.PAD_S)
        for o in held:
            self.tree.insert("", "end", iid=str(o.id), values=(o.order_no, thai_datetime(o.created_at),
                                                               o.username, money(o.total, symbol=False)))
        bar = tb.Frame(self.body)
        bar.pack(fill="x")
        tb.Button(bar, text="ปิด (Esc)", bootstyle="light", command=self.cancel).pack(side="right")
        tb.Button(bar, text="เรียกบิลนี้ (Enter)", bootstyle="success", command=self.pick).pack(side="right",
                                                                                                  padx=C.PAD_S)
        self.tree.bind("<Return>", lambda e: self.pick())
        self.tree.bind("<Double-1>", lambda e: self.pick())
        first = self.tree.get_children()
        if first:
            self.tree.selection_set(first[0])
            self.tree.focus(first[0])
        self.after(50, self.tree.focus_set)

    def pick(self) -> None:
        sel = self.tree.selection()
        if sel:
            self.ok(int(sel[0]))
