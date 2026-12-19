"""ข้อมูลตั้งต้นตอนเปิดใช้ครั้งแรก (admin + หมวด + เมนูตัวอย่าง) — ลบ/แก้ได้ในหน้าจัดการเมนู"""
from __future__ import annotations

import logging
from decimal import Decimal

from app.database import get_db
from app.models import category, product, user
from app.models.category import Category
from app.models.product import Product, ProductOption

log = logging.getLogger(__name__)

_SIZE = [("S", "0"), ("M", "10"), ("L", "20")]
_SWEET = [("หวานปกติ", "0"), ("หวานน้อย", "0"), ("หวานมาก", "0"), ("ไม่หวาน", "0")]
_TOPPING = [("เพิ่มช็อต", "15"), ("วิปครีม", "10"), ("ไข่มุก", "10")]


def drink_options(toppings: bool = True) -> list[ProductOption]:
    opts = [ProductOption(None, "size", n, Decimal(d)) for n, d in _SIZE]
    opts += [ProductOption(None, "sweetness", n, Decimal(d)) for n, d in _SWEET]
    if toppings:
        opts += [ProductOption(None, "topping", n, Decimal(d)) for n, d in _TOPPING]
    return opts


def seed_if_empty() -> None:
    created_admin = user.ensure_default_admin()
    if created_admin:
        log.info("Default admin created")
    if get_db().scalar("SELECT COUNT(*) FROM categories"):
        return
    coffee = category.save(Category(None, "กาแฟ", 1))
    tea = category.save(Category(None, "ชา", 2))
    bakery = category.save(Category(None, "เบเกอรี่", 3))
    samples = [
        (coffee, "อเมริกาโน่ ☕", "45", "12", True, None),
        (coffee, "ลาเต้", "55", "16", True, None),
        (coffee, "คาปูชิโน่", "55", "16", True, None),
        (coffee, "มอคค่า", "60", "18", True, None),
        (tea, "ชาไทย 🧋", "45", "10", True, None),
        (tea, "ชาเขียวนม", "50", "12", True, None),
        (tea, "ชามะนาว 🍋", "40", "8", False, None),
        (bakery, "ครัวซองต์ 🥐", "65", "25", None, "8850000000011"),
        (bakery, "บราวนี่", "55", "20", None, "8850000000028"),
        (bakery, "ชีสเค้ก 🍰", "85", "35", None, "8850000000035"),
    ]
    for cat_id, name, price, cost, toppings, barcode in samples:
        p = Product(id=None, category_id=cat_id, name=name, price=Decimal(price), cost=Decimal(cost),
                    barcode=barcode, track_stock=barcode is not None, min_stock=Decimal(5))
        if toppings is not None:
            p.options = drink_options(toppings)
        product.save(p)
    log.info("Sample menu seeded")
