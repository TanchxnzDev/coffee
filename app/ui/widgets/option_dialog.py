"""เลือกตัวเลือกเมนู: ขนาด / ความหวาน / ท็อปปิ้ง + จำนวน

คีย์บอร์ด: Tab เลื่อน, Space เลือก, ←/→ เปลี่ยนตัวเลือกในกลุ่ม, +/- จำนวน, Enter ยืนยัน, Esc ยกเลิก
ขนาดกดตัวอักษรได้ตรง ๆ เช่น S / M / L
"""
from __future__ import annotations

import tkinter as tk
from typing import Any

import ttkbootstrap as tb

from app import constants as C
from app.models.product import Product, ProductOption
from app.services.cart import CartItem, ChosenOption
from app.ui.common import ModalDialog
from app.ui.theme import FONTS, big
from app.utils.formatting import money


class OptionDialog(ModalDialog):
    def __init__(self, parent: tk.Misc, product: Product) -> None:
        super().__init__(parent, f"เลือกตัวเลือก — {product.name}", padding=C.PAD_L)
        self.product = product
        tb.Label(self.body, text=product.name, font=FONTS.title).pack(anchor="w")
        self.price_label = tb.Label(self.body, text="", font=FONTS.large, bootstyle="success")
        self.price_label.pack(anchor="w", pady=(0, C.PAD_M))

        self.radio_vars: dict[str, tk.StringVar] = {}
        self.radio_opts: dict[str, list[ProductOption]] = {}
        self.topping_vars: list[tuple[ProductOption, tk.BooleanVar]] = []
        first_focus: tk.Widget | None = None

        for otype in ("size", "sweetness"):
            opts = product.options_of(otype)
            if not opts:
                continue
            default = next((o for o in opts if o.price_delta == 0), opts[0])
            var = tk.StringVar(value=default.option_name)
            self.radio_vars[otype] = var
            self.radio_opts[otype] = opts
            box = tb.Labelframe(self.body, text=C.OPTION_TYPES[otype], padding=C.PAD_S)
            box.pack(fill="x", pady=(0, C.PAD_S))
            for o in opts:
                label = o.option_name + (f"  +{o.price_delta:,.0f}" if o.price_delta else "")
                rb = tb.Radiobutton(box, text=label, value=o.option_name, variable=var, bootstyle="primary-outline-toolbutton",
                                    command=self._update_price)
                rb.pack(side="left", padx=3, ipadx=6, ipady=4)
                rb.bind("<Left>", lambda e, t=otype: self._cycle(t, -1))
                rb.bind("<Right>", lambda e, t=otype: self._cycle(t, 1))
                first_focus = first_focus or rb

        toppings = product.options_of("topping")
        if toppings:
            box = tb.Labelframe(self.body, text=C.OPTION_TYPES["topping"] + " (เลือกได้หลายอย่าง)", padding=C.PAD_S)
            box.pack(fill="x", pady=(0, C.PAD_S))
            for o in toppings:
                bv = tk.BooleanVar(value=False)
                label = o.option_name + (f"  +{o.price_delta:,.0f}" if o.price_delta else "")
                cb = tb.Checkbutton(box, text=label, variable=bv, bootstyle="primary-outline-toolbutton", command=self._update_price)
                cb.pack(side="left", padx=3, ipadx=6, ipady=4)
                self.topping_vars.append((o, bv))

        qty_row = tb.Frame(self.body)
        qty_row.pack(fill="x", pady=(C.PAD_S, 0))
        tb.Label(qty_row, text="จำนวน", font=FONTS.body).pack(side="left")
        self.qty = tk.IntVar(value=1)
        tb.Button(qty_row, text="−", bootstyle="light", width=3,
                  command=lambda: self._qty(-1)).pack(side="left", padx=(C.PAD_S, 0))
        tb.Label(qty_row, textvariable=self.qty, font=FONTS.large, width=4, anchor="center").pack(side="left")
        tb.Button(qty_row, text="+", bootstyle="light", width=3, command=lambda: self._qty(1)).pack(side="left")

        bar = tb.Frame(self.body)
        bar.pack(fill="x", pady=(C.PAD_L, 0))
        tb.Button(bar, text="ยกเลิก (Esc)", bootstyle="light", command=self.cancel).pack(side="right")
        tb.Button(bar, text="เพิ่มลงบิล (Enter)", style=big("success"), command=self.confirm).pack(
            side="right", padx=C.PAD_S)

        self.bind("<Return>", lambda e: self.confirm())
        self.bind("<KP_Enter>", lambda e: self.confirm())
        for k in ("plus", "KP_Add"):
            self.bind(f"<{k}>", lambda e: self._qty(1))
        for k in ("minus", "KP_Subtract"):
            self.bind(f"<{k}>", lambda e: self._qty(-1))
        self.bind("<Key>", self._letter_shortcut)
        self._update_price()
        self.after(60, lambda: (first_focus or self).focus_set())

    def _letter_shortcut(self, event: tk.Event) -> None:
        ch = (event.char or "").upper()
        for o in self.radio_opts.get("size", []):
            if o.option_name.upper() == ch:
                self.radio_vars["size"].set(o.option_name)
                self._update_price()

    def _cycle(self, otype: str, step: int) -> str:
        opts = self.radio_opts[otype]
        names = [o.option_name for o in opts]
        cur = names.index(self.radio_vars[otype].get()) if self.radio_vars[otype].get() in names else 0
        self.radio_vars[otype].set(names[(cur + step) % len(names)])
        self._update_price()
        return "break"

    def _qty(self, delta: int) -> None:
        self.qty.set(max(1, min(99, self.qty.get() + delta)))
        self._update_price()

    def chosen(self) -> tuple[ChosenOption, ...]:
        out: list[ChosenOption] = []
        for otype, var in self.radio_vars.items():
            o = next(x for x in self.radio_opts[otype] if x.option_name == var.get())
            out.append(ChosenOption(otype, o.option_name, o.price_delta))
        out += [ChosenOption("topping", o.option_name, o.price_delta) for o, bv in self.topping_vars if bv.get()]
        return tuple(out)

    def _update_price(self) -> None:
        unit = self.product.price + sum((o.price_delta for o in self.chosen()), self.product.price * 0)
        self.price_label.configure(text=f"{money(unit)} × {self.qty.get()} = {money(unit * self.qty.get())}")

    def confirm(self) -> None:
        p = self.product
        self.ok(CartItem(product_id=p.id or 0, name=p.name, base_price=p.price, unit_cost=p.cost,
                         options=self.chosen(), quantity=self.qty.get(), track_stock=p.track_stock))


def ask_options(parent: tk.Misc, product: Product) -> Any:
    return OptionDialog(parent, product).show()
