"""ใบเสร็จแบบกระดาษม้วน (58/80mm): เนื้อหา → วางตำแหน่ง → คำสั่งวาด

แยก 3 ชั้น เพื่อให้ "เครื่องพิมพ์จริง" กับ "ตัวอย่างบนจอ" ได้หน้าตาเดียวกัน:
1. receipt_blocks()  — ใบนี้มีอะไรบ้าง (ไม่รู้เรื่องขนาด/ฟอนต์)
2. layout()          — วางตำแหน่งด้วยตัววัดขนาดตัวอักษรของปลายทาง (Measurer) ตัดบรรทัดภาษาไทยไม่ให้สระหลุด
3. ปลายทางวาดตาม ops: winprint.py (GDI → เครื่องพิมพ์) / ui ReceiptCanvas (Tk Canvas)
ทั้งสองปลายทางใช้ระบบวาดตัวอักษรของ Windows → สระ/วรรณยุกต์ไทยวางถูกเหมือนกัน
"""
from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any, Protocol

from app import constants as C
from app.config import ShopConfig
from app.models import shop_info
from app.utils.formatting import money
from app.utils.thaitext import vat_inclusive

FONT_FAMILY = "Leelawadee UI"     # มีใน Windows 8/10/11 ทุกเครื่อง


@dataclass(frozen=True)
class Font:
    pt: float
    bold: bool = False


class Measurer(Protocol):
    def width(self, text: str, font: Font) -> int: ...
    def height(self, font: Font) -> int: ...


# ------------------------------------------------------------------ 1. เนื้อหา
@dataclass
class Block:
    kind: str                     # logo | center | pair | item | rule | total | gap
    a: str = ""
    b: str = ""
    c: str = ""
    font: Font = field(default_factory=lambda: Font(9))
    image: Any = None             # PIL image (logo)


def _fmt(v: Decimal) -> str:
    return money(v)


def receipt_blocks(order: Any, shop: ShopConfig, *, pos_reg_no: str = "", reprint: bool = False,
                   tax_invoice_no: str = "", small: bool = False) -> list[Block]:
    """order: models.order.Order (มี items) — small = กระดาษ 58mm"""
    s = -1 if small else 0
    body, sm, big, title = Font(9 + s), Font(8 + s), Font(13 + s, True), Font(10 + s, True)
    vat_reg = shop_info.vat_registered(shop)
    out: list[Block] = []
    logo = shop_info.logo_image()
    if logo is not None:
        out.append(Block("logo", image=logo))
    out.append(Block("center", shop.name, font=big))
    legal = shop_info.seller_name(shop)
    if vat_reg:
        out.append(Block("center", f"{legal} ({shop.branch})" if shop.branch else legal, font=sm))
    if shop.address:
        out.append(Block("center", shop.address, font=sm))
    if shop.phone:
        out.append(Block("center", f"โทร. {shop.phone}", font=sm))
    if vat_reg:
        out.append(Block("center", f"เลขประจำตัวผู้เสียภาษี {shop.tax_id}", font=sm))
        if pos_reg_no:
            out.append(Block("center", f"POS No. {pos_reg_no}", font=sm))
    out.append(Block("rule"))
    out.append(Block("center", "ใบกำกับภาษีอย่างย่อ / ใบเสร็จรับเงิน" if vat_reg else "ใบเสร็จรับเงิน", font=title))
    if reprint:
        out.append(Block("center", "(สำเนา)", font=sm))
    when = order.completed_at or order.created_at
    out.append(Block("pair", "เลขที่:", order.order_no, font=body))
    out.append(Block("pair", "วันที่:", f"{when:%d/%m/%Y %H:%M}", font=body))
    if order.username:
        out.append(Block("pair", "พนักงาน:", order.username, font=body))
    if order.status == "voided":
        out.append(Block("center", "*** ยกเลิกแล้ว (VOID) ***", font=title))
    out.append(Block("rule"))
    out.append(Block("pair", "รายการ", "รวม", font=Font(body.pt, True)))
    for it in order.items:
        name = it.product_name + (f" ({it.options_text})" if it.options_text else "")
        out.append(Block("item", name, f"{it.quantity} x {money(it.unit_price, symbol=False)}",
                         money(it.subtotal, symbol=False), font=body))
    out.append(Block("rule"))
    out.append(Block("pair", "รวมเป็นเงิน:", _fmt(order.total), font=body))
    if vat_reg or order.discount > 0:
        out.append(Block("pair", "ส่วนลด:", _fmt(order.discount), font=body))
    if vat_reg:
        rate = Decimal(str(shop.vat_rate))
        vat, base = vat_inclusive(order.grand_total, rate)
        out.append(Block("pair", "จำนวนเงินหลังหักส่วนลด:", _fmt(order.grand_total), font=body))
        out.append(Block("pair", "ราคาไม่รวมภาษีมูลค่าเพิ่ม:", _fmt(base), font=body))
        out.append(Block("pair", f"ภาษีมูลค่าเพิ่ม {rate.normalize():f}%:", _fmt(vat), font=body))
    out.append(Block("total", "รวมทั้งสิ้น", _fmt(order.grand_total), font=Font(12 + s, True)))
    if vat_reg:
        out.append(Block("center", "(ราคารวมภาษีมูลค่าเพิ่มแล้ว / VAT INCLUDED)", font=sm))
    if order.payment_method:
        out.append(Block("pair", C.PAYMENT_METHODS.get(order.payment_method, "-"),
                         _fmt(order.received), font=body))
        if order.payment_method == "cash":
            out.append(Block("pair", "เงินทอน", _fmt(order.change_amount), font=body))
    if tax_invoice_no:
        out.append(Block("rule"))
        out.append(Block("center", f"ออกใบกำกับภาษีเต็มรูปแล้ว เลขที่ {tax_invoice_no}", font=sm))
    out.append(Block("rule"))
    if shop.receipt_footer:
        out.append(Block("center", shop.receipt_footer, font=body))
    out.append(Block("gap", "24"))
    return out


