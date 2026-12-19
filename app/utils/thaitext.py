"""จำนวนเงินเป็นตัวหนังสือภาษาไทย (บาทถ้วน) + คำนวณ VAT แบบราคารวมภาษี"""
from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal

_DIGITS = ["", "หนึ่ง", "สอง", "สาม", "สี่", "ห้า", "หก", "เจ็ด", "แปด", "เก้า"]
_PLACES = ["", "สิบ", "ร้อย", "พัน", "หมื่น", "แสน"]
CENT = Decimal("0.01")


def _below_million(n: int, has_higher: bool) -> str:
    """0..999999 — has_higher: มีหลักที่สูงกว่านี้ (ใช้ตัดสิน 'เอ็ด')"""
    s = str(n)
    out = []
    for i, ch in enumerate(s):
        d = int(ch)
        place = len(s) - i - 1
        if d == 0:
            continue
        if place == 1:
            out.append({1: "", 2: "ยี่"}.get(d, _DIGITS[d]) + "สิบ")
        elif place == 0 and d == 1 and (n > 1 or has_higher):
            out.append("เอ็ด")
        else:
            out.append(_DIGITS[d] + _PLACES[place])
    return "".join(out)


def _number_words(n: int) -> str:
    if n == 0:
        return "ศูนย์"
    groups = []
    while n:
        groups.append(n % 1_000_000)
        n //= 1_000_000
    words = ""
    for idx in range(len(groups) - 1, -1, -1):
        g = groups[idx]
        higher = any(groups[idx + 1:])
        if g:
            words += _below_million(g, higher)
        if idx:
            words += "ล้าน"
    return words


def baht_text(amount: Decimal | int | float | str) -> str:
    """Decimal('500') → 'ห้าร้อยบาทถ้วน', Decimal('21.25') → 'ยี่สิบเอ็ดบาทยี่สิบห้าสตางค์'"""
    value = Decimal(str(amount)).quantize(CENT, ROUND_HALF_UP)
    neg = value < 0
    value = abs(value)
    baht = int(value)
    satang = int((value - baht) * 100)
    text = ""
    if baht or not satang:
        text = _number_words(baht) + "บาท"
    text += _number_words(satang) + "สตางค์" if satang else "ถ้วน"
    return ("ลบ" if neg else "") + text


def vat_inclusive(amount: Decimal, rate: Decimal | float) -> tuple[Decimal, Decimal]:
    """ราคารวม VAT → (VAT, ราคาก่อน VAT)  เช่น 500 @7% → (32.71, 467.29)"""
    r = Decimal(str(rate))
    total = Decimal(amount).quantize(CENT, ROUND_HALF_UP)
    if r <= 0:
        return Decimal("0.00"), total
    vat = (total * r / (Decimal(100) + r)).quantize(CENT, ROUND_HALF_UP)
    return vat, total - vat
