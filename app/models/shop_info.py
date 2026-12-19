"""ข้อมูลร้าน/ภาษีที่ต้องตรงกันทุกเครื่อง — เก็บในฐานข้อมูล (settings: shop.*)

เดิมอยู่ใน config.ini ของแต่ละเครื่อง → ร้านหลายเครื่องอาจออกใบเสร็จที่ชื่อ/เลขภาษีไม่ตรงกัน
ตอนเชื่อมต่อ: ถ้า DB ยังไม่มี → คัดลอกจาก config.ini ขึ้น DB ครั้งแรก, ถ้ามีแล้ว → DB ชนะ (เขียนทับค่าในเครื่อง)
config.ini ยังเก็บสำเนาไว้ (ให้หน้าจอ login แสดงชื่อร้านได้ก่อนต่อ DB)
"""
from __future__ import annotations

import base64
import io
import logging

from app.config import ShopConfig
from app.models import setting

log = logging.getLogger(__name__)

SHARED = ("name", "legal_name", "branch", "address", "phone", "tax_id", "vat_enabled", "vat_rate",
          "receipt_footer", "promptpay_id", "promptpay_name", "currency")
PREFIX = "shop."
LOGO_KEY = "shop.logo_png"
LOGO_MAX_PX = 360


def _encode(v: object) -> str:
    if isinstance(v, bool):
        return "1" if v else "0"
    if isinstance(v, float):
        return f"{v:g}"
    return str(v)


def save(shop: ShopConfig) -> None:
    for k in SHARED:
        setting.set(PREFIX + k, _encode(getattr(shop, k)))


def sync(shop: ShopConfig) -> bool:
    """เรียกหลังต่อ DB: คืน True ถ้าค่าในเครื่องถูกเปลี่ยนตาม DB (ควร cfg.save())"""
    if setting.get(PREFIX + "name") is None:
        save(shop)
        return False
    changed = False
    for k in SHARED:
        raw = setting.get(PREFIX + k)
        if raw is None:
            continue
        cur = getattr(shop, k)
        new: object
        if isinstance(cur, bool):
            new = raw == "1"
        elif isinstance(cur, float):
            try:
                new = float(raw)
            except ValueError:
                continue
        else:
            new = raw
        if new != cur:
            setattr(shop, k, new)
            changed = True
    return changed


def vat_registered(shop: ShopConfig) -> bool:
    """ร้านจดทะเบียน VAT (ออกใบกำกับภาษีได้) = เปิด VAT + มีเลขผู้เสียภาษี 13 หลัก"""
    digits = "".join(c for c in shop.tax_id if c.isdigit())
    return bool(shop.vat_enabled and shop.vat_rate > 0 and len(digits) == 13)


def seller_name(shop: ShopConfig) -> str:
    return shop.legal_name.strip() or shop.name.strip()


# ------------------------------------------------------------------ โลโก้
def set_logo(path: str | None) -> None:
    """เก็บโลโก้เป็น PNG ขาวดำ/เทา ย่อแล้วในฐานข้อมูล (ทุกเครื่องใช้รูปเดียวกัน) — None = ลบ"""
    if not path:
        setting.set(LOGO_KEY, "")
        return
    from PIL import Image

    with Image.open(path) as im:
        im = im.convert("RGBA")
        bg = Image.new("RGBA", im.size, (255, 255, 255, 255))
        bg.alpha_composite(im)
        img = bg.convert("L")
        img.thumbnail((LOGO_MAX_PX, LOGO_MAX_PX))
        for _ in range(4):           # settings.setting_value เป็น TEXT (64KB) — ย่อจนพอดี
            buf = io.BytesIO()
            img.save(buf, "PNG", optimize=True)
            data = base64.b64encode(buf.getvalue()).decode()
            if len(data) < 60000:
                break
            img = img.resize((img.width * 3 // 4, img.height * 3 // 4))
        else:
            from app.errors import ValidationError
            raise ValidationError("รูปโลโก้ซับซ้อนเกินไป ลองใช้รูปที่เรียบง่ายกว่านี้")
    setting.set(LOGO_KEY, data)


def logo_png() -> bytes | None:
    try:
        data = setting.get(LOGO_KEY) or ""
        return base64.b64decode(data) if data else None
    except Exception:
        log.warning("bad logo data", exc_info=True)
        return None


def logo_image():  # -> PIL.Image.Image | None
    raw = logo_png()
    if not raw:
        return None
    from PIL import Image

    return Image.open(io.BytesIO(raw)).convert("L")
