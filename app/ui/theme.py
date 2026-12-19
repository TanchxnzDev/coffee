"""ตั้งค่า font/สไตล์ของทั้งแอป (เรียกครั้งเดียวหลังสร้าง Window)

หมายเหตุ ttkbootstrap 2.x: ถ้าส่ง style= คู่กับ bootstyle= ตัว bootstyle จะทับ style
ปุ่มใหญ่จึงใช้ style="Big.<สี>.TButton" อย่างเดียว (สร้างไว้ใน setup_theme)
"""
from __future__ import annotations

import tkinter.font as tkfont
from dataclasses import dataclass

import ttkbootstrap as tb

from app import constants as C


@dataclass
class Fonts:
    family: str = "Segoe UI"

    @property
    def small(self) -> tuple[str, int]:
        return (self.family, C.FONT_SIZE_SMALL)

    @property
    def body(self) -> tuple[str, int]:
        return (self.family, C.FONT_SIZE_BODY)

    @property
    def body_bold(self) -> tuple[str, int, str]:
        return (self.family, C.FONT_SIZE_BODY, "bold")

    @property
    def large(self) -> tuple[str, int, str]:
        return (self.family, C.FONT_SIZE_LARGE, "bold")

    @property
    def title(self) -> tuple[str, int, str]:
        return (self.family, C.FONT_SIZE_TITLE, "bold")

    @property
    def huge(self) -> tuple[str, int, str]:
        return (self.family, C.FONT_SIZE_HUGE, "bold")


FONTS = Fonts()
BUTTON_COLORS = ("primary", "secondary", "success", "info", "warning", "danger", "light", "dark")


def setup_theme(root: tb.Window) -> None:
    available = set(tkfont.families(root))
    FONTS.family = next((f for f in C.FONT_CANDIDATES if f in available), "TkDefaultFont")

    for name in ("TkDefaultFont", "TkTextFont", "TkMenuFont", "TkHeadingFont"):
        try:
            tkfont.nametofont(name).configure(family=FONTS.family, size=C.FONT_SIZE_BODY)
        except Exception:
            pass

    style = root.style
    style.configure(".", font=FONTS.body)
    style.configure("TButton", font=FONTS.body, padding=(C.PAD_M, C.PAD_S))
    linespace = tkfont.Font(root=root, font=FONTS.body).metrics("linespace")
    style.configure("Treeview", font=FONTS.body, rowheight=max(34, int(linespace * 1.6)))   # ตาม DPI จริง
    style.configure("Treeview.Heading", font=FONTS.body_bold)
    style.configure("TNotebook.Tab", font=FONTS.body, padding=(C.PAD_M, C.PAD_S))

    # สร้าง style พื้นฐานของแต่ละสีก่อน แล้วค่อยแตก Big.* / Card.* / Nav.*
    holder = tb.Frame(root)
    for color in BUTTON_COLORS:
        tb.Button(holder, bootstyle=color)
        tb.Button(holder, bootstyle=f"{color}-outline")
    holder.destroy()
    for color in BUTTON_COLORS:
        style.configure(f"Big.{color}.TButton", font=FONTS.large, padding=(C.PAD_M, C.PAD_M))
        style.configure(f"Card.{color}.Outline.TButton", font=FONTS.body, padding=(C.PAD_S, C.PAD_S))
        style.configure(f"Nav.{color}.TButton", font=FONTS.body_bold, padding=(C.PAD_M, C.PAD_S))
        style.configure(f"Nav.{color}.Outline.TButton", font=FONTS.body_bold, padding=(C.PAD_M, C.PAD_S))


def big(color: str) -> str:
    return f"Big.{color}.TButton"


def card(color: str = "primary") -> str:
    return f"Card.{color}.Outline.TButton"


def nav(color: str = "primary", active: bool = False) -> str:
    return f"Nav.{color}.TButton" if active else f"Nav.{color}.Outline.TButton"
