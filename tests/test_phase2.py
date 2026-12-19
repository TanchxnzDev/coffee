"""Phase 2: QR พร้อมเพย์, จอลูกค้า (bus), ตรวจนับสต็อก, รายงานความเคลื่อนไหว, migration"""
from __future__ import annotations

from datetime import date, datetime, timedelta
from decimal import Decimal

import pytest

from app import migrations
from app.errors import ValidationError
from app.models import order, product, stock, stock_count
from app.models.payment import make_payment
from app.services import promptpay
from app.services.cart import Cart, CartItem
from app.services.display_bus import DisplayBus


# ------------------------------------------------------------------ PromptPay
def test_crc16_ccitt_check_value():
    assert promptpay.crc16("123456789") == "29B1"


def test_payload_matches_reference_vector():
    # ค่าอ้างอิงจาก library promptpay-qr (เบอร์ 000-000-0000, ไม่ระบุยอด)
    assert promptpay.payload("000-000-0000") == \
        "00020101021129370016A000000677010111011300660000000005802TH530376463048956"


def test_payload_with_amount_and_id_types():
    p = promptpay.payload("0812345678", Decimal("65"))
    assert "010212" in p and "011300668123456785" in p and "540565.00" in p
    assert p[-8:-4] == "6304" and promptpay.crc16(p[:-4]) == p[-4:]
    assert "0213" + "1234567890123" in promptpay.payload("1-2345-67890-12-3")
    assert "0315" + "123456789012345" in promptpay.payload("123456789012345")
    with pytest.raises(ValidationError):
        promptpay.payload("12345")
    with pytest.raises(ValidationError):
        promptpay.payload("0812345678", 0)


def test_qr_image_renders():
    img = promptpay.qr_image(promptpay.payload("0812345678", 10), 200)
    assert img.size == (200, 200)


def test_display_bus_isolates_broken_listener():
    b = DisplayBus()
    got = []
    b.subscribe(lambda e, d: 1 / 0)
    unsub = b.subscribe(lambda e, d: got.append((e, d)))
    b.publish("cart", total=1)
    unsub()
    b.publish("idle")
    assert got == [("cart", {"total": 1})] and b.last == ("idle", {})


# ------------------------------------------------------------------ stock count
def _tracked(db):
    croissant = product.find_by_barcode("8850000000011")
    brownie = product.find_by_barcode("8850000000028")
    stock.receive(croissant.id, Decimal("10"), "", None)
    stock.receive(brownie.id, Decimal("8"), "", None)
    return croissant, brownie


def test_due_logic():
    today = date(2026, 12, 19)
    assert stock_count.is_due("daily", None, today)
    assert not stock_count.is_due("daily", datetime(2026, 12, 19, 8), today)
    assert stock_count.is_due("daily", datetime(2026, 12, 18, 23), today)
    assert not stock_count.is_due("weekly", datetime(2026, 12, 14), today)
    assert stock_count.is_due("weekly", datetime(2026, 12, 12), today)
    assert not stock_count.is_due("none", None, today)


