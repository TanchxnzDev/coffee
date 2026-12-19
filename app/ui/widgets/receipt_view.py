"""ตัวอย่างใบเสร็จบนจอ — วางด้วย layout เดียวกับที่ส่งเครื่องพิมพ์ (หน้าตาตรงกับกระดาษ)"""
from __future__ import annotations

import tkinter as tk
import tkinter.font as tkfont
from typing import Any, Callable

import ttkbootstrap as tb
from PIL import ImageTk

from app import constants as C
from app.ui.common import ModalDialog
from app.ui.theme import FONTS
from app.utils import receipt_layout as RL


class TkMeasure:
    def __init__(self, root: tk.Misc, dpi: float) -> None:
        self.root, self.dpi = root, dpi
        self._fonts: dict[RL.Font, tkfont.Font] = {}

    def font(self, f: RL.Font) -> tkfont.Font:
        if f not in self._fonts:
            self._fonts[f] = tkfont.Font(root=self.root, family=RL.FONT_FAMILY, size=-int(round(f.pt * self.dpi / 72)),
                                         weight="bold" if f.bold else "normal")
        return self._fonts[f]

    def width(self, text: str, f: RL.Font) -> int:
        return self.font(f).measure(text) if text else 0

    def height(self, f: RL.Font) -> int:
        return int(self.font(f).metrics("linespace") * 1.05)


def draw(canvas: tk.Canvas, ops: list[RL.Op], m: TkMeasure, x0: int, y0: int) -> list[Any]:
    keep: list[Any] = []
    for op in ops:
        x, y = x0 + op.x, y0 + op.y
        if op.kind == "text":
            canvas.create_text(x, y, text=op.text, anchor="nw", font=m.font(op.font), fill="#111")
        elif op.kind == "dash":
            canvas.create_line(x, y, x0 + op.x2, y, dash=(4, 3), fill="#666")
        elif op.kind == "line":
            canvas.create_line(x, y, x0 + op.x2, y, width=2, fill="#111")
        elif op.kind == "rect":
            canvas.create_rectangle(x, y, x0 + op.x2, y0 + op.y2, outline="#111")
        elif op.kind == "image":
            photo = ImageTk.PhotoImage(op.image.resize((op.x2, op.y2)))
            keep.append(photo)
            canvas.create_image(x, y, image=photo, anchor="nw")
    return keep


class ReceiptPreview(ModalDialog):
    def __init__(self, parent: tk.Misc, blocks: list[RL.Block], paper_mm: int = 80, title: str = "ใบเสร็จ",
                 extra: str = "", on_print: Callable[[], None] | None = None) -> None:
        super().__init__(parent, title, padding=C.PAD_M)
        width = 360 if paper_mm >= 80 else 250
        dpi = width / ((72 if paper_mm >= 80 else 48) / 25.4)
        m = TkMeasure(self, dpi)
        ops, h = RL.layout(blocks, width, dpi, m)
        pad = 16
        view_h = min(h + pad * 2, max(300, self.winfo_screenheight() - 260))
        wrap = tb.Frame(self.body)
        wrap.pack(fill="both", expand=True)
        canvas = tk.Canvas(wrap, width=width + pad * 2, height=view_h, bg="white", highlightthickness=1,
                           highlightbackground="#ccc", scrollregion=(0, 0, width + pad * 2, h + pad * 2))
        canvas.pack(side="left", fill="both", expand=True)
        if h + pad * 2 > view_h:
            sb = tb.Scrollbar(wrap, orient="vertical", command=canvas.yview)
            sb.pack(side="right", fill="y")
            canvas.configure(yscrollcommand=sb.set)
            canvas.bind("<MouseWheel>", lambda e: canvas.yview_scroll(-1 * (e.delta // 120), "units"))
        self._keep = draw(canvas, ops, m, pad, pad)
        if extra:
            tb.Label(self.body, text=extra, font=FONTS.small, bootstyle="danger", wraplength=width + pad * 2,
                     justify="left").pack(anchor="w", pady=(C.PAD_S, 0))
        bar = tb.Frame(self.body)
        bar.pack(fill="x", pady=(C.PAD_S, 0))
        tb.Button(bar, text="ปิด (Esc)", bootstyle="light", command=self.cancel).pack(side="right")
        if on_print:
            def do_print() -> None:
                on_print()
                self.ok()
            tb.Button(bar, text="🖨 พิมพ์ (P)", bootstyle="info", command=do_print).pack(side="right", padx=C.PAD_S)
            self.bind("<p>", lambda e: do_print())
