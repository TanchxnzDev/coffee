"""ปืนบาร์โค้ดยิงตอนแป้นพิมพ์ค้างภาษาไทย (เกษมณี)"""
from __future__ import annotations

import pytest

from app.services.barcode import _US_TO_THAI, from_thai_layout


def as_thai(code: str) -> str:
    """จำลองปืน: กดแป้นตามตำแหน่งของ code ขณะที่ Windows ใช้แป้นไทย"""
    return "".join(_US_TO_THAI[c] for c in code)


@pytest.mark.parametrize("code", ["8850000000011", "0123456789", "4901234567894", "00012345",
                                  "ABC-123", "sku-9.5", "2323", "3", "0000"])
def test_round_trip(code):
    assert from_thai_layout(as_thai(code)) == code


def test_every_digit_has_a_unique_key():
    thai = [_US_TO_THAI[d] for d in "0123456789"]
    assert len(set(thai)) == 10
    assert as_thai("8850000000011") == "คคถ" + "จ" * 8 + "ๅๅ"


@pytest.mark.parametrize("text", ["", "8850000000011", "ลาเต้เย็น", "คาปูชิโน่ 49", "abc"])
def test_not_a_thai_layout_scan(text):
    # ค่าที่ไม่ได้มาจากแป้นไทย หรือมีตัวที่แป้นไทยพิมพ์ไม่ได้ (เว้นวรรค/เลขอารบิก) → ไม่แปลง
    assert from_thai_layout(text) is None


def test_lookup_falls_back_to_thai_layout(db):
    from app.models import product

    p = product.find_by_barcode("8850000000011")
    assert p is not None
    assert product.find_by_barcode(as_thai("8850000000011")).id == p.id
    assert product.find_by_barcode(as_thai("9999999999999")) is None


def test_exact_match_wins(db):
    from app.models import product
    from decimal import Decimal

    from app.models.product import Product

    # ถ้ามีสินค้าที่บาร์โค้ดเป็นตัวที่แป้นไทยพิมพ์ออกมาจริงๆ ต้องเจอตัวนั้นก่อน ไม่แปลง
    cat = product.find_by_barcode("8850000000011").category_id
    pid = product.save(Product(None, cat, "ทดสอบสแลช", Decimal("10"), barcode="/-/-"))
    assert product.find_by_barcode("/-/-").id == pid
