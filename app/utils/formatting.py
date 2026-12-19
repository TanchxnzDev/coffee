"""ฟังก์ชันจัดรูปแบบเงิน/วันที่/ตัวเลข"""
from __future__ import annotations

import unicodedata
from datetime import date, datetime
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Any

from app.errors import ValidationError

_CURRENCY = "฿"
TWO = Decimal("0.01")

THAI_MONTHS = ["", "ม.ค.", "ก.พ.", "มี.ค.", "เม.ย.", "พ.ค.", "มิ.ย.",
               "ก.ค.", "ส.ค.", "ก.ย.", "ต.ค.", "พ.ย.", "ธ.ค."]


def set_currency(symbol: str) -> None:
    global _CURRENCY
    _CURRENCY = symbol or "฿"


def D(value: Any) -> Decimal:
    """แปลงเป็น Decimal 2 ตำแหน่ง (ใช้กับเงินทุกที่ เลี่ยง float ปัดเศษเพี้ยน)"""
    if isinstance(value, Decimal):
        d = value
    elif value is None or value == "":
        d = Decimal(0)
    else:
        d = Decimal(str(value))
    return d.quantize(TWO, rounding=ROUND_HALF_UP)


def parse_money(text: str, field: str = "จำนวนเงิน", allow_negative: bool = False) -> Decimal:
    cleaned = str(text).replace(",", "").replace(_CURRENCY, "").strip()
    if cleaned == "":
        return Decimal("0.00")
    try:
        value = D(cleaned)
    except (InvalidOperation, ValueError):
        raise ValidationError(f"{field} ต้องเป็นตัวเลข") from None
    if value < 0 and not allow_negative:
        raise ValidationError(f"{field} ต้องไม่ติดลบ")
    return value


def parse_qty(text: str, field: str = "จำนวน", allow_negative: bool = False) -> Decimal:
    return parse_money(text, field, allow_negative)


def money(value: Any, symbol: bool = True) -> str:
    s = f"{D(value):,.2f}"
    return f"{_CURRENCY}{s}" if symbol else s


def qty(value: Any) -> str:
    d = Decimal(str(value or 0))
    return f"{d:,.0f}" if d == d.to_integral_value() else f"{d:,.2f}"


def thai_date(d: date | datetime) -> str:
    return f"{d.day} {THAI_MONTHS[d.month]} {d.year + 543}"


def thai_datetime(d: datetime) -> str:
    return f"{thai_date(d)} {d:%H:%M}"


def display_width(text: str) -> int:
    """ความกว้างตอนพิมพ์: สระบน/ล่างและวรรณยุกต์ภาษาไทยไม่กินที่"""
    return sum(0 if unicodedata.combining(ch) or ch in "\u0e31\u0e34\u0e35\u0e36\u0e37\u0e38\u0e39\u0e3a\u0e47\u0e48\u0e49\u0e4a\u0e4b\u0e4c\u0e4d\u0e4e" else 1
               for ch in text)


def pad_right(text: str, width: int) -> str:
    return text + " " * max(0, width - display_width(text))


def pad_left(text: str, width: int) -> str:
    return " " * max(0, width - display_width(text)) + text
