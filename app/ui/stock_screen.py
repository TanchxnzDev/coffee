"""หน้าสต็อก: รับสินค้าเข้า / เบิกใช้ / ปรับยอด, แจ้งเตือนใกล้หมด, ประวัติการเคลื่อนไหว (stock card)

แสดงเฉพาะเมนูที่เปิด "ตัดสต็อกเมื่อขาย" ไว้ (เปิดได้ที่หน้าจัดการเมนู)
"""
from __future__ import annotations

import tkinter as tk
from decimal import Decimal
from typing import TYPE_CHECKING

import ttkbootstrap as tb

from app import constants as C
from app.errors import ValidationError
from app.models import product as product_model
from app.models import stock as stock_model
from app.models.product import Product
from app.ui.common import BaseScreen, ModalDialog, fill_tree, guard, make_tree, show_warning
from app.ui.theme import FONTS
from app.utils.formatting import parse_qty, qty, thai_datetime

if TYPE_CHECKING:
    from app.ui.main_window import MainWindow


class StockScreen(BaseScreen):
    title_text = "สต็อกสินค้า"

    def __init__(self, master: tk.Misc, app: "MainWindow") -> None:
        super().__init__(master, app)
        self.products: list[Product] = []

        self.alert = tb.Label(self.content, text="", font=FONTS.body_bold, bootstyle="danger")
        self.alert.pack(fill="x", pady=(0, C.PAD_S))

        top = tb.Frame(self.content)
        top.pack(fill="x", pady=(0, C.PAD_S))
        self.mode_buttons: dict[str, tb.Button] = {}
        for text, style, mode in (("📥 รับเข้า", "success", "receive"), ("📤 เบิกใช้", "warning", "use"),
                                  ("⚖ ปรับยอด (นับจริง)", "info", "adjust")):
            b = tb.Button(top, text=text, bootstyle=style, command=lambda m=mode: self.movement(m))
            b.pack(side="left", padx=(0, C.PAD_S))
            self.mode_buttons[mode] = b
        self.adjust_note = tb.Label(top, text="", font=FONTS.small, foreground=C.COLOR_MUTED)
        self.adjust_note.pack(side="left")
        self.view = tk.StringVar(value="all")
        for code, label in (("negative", "🔴 ติดลบ"), ("low", "⚠ ใกล้หมด"), ("all", "ทั้งหมด")):
            tb.Radiobutton(top, text=label, value=code, variable=self.view, bootstyle="primary-outline-toolbutton",
                           command=self.refresh).pack(side="right", padx=2, ipadx=6)

        pane = tb.Panedwindow(self.content, orient="vertical")
        pane.pack(fill="both", expand=True)
        upper = tb.Frame(pane)
        self.tree, f1 = make_tree(upper, [
            ("name", "สินค้า", 260, "w"), ("cat", "หมวด", 120, "w"), ("qty", "คงเหลือ", 100, "e"),
            ("min", "ขั้นต่ำ", 90, "e"), ("status", "สถานะ", 120, "center")], height=10)
        f1.pack(fill="both", expand=True)
        self.tree.bind("<<TreeviewSelect>>", lambda e: self.load_card())
        self.tree.bind("<Return>", lambda e: self.movement("receive"))
        pane.add(upper, weight=3)

        lower = tb.Labelframe(pane, text="ประวัติการเคลื่อนไหว (Stock card)", padding=C.PAD_S)
        self.card, f2 = make_tree(lower, [
            ("time", "วันเวลา", 170, "w"), ("type", "ประเภท", 130, "w"), ("qty", "จำนวน", 90, "e"),
            ("bal", "คงเหลือ", 90, "e"), ("user", "ผู้ทำ", 100, "w"), ("note", "หมายเหตุ", 250, "w")], height=8)
        f2.pack(fill="both", expand=True)
        self.card.tag_configure("in", foreground=C.COLOR_OK)
        self.card.tag_configure("out", foreground=C.COLOR_ERROR)
        pane.add(lower, weight=2)

    def on_show(self) -> None:
        allowed = self.app.user.is_admin or bool(guard(self, stock_model.staff_can_adjust))
        self.mode_buttons["adjust"].configure(state="normal" if allowed else "disabled")
        self.adjust_note.configure(text="" if allowed else "ปรับยอดได้เฉพาะผู้ดูแล")
        self.refresh()
        self.after(50, self.tree.focus_set)

    def refresh(self) -> None:
        items = guard(self, product_model.list_products, None, "", False, False)
        if items is None:
            return
        tracked = [p for p in items if p.track_stock]
        low = [p for p in tracked if p.is_low_stock and p.is_active]
        negative = [p for p in tracked if p.stock_qty < 0]
        parts = []
        if negative:
            parts.append(f"🔴 สต็อกติดลบ {len(negative)} รายการ (ขายเกินที่รับเข้า — ควรตรวจนับ/ปรับยอด): "
                         + ", ".join(f"{p.name} {qty(p.stock_qty)}" for p in negative[:6]))
        if low:
            parts.append(f"⚠️ ใกล้หมด {len(low)} รายการ: " + ", ".join(p.name for p in low[:8]))
        self.alert.configure(text="\n".join(parts))
        view = self.view.get()
        if view == "low":
            tracked = low
        elif view == "negative":
            tracked = negative
        self.products = tracked
        sel = self.tree.selection()
        fill_tree(self.tree, [(str(p.id), (p.name, p.category_name, qty(p.stock_qty), qty(p.min_stock),
                                           ("🔴 ติดลบ" if p.stock_qty < 0 else "⚠ ใกล้หมด" if p.is_low_stock else "ปกติ")
                                           if p.is_active else ("🔴 ติดลบ (ปิดขาย)" if p.stock_qty < 0 else "ปิดขาย")),
                               ("low",) if p.is_low_stock or p.stock_qty < 0 else (() if p.is_active else ("muted",)))
                              for p in tracked])
        if not tracked:
            empty = {"negative": "ไม่มีสินค้าที่สต็อกติดลบ ✅", "low": "ไม่มีสินค้าใกล้หมด ✅"}.get(
                view, "ยังไม่มีสินค้าที่ตัดสต็อก — เปิด \"ตัดสต็อกเมื่อขาย\" ที่หน้าจัดการเมนู")
            self.tree.insert("", "end", iid="_empty", values=(empty, "", "", "", ""), tags=("muted",))
        if sel and self.tree.exists(sel[0]):
            self.tree.selection_set(sel[0])
        elif tracked:
            first = str(tracked[0].id)
            self.tree.selection_set(first)
            self.tree.focus(first)

    def _selected(self) -> Product | None:
        sel = self.tree.selection()
        return next((p for p in self.products if str(p.id) == sel[0]), None) if sel else None

    def load_card(self) -> None:
        p = self._selected()
        if not p or not p.id:
            self.card.delete(*self.card.get_children())
            return
        moves = guard(self, stock_model.movements, p.id) or []
        fill_tree(self.card, [(str(m.id), (thai_datetime(m.created_at), C.STOCK_TYPES.get(m.type, m.type),
                                           f"{m.quantity:+,.2f}".rstrip("0").rstrip("."), qty(m.balance_after),
                                           m.username, m.note), ("in",) if m.quantity > 0 else ("out",))
                              for m in moves])

    def movement(self, mode: str) -> None:
        p = self._selected()
        if not p or not p.id:
            show_warning(self, "เลือกสินค้าก่อน")
            return
        result = MovementDialog(self, p, mode).show()
        if result is None:
            return
        amount, note = result
        fn = {"receive": stock_model.receive, "use": stock_model.use, "adjust": stock_model.adjust}[mode]
        bal = guard(self, fn, p.id, amount, note, self.app.user.id)
        if bal is not None:
            self.app.set_message(f"📦 {p.name}: คงเหลือ {qty(bal)}")
            self.refresh()
            self.load_card()


