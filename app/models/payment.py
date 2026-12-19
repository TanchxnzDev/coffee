"""การชำระเงิน: คำนวณยอดสุทธิ เงินทอน และตรวจความถูกต้องก่อนบันทึกบิล"""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from app.constants import PAYMENT_METHODS
from app.errors import ValidationError
from app.utils.formatting import D, money


@dataclass
class Payment:
    method: str            # cash | qr | card
    total: Decimal         # ยอดก่อนส่วนลด
    discount: Decimal
    received: Decimal

    @property
    def grand_total(self) -> Decimal:
        return D(self.total - self.discount)

    @property
    def change(self) -> Decimal:
        return D(self.received - self.grand_total) if self.method == "cash" else Decimal("0.00")


def make_payment(method: str, total: Decimal, discount: Decimal = Decimal(0),
                 received: Decimal | None = None) -> Payment:
    """สร้าง + ตรวจสอบการชำระเงิน (QR/บัตร ถือว่ารับเท่ายอดพอดี)"""
    if method not in PAYMENT_METHODS:
        raise ValidationError("กรุณาเลือกวิธีชำระเงิน")
    total, discount = D(total), D(discount)
    if discount < 0:
        raise ValidationError("ส่วนลดต้องไม่ติดลบ")
    if discount > total:
        raise ValidationError("ส่วนลดมากกว่ายอดขาย")
    grand = D(total - discount)
    if method == "cash":
        rec = D(received if received is not None else grand)
        if rec < grand:
            raise ValidationError(f"รับเงินไม่พอ ขาดอีก {money(grand - rec)}")
    else:
        rec = grand
    return Payment(method=method, total=total, discount=discount, received=rec)


def quick_cash_amounts(grand_total: Decimal) -> list[Decimal]:
    """ปุ่มลัดจำนวนเงินที่ลูกค้ามักยื่นให้ เช่น ยอด 65 → 65, 100, 500, 1000"""
    g = D(grand_total)
    out: list[Decimal] = [g]
    for note in (20, 50, 100, 500, 1000):
        n = Decimal(note)
        if n > g and n not in out:
            out.append(n)
    return out[:5]
