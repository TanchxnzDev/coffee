"""การ์ดเมนูในหน้าขาย (รูป + ชื่อ + ราคา) — กดด้วยเมาส์ หรือ Tab มาแล้วกด Enter/Space"""
from __future__ import annotations

import tkinter as tk
from collections.abc import Callable

import ttkbootstrap as tb

from app import constants as C
from app.models.product import Product
from app.ui.theme import card
from app.utils import images
from app.utils.formatting import money


class ProductCard(tb.Button):
    def __init__(self, master: tk.Misc, product: Product, on_pick: Callable[[Product], None]) -> None:
        img = images.thumbnail(product.image_path) or images.placeholder(product.category_name)
        stock_note = ""
        if product.track_stock:
            stock_note = f"\nเหลือ {product.stock_qty:,.0f}"
        super().__init__(master, text=f"{product.name}\n{money(product.price)}{stock_note}", image=img,
                         compound="top", style=card("danger" if product.is_low_stock else "primary"),
                         command=lambda: on_pick(product), width=14)
        self._img = img  # กัน garbage collect
        self.product = product
        self.bind("<Return>", lambda e: on_pick(product))
        self.bind("<KP_Enter>", lambda e: on_pick(product))
        # ข้อความยาวให้ตัดบรรทัด
        self.configure(padding=(C.PAD_S, C.PAD_S))