class MovementDialog(ModalDialog):
    TITLES = {"receive": "รับสินค้าเข้า", "use": "เบิกใช้", "adjust": "ปรับยอดตามที่นับได้จริง"}

    def __init__(self, parent: tk.Misc, product: Product, mode: str) -> None:
        super().__init__(parent, self.TITLES[mode], padding=C.PAD_L)
        self.mode = mode
        tb.Label(self.body, text=product.name, font=FONTS.title).pack(anchor="w")
        tb.Label(self.body, text=f"คงเหลือในระบบ: {qty(product.stock_qty)}", font=FONTS.body).pack(anchor="w")
        label = "ยอดที่นับได้จริง" if mode == "adjust" else "จำนวน"
        tb.Label(self.body, text=label, font=FONTS.body).pack(anchor="w", pady=(C.PAD_M, 0))
        self.amount = tk.StringVar(value=qty(product.stock_qty) if mode == "adjust" else "")
        e = tb.Entry(self.body, textvariable=self.amount, font=FONTS.large, width=12, justify="right")
        e.pack(anchor="w")
        tb.Label(self.body, text="หมายเหตุ" + (" (จำเป็น)" if mode == "adjust" else ""), font=FONTS.body).pack(
            anchor="w", pady=(C.PAD_S, 0))
        self.note = tk.StringVar()
        tb.Entry(self.body, textvariable=self.note, width=36).pack(fill="x")
        self.err = tb.Label(self.body, text="", bootstyle="danger")
        self.err.pack(anchor="w")
        bar = tb.Frame(self.body)
        bar.pack(fill="x", pady=(C.PAD_M, 0))
        tb.Button(bar, text="ยกเลิก (Esc)", bootstyle="light", command=self.cancel).pack(side="right")
        tb.Button(bar, text="บันทึก (Enter)", bootstyle="success", command=self.submit).pack(side="right",
                                                                                            padx=C.PAD_S)
        self.bind("<Return>", lambda ev: self.submit())
        self.after(50, lambda: (e.focus_set(), e.select_range(0, "end")))

    def submit(self) -> None:
        try:
            amount = parse_qty(self.amount.get())
            if self.mode != "adjust" and amount <= 0:
                raise ValidationError("จำนวนต้องมากกว่า 0")
            if self.mode == "adjust" and not self.note.get().strip():
                raise ValidationError("กรุณาระบุเหตุผลการปรับยอด")
        except ValidationError as exc:
            self.err.configure(text=exc.message)
            return
        self.ok((Decimal(amount), self.note.get().strip()))