# ------------------------------------------------------------------ 2. ตัดบรรทัด
# อักขระที่ต้องติดกับตัวหน้า (สระบน/ล่าง วรรณยุกต์ การันต์ ไม้ยมก) — ห้ามขึ้นบรรทัดใหม่ก่อนตัวพวกนี้
_NO_BREAK_BEFORE = set("ัิีึืฺุู็่้๊๋์ํ๎ำะาๅๆ")
_NO_BREAK_AFTER = set("เแโใไ")   # สระหน้า ต้องอยู่กับพยัญชนะตัวถัดไป


def _break_ok(text: str, i: int) -> bool:
    """ตัดก่อนตำแหน่ง i ได้ไหม"""
    return 0 < i < len(text) and text[i] not in _NO_BREAK_BEFORE and text[i - 1] not in _NO_BREAK_AFTER


_SYLLABLE_END = set("ะาำ์")


def _syllable_cut(text: str, cut: int, lookback: int = 10) -> int:
    """หาจุดตัดที่ไม่ผ่ากลางพยางค์ (ไม่มีพจนานุกรม — ใช้หลักง่าย ๆ):
    ก่อนสระหน้า (เ แ โ ใ ไ) หรือหลังตัวจบพยางค์ (ะ า ำ ์) ภายในระยะ lookback ตัว
    ไม่เจอ → ตัดที่จุดใกล้สุดที่ไม่แยกสระ/วรรณยุกต์ออกจากพยัญชนะ"""
    for i in range(cut, max(1, cut - lookback), -1):
        if _break_ok(text, i) and (text[i] in _NO_BREAK_AFTER or text[i - 1] in _SYLLABLE_END):
            return i
    while cut > 1 and not _break_ok(text, cut):
        cut -= 1
    return cut


def wrap(text: str, font: Font, max_w: int, m: Measurer) -> list[str]:
    lines: list[str] = []
    rest = text.strip()
    while rest:
        if m.width(rest, font) <= max_w:
            lines.append(rest)
            break
        # ความยาวมากสุดที่ยังพอดี
        lo, hi = 1, len(rest)
        while lo < hi:
            mid = (lo + hi + 1) // 2
            if m.width(rest[:mid], font) <= max_w:
                lo = mid
            else:
                hi = mid - 1
        cut = lo
        space = rest.rfind(" ", 0, cut + 1)
        if space > 0 and space >= cut // 2:
            cut = space
        else:
            cut = _syllable_cut(rest, cut)
        lines.append(rest[:cut].rstrip())
        rest = rest[cut:].lstrip()
    return lines or [""]


# ------------------------------------------------------------------ 3. วางตำแหน่ง
@dataclass
class Op:
    kind: str                 # text | line | dash | rect | image
    x: int
    y: int
    x2: int = 0
    y2: int = 0
    text: str = ""
    font: Font = field(default_factory=lambda: Font(9))
    image: Any = None


def layout(blocks: list[Block], width: int, dpi: float, m: Measurer) -> tuple[list[Op], int]:
    """คืน (คำสั่งวาด, ความสูงรวม) หน่วย = pixel ของปลายทาง"""
    px = dpi / 72.0
    gap = max(2, int(3 * px))
    ops: list[Op] = []
    y = 0
    for b in blocks:
        if b.kind == "logo" and b.image is not None:
            max_w = int(width * 0.4)
            max_h = int(48 * px)
            w, h = b.image.size
            scale = min(max_w / w, max_h / h)
            dw, dh = max(1, int(w * scale)), max(1, int(h * scale))
            ops.append(Op("image", (width - dw) // 2, y, dw, dh, image=b.image))
            y += dh + gap * 2
        elif b.kind == "center":
            for ln in wrap(b.a, b.font, width, m):
                ops.append(Op("text", max(0, (width - m.width(ln, b.font)) // 2), y, text=ln, font=b.font))
                y += m.height(b.font)
        elif b.kind == "pair":
            rw = m.width(b.b, b.font)
            left_lines = wrap(b.a, b.font, max(1, width - rw - gap * 2), m) if b.a else [""]
            for i, ln in enumerate(left_lines):
                if ln:
                    ops.append(Op("text", 0, y, text=ln, font=b.font))
                if i == len(left_lines) - 1 and b.b:
                    ops.append(Op("text", width - rw, y, text=b.b, font=b.font))
                y += m.height(b.font)
        elif b.kind == "item":
            for ln in wrap(b.a, b.font, width, m):
                ops.append(Op("text", 0, y, text=ln, font=b.font))
                y += m.height(b.font)
            ops.append(Op("text", int(12 * px), y, text=b.b, font=b.font))
            ops.append(Op("text", width - m.width(b.c, b.font), y, text=b.c, font=b.font))
            y += m.height(b.font)
        elif b.kind == "rule":
            y += gap
            ops.append(Op("dash", 0, y, width, y))
            y += gap * 2
        elif b.kind == "total":
            y += gap
            h = m.height(b.font) + gap * 4
            ops.append(Op("rect", 0, y, width - 1, y + h))
            ops.append(Op("line", 0, y + 1, width - 1, y + 1))     # เส้นบนหนา
            ty = y + (h - m.height(b.font)) // 2
            ops.append(Op("text", gap * 3, ty, text=b.a, font=b.font))
            ops.append(Op("text", width - gap * 3 - m.width(b.b, b.font), ty, text=b.b, font=b.font))
            y += h + gap * 2
        elif b.kind == "gap":
            y += int(int(b.a or "8") * px / 2)
    return ops, y
