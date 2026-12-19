"""QR พร้อมเพย์ ตามมาตรฐาน Thai QR Payment (EMVCo Merchant-Presented QR)

โครงสร้าง payload (แต่ละช่อง = ID 2 หลัก + ความยาว 2 หลัก + ค่า):
  00 รูปแบบ payload = "01"
  01 วิธีใช้ = "11" (QR ถาวร ไม่มียอด) / "12" (QR ครั้งเดียว มียอด)
  29 ข้อมูลพร้อมเพย์:
       00 AID = "A000000677010111"
       01 เบอร์มือถือ (0066 + เบอร์ไม่มี 0 นำหน้า, 13 หลัก)
       02 เลขบัตรประชาชน / นิติบุคคล (13 หลัก)
       03 e-Wallet ID (15 หลัก)
  58 ประเทศ = "TH"
  53 สกุลเงิน = "764" (บาท)
  54 ยอดเงิน (ถ้ามี) เช่น "65.00"
  63 CRC16-CCITT (poly 0x1021, init 0xFFFF) คำนวณรวม "6304" ด้วย

หมายเหตุ: QR นี้ไม่ยืนยันเงินเข้าอัตโนมัติ (ต้องดูแจ้งเตือนจากแอปธนาคาร)
"""
from __future__ import annotations

import re
from decimal import Decimal

from PIL import Image

from app.errors import ValidationError

AID_PROMPTPAY = "A000000677010111"


def _field(tag: str, value: str) -> str:
    return f"{tag}{len(value):02d}{value}"


def crc16(data: str) -> str:
    crc = 0xFFFF
    for byte in data.encode("ascii"):
        crc ^= byte << 8
        for _ in range(8):
            crc = ((crc << 1) ^ 0x1021) if crc & 0x8000 else (crc << 1)
            crc &= 0xFFFF
    return f"{crc:04X}"


def normalize_id(promptpay_id: str) -> tuple[str, str]:
    """คืนค่า (sub-tag, ค่า) ของ ID พร้อมเพย์ และตรวจรูปแบบ"""
    digits = re.sub(r"\D", "", promptpay_id or "")
    if len(digits) == 10 and digits.startswith("0"):
        return "01", "0066" + digits[1:]          # เบอร์มือถือ
    if len(digits) == 13:
        return "02", digits                        # เลขบัตรประชาชน / เลขนิติบุคคล
    if len(digits) == 15:
        return "03", digits                        # e-Wallet
    raise ValidationError("เลขพร้อมเพย์ไม่ถูกต้อง\nใช้เบอร์มือถือ 10 หลัก, เลขบัตรประชาชน/นิติบุคคล 13 หลัก "
                          "หรือ e-Wallet 15 หลัก")


def payload(promptpay_id: str, amount: Decimal | float | str | None = None) -> str:
    sub_tag, value = normalize_id(promptpay_id)
    merchant = _field("00", AID_PROMPTPAY) + _field(sub_tag, value)
    parts = [
        _field("00", "01"),
        _field("01", "12" if amount is not None else "11"),
        _field("29", merchant),
        _field("58", "TH"),
        _field("53", "764"),
    ]
    if amount is not None:
        amt = Decimal(str(amount)).quantize(Decimal("0.01"))
        if amt <= 0:
            raise ValidationError("ยอดเงินสำหรับ QR ต้องมากกว่า 0")
        parts.append(_field("54", f"{amt:.2f}"))
    data = "".join(parts) + "6304"
    return data + crc16(data)


def mask_id(promptpay_id: str) -> str:
    """แสดงเลขพร้อมเพย์แบบปิดบางส่วน เช่น 081-xxx-5678"""
    d = re.sub(r"\D", "", promptpay_id or "")
    if len(d) == 10:
        return f"{d[:3]}-xxx-{d[-4:]}"
    if len(d) >= 13:
        return f"{d[:1]}-xxxx-xxxxx-{d[-3:-1]}-{d[-1]}" if len(d) == 13 else f"xxxx{d[-4:]}"
    return d


def qr_image(data: str, size: int = 360) -> Image.Image:
    """สร้างภาพ QR (PIL) ขนาดประมาณ size×size px"""
    import qrcode
    from qrcode.constants import ERROR_CORRECT_M

    qr = qrcode.QRCode(error_correction=ERROR_CORRECT_M, border=4, box_size=10)
    qr.add_data(data)
    qr.make(fit=True)
    img = qr.make_image(fill_color="black", back_color="white").get_image().convert("RGB")
    return img.resize((size, size), Image.Resampling.NEAREST)