def test_count_flow_with_sale_during_count(db):
    croissant, brownie = _tracked(db)
    stock_count.set_frequency([croissant.id, brownie.id], "daily")
    assert {p.id for p in stock_count.due_products()} == {croissant.id, brownie.id}

    cid = stock_count.create_count("due", None)
    sc = stock_count.get_count(cid)
    assert sc.count_no.startswith("SC") and len(sc.items) == 2
    items = {i.product_id: i for i in sc.items}
    assert items[croissant.id].system_qty == Decimal("10.00")

    # ระหว่างนับ ขายครัวซองต์ไป 2 ชิ้น (ยอดในระบบเหลือ 8)
    cart = Cart()
    cart.add(CartItem(croissant.id, croissant.name, croissant.price, croissant.cost, quantity=2))
    order.save_order(cart, None, "completed", make_payment("card", cart.total))

    # นับได้ 9 (ตอนเริ่มนับมี 10 → หาย 1) / บราวนี่ไม่กรอก
    stock_count.set_counted(items[croissant.id].id, Decimal("9"), "แตก 1 ชิ้น")
    res = stock_count.complete(cid, None)
    assert res["adjusted"] == 1 and res["skipped"] == 1 and res["value"] == Decimal("-25.00")
    # 10 - 2 (ขาย) - 1 (ส่วนต่าง) = 7  — ยอดขายระหว่างนับไม่ถูกทับ
    assert product.get(croissant.id).stock_qty == Decimal("7.00")
    assert product.get(brownie.id).stock_qty == Decimal("8.00")
    assert stock.movements(croissant.id)[0].type == "count"

    # ใบที่ยืนยันแล้วแก้ไม่ได้ และนับแล้ววันนี้ → ครัวซองต์ไม่ถึงรอบ แต่บราวนี่ (ไม่ได้กรอก) ยังถึงรอบ
    with pytest.raises(ValidationError):
        stock_count.set_counted(items[croissant.id].id, Decimal("1"))
    assert {p.id for p in stock_count.due_products()} == {brownie.id}


def test_count_requires_entries_and_cancel(db):
    _tracked(db)
    cid = stock_count.create_count("all", None)
    with pytest.raises(ValidationError):
        stock_count.complete(cid, None)
    stock_count.cancel(cid, None)
    assert stock_count.get_count(cid).status == "cancelled"
    with pytest.raises(ValidationError):
        stock_count.create_count("weekly", None)  # ยังไม่มีสินค้ารอบ 7 วัน


def test_movement_summary(db):
    croissant, _ = _tracked(db)
    cart = Cart()
    cart.add(CartItem(croissant.id, croissant.name, croissant.price, croissant.cost, quantity=3))
    order.save_order(cart, None, "completed", make_payment("cash", cart.total))
    stock.use(croissant.id, Decimal("1"), "ชิม", None)
    today = date.today()
    row = next(r for r in stock_count.movement_summary(today, today) if r["product_id"] == croissant.id)
    assert (row["opening"], row["receive"], row["sell"], row["use"], row["closing"]) == \
        (Decimal("0.00"), Decimal("10.00"), Decimal("-3.00"), Decimal("-1.00"), Decimal("6.00"))
    # ดูเฉพาะพรุ่งนี้: ยกมา = คงเหลือ = 6 ไม่มีความเคลื่อนไหว
    tomorrow = today + timedelta(days=1)
    row2 = next(r for r in stock_count.movement_summary(tomorrow, tomorrow) if r["product_id"] == croissant.id)
    assert row2["opening"] == row2["closing"] == Decimal("6.00") and row2["sell"] == 0


# ------------------------------------------------------------------ migration
def test_migration_upgrades_v1_database(db):
    """จำลองฐานข้อมูลร้านเวอร์ชันแรก (ไม่มี count_frequency / type 'count') แล้วเปิดโปรแกรมใหม่"""
    db.execute("ALTER TABLE products DROP COLUMN count_frequency")
    db.execute("ALTER TABLE stock_movements MODIFY type ENUM('receive','use','adjust','sell','void') NOT NULL")
    db.execute("DELETE FROM settings WHERE setting_key = 'schema_version'")
    db.init_schema()  # schema.sql + migrations
    assert db.scalar("SELECT setting_value FROM settings WHERE setting_key='schema_version'") == str(migrations.LATEST)
    assert product.list_products()[0].count_frequency == "none"
    croissant = product.find_by_barcode("8850000000011")
    stock.receive(croissant.id, Decimal("5"), "", None)
    cid = stock_count.create_count("all", None)
    item = stock_count.get_count(cid).items[0]
    stock_count.set_counted(item.id, item.system_qty + 1)
    stock_count.complete(cid, None)  # ต้องใช้ type 'count' ได้หลัง migrate
    db.init_schema()  # รันซ้ำต้องไม่พัง
