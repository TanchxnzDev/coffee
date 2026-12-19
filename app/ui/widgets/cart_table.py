"""ตารางตะกร้าในหน้าขาย"""
from __future__ import annotations

import tkinter as tk

import ttkbootstrap as tb

from app.services.cart import Cart
from app.ui.common import make_tree
from app.utils.formatting import money


class CartTable(tb.Frame):
    def __init__(self, master: tk.Misc) -> None:
        super().__init__(master)
        self.tree, frame = make_tree(self, [
            ("name", "รายการ", 150, "w"),
            ("qty", "จำนวน", 60, "center"),
            ("price", "ราคา", 75, "e"),
            ("subtotal", "รวม", 85, "e"),
        ], height=4)
        frame.pack(fill="both", expand=True)

    def render(self, cart: Cart, select: int | None = None) -> None:
        self.tree.delete(*self.tree.get_children())
        for i, it in enumerate(cart.items):
            self.tree.insert("", "end", iid=str(i), values=(it.display_name, it.quantity,
                                                            money(it.unit_price, symbol=False),
                                                            money(it.subtotal, symbol=False)))
        if cart.items:
            idx = len(cart.items) - 1 if select is None else max(0, min(select, len(cart.items) - 1))
            self.tree.selection_set(str(idx))
            self.tree.see(str(idx))

    def selected_index(self) -> int | None:
        sel = self.tree.selection()
        return int(sel[0]) if sel else None

    def move(self, delta: int) -> None:
        items = self.tree.get_children()
        if not items:
            return
        cur = self.selected_index()
        idx = 0 if cur is None else max(0, min(len(items) - 1, cur + delta))
        self.tree.selection_set(str(idx))
        self.tree.see(str(idx))
