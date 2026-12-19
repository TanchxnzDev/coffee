from __future__ import annotations

from decimal import Decimal
from pathlib import Path

from app.config import AppConfig, ShopConfig, _deobfuscate, _obfuscate
from app.database import split_sql
from app.models import order, product
from app.models.payment import make_payment
from app.services.barcode import BarcodeBuffer
from app.services.cart import Cart, CartItem
from app.utils import excel_io, receipt
from app.utils.formatting import display_width, money, parse_money


def test_barcode_buffer_detects_fast_typing():
    b = BarcodeBuffer(max_interval_ms=60, min_length=4)
    for i, ch in enumerate("885000"):
        b.feed(ch, now=1.0 + i * 0.01)
    assert b.finish(now=1.07) == "885000"
    # คนพิมพ์ช้า ๆ ไม่นับเป็นการสแกน
    for i, ch in enumerate("1234"):
        b.feed(ch, now=5.0 + i * 0.3)
    assert b.finish(now=6.3) is None


def test_money_and_thai_width():
    assert money(Decimal("1234.5")) == "฿1,234.50"
    assert parse_money("1,200") == Decimal("1200.00")
    assert display_width("น้ำ") == 2  # ไม้โทไม่กินที่


def test_password_obfuscation_roundtrip():
    assert _deobfuscate(_obfuscate("p@ss ไทย")) == "p@ss ไทย"


def test_config_roundtrip(tmp_path: Path):
    cfg = AppConfig.load(tmp_path / "config.ini")
    cfg.shop.name = "ร้านทดสอบ"
    cfg.app.sound_volume = 33
    cfg.save()
    again = AppConfig.load(tmp_path / "config.ini")
    assert again.shop.name == "ร้านทดสอบ" and again.app.sound_volume == 33
    import configparser
    parser = configparser.ConfigParser(interpolation=None)
    parser.read(tmp_path / "config.ini", encoding="utf-8")
    assert not any("password" in key for key in parser["database"])  # ไม่เก็บรหัสผ่านในไฟล์


def test_split_sql_ignores_comment_semicolons():
    assert split_sql("-- a; b\nSELECT 1;\n-- c;\nSELECT 2;") == ["SELECT 1", "SELECT 2"]


def test_receipt_layout(db):
    p = product.find_by_barcode("8850000000011")
    cart = Cart()
    cart.add(CartItem(p.id, p.name, p.price, p.cost, quantity=2))
    oid, _ = order.save_order(cart, None, "completed", make_payment("cash", cart.total, Decimal("10"), Decimal("200")))
    from app.config import AppConfig

    cfg = AppConfig()
    cfg.shop = ShopConfig(name="ร้านทดสอบ")
    blocks = receipt.blocks_for(order.get_order(oid), cfg)
    text = " | ".join(f"{b.a} {b.b} {b.c}" for b in blocks)
    assert "รวมทั้งสิ้น ฿120.00" in text and "เงินทอน ฿80.00" in text and "ส่วนลด: ฿10.00" in text
    assert receipt.paper_mm(cfg.app) == 58 and (cfg.app.receipt_width, cfg.app.paper_mm) == (32, 0)


def test_excel_roundtrip(db, tmp_path: Path):
    path = tmp_path / "menu.xlsx"
    n = excel_io.export_products(path)
    assert n == 10
    res = excel_io.import_products(path)
    assert res.created == 0 and res.updated == 10 and not res.errors
    latte = product.list_products(search="ลาเต้", with_options=True)[0]
    assert {o.option_name for o in latte.options_of("size")} == {"S", "M", "L"}
