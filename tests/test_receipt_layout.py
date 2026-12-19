"""ตัดบรรทัด/วางใบเสร็จ — ใช้ตัววัดปลอม (1 ตัวอักษรที่กินที่ = 10px, สระบน/ล่างไม่กินที่)"""
from __future__ import annotations

import types
from datetime import datetime
from decimal import Decimal as D

from app.config import ShopConfig
from app.utils import receipt_layout as RL

_ZERO = set("ัิีึืฺุู็่้๊๋์ํ๎")


class FakeMeasure:
    def width(self, text, font):
        return sum(0 if c in _ZERO else 10 for c in text)

    def height(self, font):
        return 20


def test_wrap_never_strands_marks_or_leading_vowels():
    text = "ครัวซองต์อัลมอนด์ไส้ช็อกโกแลตเข้มข้นพิเศษ"
    for w in range(60, 260, 10):
        lines = RL.wrap(text, RL.Font(9), w, FakeMeasure())
        assert "".join(lines) == text
        for ln in lines:
            assert ln[0] not in RL._NO_BREAK_BEFORE, (w, lines)
            assert ln[-1] not in RL._NO_BREAK_AFTER, (w, lines)


def test_wrap_prefers_syllable_start():
    lines = RL.wrap("ช็อกโกแลตเข้มข้นพิเศษ", RL.Font(9), 120, FakeMeasure())
    assert lines[1].startswith("เข้ม") or lines[0].endswith("แลต"), lines


def test_wrap_prefers_spaces():
    assert RL.wrap("ลาเต้เย็น ใหญ่ หวานน้อย", RL.Font(9), 120, FakeMeasure()) == ["ลาเต้เย็น ใหญ่", "หวานน้อย"]


def _order(**kw):
    it = types.SimpleNamespace(product_name="ลาเต้", quantity=2, unit_price=D("65"), subtotal=D("130"),
                               options_text="")
    base = dict(order_no="261220-0001", completed_at=datetime(2026, 12, 20, 9, 0), created_at=None,
                username="a", status="completed", items=[it], total=D("130"), discount=D("0"),
                grand_total=D("130"), payment_method="cash", received=D("200"), change_amount=D("70"))
    base.update(kw)
    return types.SimpleNamespace(**base)


def _texts(blocks):
    return " | ".join(f"{b.a} {b.b} {b.c}" for b in blocks)


def test_vat_registered_receipt_is_abbreviated_tax_invoice(db):
    shop = ShopConfig(name="ร้าน", tax_id="0105500000001", vat_enabled=True, vat_rate=7.0)
    t = _texts(RL.receipt_blocks(_order(), shop, pos_reg_no="E123"))
    assert "ใบกำกับภาษีอย่างย่อ" in t and "0105500000001" in t and "E123" in t
    assert "VAT INCLUDED" in t and "฿8.50" in t          # 130 → VAT 8.50


def test_non_vat_receipt_has_no_tax_wording(db):
    shop = ShopConfig(name="ร้าน", tax_id="", vat_enabled=True)
    t = _texts(RL.receipt_blocks(_order(), shop))
    assert "ใบเสร็จรับเงิน" in t and "ภาษี" not in t


def test_layout_fits_width(db):
    shop = ShopConfig(name="ร้าน", tax_id="0105500000001")
    ops, h = RL.layout(RL.receipt_blocks(_order(status="voided"), shop, reprint=True), 300, 203, FakeMeasure())
    assert h > 0
    for op in ops:
        if op.kind == "text":
            assert op.x >= 0 and op.x + FakeMeasure().width(op.text, op.font) <= 300, op.text
