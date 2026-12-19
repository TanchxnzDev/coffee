from decimal import Decimal

import pytest

from app.utils.thaitext import baht_text, vat_inclusive


@pytest.mark.parametrize("amount, text", [
    ("0", "ศูนย์บาทถ้วน"),
    ("1", "หนึ่งบาทถ้วน"),
    ("10", "สิบบาทถ้วน"),
    ("11", "สิบเอ็ดบาทถ้วน"),
    ("20", "ยี่สิบบาทถ้วน"),
    ("21", "ยี่สิบเอ็ดบาทถ้วน"),
    ("101", "หนึ่งร้อยเอ็ดบาทถ้วน"),
    ("500", "ห้าร้อยบาทถ้วน"),
    ("1250.50", "หนึ่งพันสองร้อยห้าสิบบาทห้าสิบสตางค์"),
    ("0.25", "ยี่สิบห้าสตางค์"),
    ("0.01", "หนึ่งสตางค์"),
    ("21.21", "ยี่สิบเอ็ดบาทยี่สิบเอ็ดสตางค์"),
    ("1000000", "หนึ่งล้านบาทถ้วน"),
    ("1000001.25", "หนึ่งล้านเอ็ดบาทยี่สิบห้าสตางค์"),
    ("11000000", "สิบเอ็ดล้านบาทถ้วน"),
    ("21500000", "ยี่สิบเอ็ดล้านห้าแสนบาทถ้วน"),
    ("123456789.99", "หนึ่งร้อยยี่สิบสามล้านสี่แสนห้าหมื่นหกพันเจ็ดร้อยแปดสิบเก้าบาทเก้าสิบเก้าสตางค์"),
])
def test_baht_text(amount, text):
    assert baht_text(Decimal(amount)) == text


def test_vat_inclusive_matches_sample():
    assert vat_inclusive(Decimal("500"), 7) == (Decimal("32.71"), Decimal("467.29"))
    vat, base = vat_inclusive(Decimal("59.00"), 7)
    assert vat + base == Decimal("59.00") and vat == Decimal("3.86")
    assert vat_inclusive(Decimal("100"), 0) == (Decimal("0.00"), Decimal("100.00"))
