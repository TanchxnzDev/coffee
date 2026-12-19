"""สร้างใบเสร็จแบบข้อความ (ความกว้างตามเครื่องพิมพ์ 58mm/80mm) และสั่งพิมพ์ผ่านเครื่องพิมพ์ Windows

MVP: บันทึกเป็น .txt (UTF-8) แล้วสั่งพิมพ์ด้วย default printer
อนาคต: เพิ่ม driver ESC/POS สำหรับเครื่อง thermal ได้ที่ไฟล์นี้ไฟล์เดียว
"""
from __future__ import annotations

import logging
import os
from decimal import Decimal
from pathlib import Path

from app import constants as C
from app.config import ShopConfig
from app.errors import AppError
from app.models.order import Order
from app.utils.formatting import D, money, pad_left, pad_right, display_width, thai_datetime

log = logging.getLogger(__name__)


def _line(left: str, right: str, width: int) -> str:
    space = width - display_width(left) - display_width(right)
    if space < 1:
        return left + "\n" + pad_left(right, width)
    return left + " " * space + right


def _center(text: str, width: int) -> str:
    pad = max(0, (width - display_width(text)) // 2)
    return " " * pad + text


def build_receipt(order: Order, shop: ShopConfig, width: int = 32) -> str:
    sep = "-" * width
    out: list[str] = [_center(shop.name, width)]
    for extra in (shop.address, f"โทร {shop.phone}" if shop.phone else "",
                  f"เลขผู้เสียภาษี {shop.tax_id}" if shop.tax_id else ""):
        if extra:
            out.append(_center(extra, width))
    out += [sep, f"บิล {order.order_no}", thai_datetime(order.completed_at or order.created_at)]
    if order.username:
        out.append(f"พนักงาน {order.username}")
    if order.status == "voided":
        out.append(_center("*** ยกเลิกแล้ว ***", width))
    out.append(sep)
    for it in order.items:
        out.append(pad_right(it.product_name, width))
        out.append(_line(f"  {it.quantity} x {money(it.unit_price, symbol=False)}", money(it.subtotal, symbol=False), width))
    out.append(sep)
    out.append(_line("รวม", money(order.total, symbol=False), width))
    if order.discount > 0:
        out.append(_line("ส่วนลด", "-" + money(order.discount, symbol=False), width))
    out.append(_line("ยอดสุทธิ", money(order.grand_total), width))
    if shop.vat_enabled and shop.vat_rate > 0:
        rate = Decimal(str(shop.vat_rate))
        vat = D(order.grand_total * rate / (Decimal(100) + rate))
        out.append(_line(f"  (รวม VAT {shop.vat_rate:g}%)", money(vat, symbol=False), width))
    method = C.PAYMENT_METHODS.get(order.payment_method or "", "-")
    out.append(_line(method, money(order.received, symbol=False), width))
    if order.payment_method == "cash":
        out.append(_line("เงินทอน", money(order.change_amount, symbol=False), width))
    out.append(sep)
    if shop.receipt_footer:
        out.append(_center(shop.receipt_footer, width))
    return "\n".join(out) + "\n"


def save_receipt(order: Order, text: str) -> Path:
    C.RECEIPT_DIR.mkdir(parents=True, exist_ok=True)
    path = C.RECEIPT_DIR / f"{order.order_no}.txt"
    path.write_text(text, encoding="utf-8-sig")  # BOM ให้ Notepad อ่านภาษาไทยถูก
    return path


def print_file(path: Path) -> None:
    try:
        os.startfile(str(path), "print")  # type: ignore[attr-defined]
    except OSError as exc:
        log.error("print failed: %s", exc)
        raise AppError("สั่งพิมพ์ไม่สำเร็จ ตรวจสอบว่าเครื่องพิมพ์เปิดอยู่และตั้งเป็นเครื่องหลัก (Default printer)") from exc
