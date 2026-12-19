"""งานเก็บก่อนขาย: stations/device_id, ตรวจเวอร์ชัน, migration v3, โฟลเดอร์อัปเดต"""
from __future__ import annotations

import json
from decimal import Decimal
from pathlib import Path

import pytest

from app import constants as C
from app import migrations, station
from app.config import AppConfig
from app.models import order, product, setting
from app.models.payment import make_payment
from app.services.cart import Cart, CartItem
from app.utils import updates


@pytest.fixture()
def cfg(tmp_path: Path) -> AppConfig:
    return AppConfig.load(tmp_path / "config.ini")


def test_station_register_is_stable_and_recorded(db, cfg, monkeypatch):
    sid = station.register(cfg)
    assert sid and len(cfg.app.device_id) == 32
    assert AppConfig.load(cfg.path).app.device_id == cfg.app.device_id   # เก็บใน config.ini
    assert station.register(cfg) == sid                                    # เปิดใหม่ = เครื่องเดิม
    station.rename("แคชเชียร์ 1")
    assert station.current_name() == "แคชเชียร์ 1"

    p = product.find_by_barcode("8850000000011")
    cart = Cart()
    cart.add(CartItem(p.id, p.name, p.price, p.cost))
    oid, _ = order.save_order(cart, None, "completed", make_payment("cash", cart.total))
    assert db.scalar("SELECT station_id FROM orders WHERE id=%s", (oid,)) == sid
    setting.audit(None, "test_action")
    assert db.scalar("SELECT station_id FROM audit_log WHERE action='test_action'") == sid
    monkeypatch.setattr(station, "_current_id", None)


def test_version_gate(db, monkeypatch):
    assert station.check_versions(migrations.LATEST).block == ""
    setting.set("schema_version", str(migrations.LATEST + 1))
    assert "อัปเดตโปรแกรม" in station.check_versions(migrations.LATEST).block
    setting.set("schema_version", str(migrations.LATEST))
    setting.set("app_version_max", "99.0.0")
    st = station.check_versions(migrations.LATEST)
    assert st.block == "" and "99.0.0" in st.warn
    setting.set("app_version_max", "0.1.0")
    station.check_versions(migrations.LATEST)
    assert setting.get("app_version_max") == C.APP_VERSION


def test_migration_v3_adds_station_columns(db):
    db.execute("ALTER TABLE orders DROP COLUMN station_id")
    db.execute("ALTER TABLE audit_log DROP COLUMN station_id")
    setting.set("schema_version", "2")
    db.init_schema()
    assert setting.get("schema_version") == str(migrations.LATEST)
    assert db.scalar("SELECT COUNT(*) FROM information_schema.COLUMNS WHERE TABLE_SCHEMA=DATABASE()"
                     " AND COLUMN_NAME='station_id' AND TABLE_NAME IN ('orders','audit_log')") == 2


def test_update_check(tmp_path: Path):
    assert updates.check("") is None
    assert updates.check(str(tmp_path)) is None                       # ยังไม่มี latest.json
    (tmp_path / "latest.json").write_text(json.dumps({"version": "9.9.9", "installer": "setup.exe",
                                                      "notes": "ใหม่", "force": True}), encoding="utf-8")
    assert updates.check(str(tmp_path)) is None                       # ไม่มีตัวติดตั้งจริง
    (tmp_path / "setup.exe").write_bytes(b"x")
    info = updates.check(str(tmp_path))
    assert info and info.version == "9.9.9" and info.force and info.notes == "ใหม่"
    assert "sha256" in info.error                                     # ไม่มีรหัสตรวจสอบ → ห้ามติดตั้ง
    (tmp_path / "latest.json").write_text(json.dumps({"version": C.APP_VERSION, "installer": "setup.exe"}),
                                          encoding="utf-8")
    assert updates.check(str(tmp_path)) is None                       # เวอร์ชันเท่ากัน = ไม่ต้องอัปเดต
    assert station.parse_version("1.10.0") > station.parse_version("1.9.3")
    _ = Decimal


# ------------------------------------------------------------------ 1.2.0: รหัสผ่าน
def test_default_admin_must_change_and_weak_passwords_rejected(db):
    from app.errors import ValidationError
    from app.models import user

    admin = user.authenticate("admin", "admin")
    assert admin and admin.must_change_password
    with pytest.raises(ValidationError):
        user.change_own_password(admin, "1234")
    with pytest.raises(ValidationError):
        user.change_own_password(admin, "admin")
    user.change_own_password(admin, "Latte#2026")
    again = user.authenticate("admin", "Latte#2026")
    assert again and not again.must_change_password
    assert user.authenticate("admin", "admin") is None


def test_admin_reset_forces_owner_to_change(db):
    from app.models import user

    sid = user.save(user.User(None, "somchai", "สมชาย", "staff"), "Temp#1234")
    user.set_password(sid, "Reset#5678", must_change=True)
    u = user.authenticate("somchai", "Reset#5678")
    assert u and u.must_change_password


def test_old_hash_upgraded_on_login(db, monkeypatch):
    from app.models import user

    sid = user.save(user.User(None, "barista", "", "staff"), "Mocha#777")
    old = db.scalar("SELECT password_hash FROM users WHERE id=%s", (sid,))
    assert old.split("$")[1] == "1000"
    monkeypatch.setattr(user, "PBKDF2_ITERATIONS", 2000)   # จำลองว่าเวอร์ชันใหม่เพิ่มรอบ
    assert user.authenticate("barista", "Mocha#777")
    new = db.scalar("SELECT password_hash FROM users WHERE id=%s", (sid,))
    assert new.split("$")[1] == "2000" and user.authenticate("barista", "Mocha#777")
    assert user.PBKDF2_ITERATIONS >= 2000 and user.needs_rehash(old)


def test_production_iterations_meet_owasp():
    import re

    src = (Path(__file__).resolve().parent.parent / "app" / "models" / "user.py").read_text(encoding="utf-8")
    assert int(re.search(r"PBKDF2_ITERATIONS = ([\d_]+)", src).group(1).replace("_", "")) >= 600_000


# ------------------------------------------------------------------ 1.2.0: ตะกร้ากันไฟดับ
def test_cart_autosave_roundtrip_and_corruption(tmp_path: Path):
    from app.services import cart_store
    from app.services.cart import Cart, CartItem, ChosenOption

    cart = Cart(held_order_id=7, held_order_no="261219-0007")
    cart.add(CartItem(1, "ลาเต้ 🧋", Decimal("55"), Decimal("16"), (ChosenOption("size", "L", Decimal("20")),), 2))
    cart_store.save(cart, "admin", tmp_path)
    assert not (tmp_path / "open_cart.tmp").exists()            # เขียนแบบ atomic เสร็จแล้วไม่มีไฟล์ชั่วคราวค้าง
    saved = cart_store.load(tmp_path)
    assert saved and saved.username == "admin" and saved.cart.total == Decimal("150.00")
    assert saved.cart.held_order_no == "261219-0007" and saved.cart.items[0].options[0].option_name == "L"

    cart_store.save(Cart(), "admin", tmp_path)                   # ตะกร้าว่าง = ลบไฟล์
    assert cart_store.load(tmp_path) is None

    (tmp_path / "open_cart.json").write_text("{ไม่ใช่ json", encoding="utf-8")
    assert cart_store.load(tmp_path) is None and (tmp_path / "open_cart.bad").exists()


# ------------------------------------------------------------------ 1.2.0: เวลา DB + วันทำการ
def test_business_date_logic():
    from datetime import datetime, time

    from app import timeutil

    assert timeutil.business_date_of(datetime(2026, 12, 20, 1, 30), time(4, 0)).day == 19
    assert timeutil.business_date_of(datetime(2026, 12, 20, 4, 0), time(4, 0)).day == 20
    assert timeutil.business_date_of(datetime(2026, 12, 20, 0, 0), time(0, 0)).day == 20
    with pytest.raises(ValueError):
        timeutil.parse_hhmm("25:00")


def test_order_uses_db_time_and_business_date(db):
    from datetime import timedelta

    from app import timeutil
    from app.models import report

    p = product.find_by_barcode("8850000000011")
    now = timeutil.db_now()
    # ตั้งเวลาตัดยอดให้ "หลัง" เวลาปัจจุบัน → บิลตอนนี้ต้องนับเป็นของเมื่อวาน (วันทำการ)
    cutoff = (now + timedelta(minutes=30)).strftime("%H:%M") if now.hour < 23 else "23:59"
    timeutil.set_business_day_start(cutoff)
    try:
        cart = Cart()
        cart.add(CartItem(p.id, p.name, p.price, p.cost))
        oid, no = order.save_order(cart, None, "completed", make_payment("cash", cart.total))
        row = db.query_one("SELECT business_date, completed_at FROM orders WHERE id=%s", (oid,))
        expected = timeutil.business_date_of(row["completed_at"])
        assert row["business_date"] == expected
        if expected != row["completed_at"].date():
            assert no.startswith(expected.strftime("%y%m%d"))
            assert report.summary(expected, expected)["bills"] == 1
            assert report.summary(row["completed_at"].date(), row["completed_at"].date())["bills"] == 0
        # เปลี่ยนเวลาตัดยอดทีหลัง → บิลเก่าไม่ย้ายวัน
        timeutil.set_business_day_start("00:00")
        assert db.scalar("SELECT business_date FROM orders WHERE id=%s", (oid,)) == expected
    finally:
        timeutil.set_business_day_start("00:00")


def test_migration_v4_backfills_business_date(db):
    p = product.find_by_barcode("8850000000011")
    cart = Cart()
    cart.add(CartItem(p.id, p.name, p.price, p.cost))
    oid, _ = order.save_order(cart, None, "completed", make_payment("cash", cart.total))
    db.execute("ALTER TABLE orders DROP KEY ix_orders_business_date")
    db.execute("ALTER TABLE orders DROP COLUMN business_date")
    db.execute("ALTER TABLE users DROP COLUMN must_change_password")
    setting.set("schema_version", "3")
    db.init_schema()
    assert setting.get("schema_version") == str(migrations.LATEST)
    row = db.query_one("SELECT business_date, completed_at FROM orders WHERE id=%s", (oid,))
    assert row["business_date"] == row["completed_at"].date()


# ------------------------------------------------------------------ 1.2.0: audit ครอบคลุม
def test_audit_records_price_change_menu_and_users(db):
    from app.models import category, user
    from app.models.product import Product
    from app.ui.report_screen import audit_summary

    setting.set_current_user(1)
    try:
        p = product.find_by_barcode("8850000000028")
        p.price = Decimal("49")
        product.save(p)
        product.save(p)                                  # ไม่มีอะไรเปลี่ยน → ไม่บันทึกซ้ำ
        new_id = product.save(Product(None, p.category_id, "มัทฉะ", Decimal("60")))
        product.delete(new_id)
        cid = category.get_or_create("ของหวาน")
        category.delete(cid)
        uid = user.save(user.User(None, "newbie", "", "staff"), "Strong#123")
        u = user.User(uid, "newbie", "", "admin", True)
        user.save(u)
    finally:
        setting.set_current_user(None)
    rows = db.query("SELECT user_id, action, detail FROM audit_log ORDER BY id")
    actions = [r["action"] for r in rows]
    assert actions.count("product_updated") == 1
    for a in ("product_created", "product_deleted", "category_created", "category_deleted", "user_created",
              "user_updated"):
        assert a in actions, a
    upd = next(r for r in rows if r["action"] == "product_updated")
    assert upd["user_id"] == 1 and "55" in upd["detail"] and "49" in upd["detail"]
    assert "price: 55.00 → 49" in audit_summary(upd["detail"])
    role = next(r for r in rows if r["action"] == "user_updated")
    assert "admin" in role["detail"] and "Strong#123" not in " ".join(r["detail"] or "" for r in rows)


def test_audit_retention_purge(db):
    setting.audit(None, "old_event")
    db.execute("UPDATE audit_log SET created_at = NOW() - INTERVAL 4 YEAR WHERE action='old_event'")
    setting.audit(None, "new_event")
    assert setting.purge_old_audit() == 1
    actions = [r["action"] for r in db.query("SELECT action FROM audit_log")]
    assert "old_event" not in actions and "new_event" in actions


# ------------------------------------------------------------------ 1.2.0: สิทธิ์ปรับยอดสต็อก
def test_staff_adjust_policy_enforced_in_model(db):
    from app.errors import PermissionDenied
    from app.models import stock, stock_count, user

    staff = user.save(user.User(None, "staff1", "", "staff"), "Staff#123")
    admin_id = db.scalar("SELECT id FROM users WHERE username='admin'")
    brownie = product.find_by_barcode("8850000000028")
    stock.receive(brownie.id, Decimal("10"), "", staff)            # รับเข้า: พนักงานทำได้
    with pytest.raises(PermissionDenied):
        stock.adjust(brownie.id, Decimal("8"), "นับใหม่", staff)
    assert stock.adjust(brownie.id, Decimal("8"), "นับใหม่", admin_id) == Decimal("8.00")
    cid = stock_count.create_count("all", staff)                    # พนักงานเริ่มนับ/กรอกได้
    item = stock_count.get_count(cid).items[0]
    stock_count.set_counted(item.id, item.system_qty)
    with pytest.raises(PermissionDenied):
        stock_count.complete(cid, staff)
    setting.set(stock.STAFF_ADJUST_KEY, "1")                        # ร้านเปิดสิทธิ์ให้พนักงาน
    assert stock.adjust(brownie.id, Decimal("7"), "แตก", staff) == Decimal("7.00")
    stock_count.complete(cid, staff)


# ------------------------------------------------------------------ 1.2.0: สต็อกติดลบ
def test_negative_stock_reported(db):
    from app.plugins import formatters

    p = product.find_by_barcode("8850000000011")        # ยังไม่ได้รับเข้า ขาย 2 → ติดลบ
    cart = Cart()
    cart.add(CartItem(p.id, p.name, p.price, p.cost, quantity=2))
    order.save_order(cart, None, "completed", make_payment("cash", cart.total))
    neg = product.negative_stock()
    assert [x.name for x in neg] == [p.name] and neg[0].stock_qty == Decimal("-2.00")
    s = formatters.day_summary()
    assert s["negative_stock"][0]["qty"] == "-2.00"
    assert "ติดลบ 1 รายการ" in formatters.format_day_summary(s, "ร้าน")
    assert "ติดลบ 1 รายการ" in formatters.stock_text()



# ------------------------------------------------------------------ 1.2.1: SHA-256 ตัวติดตั้ง
def test_update_sha256_verified(tmp_path: Path):
    import hashlib

    setup = tmp_path / "CoffeePOS-Setup-9.9.9.exe"
    setup.write_bytes(b"real installer bytes")
    good = hashlib.sha256(b"real installer bytes").hexdigest()

    def write(sha: str) -> None:
        (tmp_path / "latest.json").write_text(json.dumps({"version": "9.9.9", "installer": setup.name,
                                                          "sha256": sha}), encoding="utf-8")

    write(good)
    info = updates.check(str(tmp_path))
    assert info and info.error == "" and info.sha256 == good

    write("0" * 64)                                                    # checksum ผิด → ปฏิเสธ + เตือน
    bad = updates.check(str(tmp_path))
    assert bad and "ไม่ตรง" in bad.error

    write("not-a-hash")
    assert "sha256" in updates.check(str(tmp_path)).error

    write(good.upper())                                               # ตัวพิมพ์ใหญ่ก็รับได้
    info = updates.check(str(tmp_path))
    assert info.error == ""
    setup.write_bytes(b"tampered after check")                        # ไฟล์ถูกเปลี่ยนหลังตรวจ → ตรวจซ้ำก่อนรันต้องจับได้
    assert "ไม่ตรง" in updates.verify(info)


# ------------------------------------------------------------------ 1.2.1: void ย้อนวัน
def test_backdated_void_requires_confirmation_and_is_audited(db):
    from app.models.order import BackdatedVoidError

    p = product.find_by_barcode("8850000000011")

    def sell() -> int:
        cart = Cart()
        cart.add(CartItem(p.id, p.name, p.price, p.cost))
        return order.save_order(cart, None, "completed", make_payment("cash", cart.total))[0]

    today_id = sell()
    order.void_order(today_id, None, "คิดเงินผิด")                    # วันนี้ → void ได้ปกติ
    old_id = sell()
    db.execute("UPDATE orders SET business_date = business_date - INTERVAL 3 DAY,"
               " completed_at = completed_at - INTERVAL 3 DAY WHERE id=%s", (old_id,))
    old_day = db.scalar("SELECT business_date FROM orders WHERE id=%s", (old_id,))
    with pytest.raises(BackdatedVoidError):
        order.void_order(old_id, None, "ลูกค้าคืน")
    assert db.scalar("SELECT status FROM orders WHERE id=%s", (old_id,)) == "completed"
    order.void_order(old_id, None, "ลูกค้าคืน", allow_backdated=True)
    rows = db.query("SELECT detail FROM audit_log WHERE action='void_order' ORDER BY id")
    first, second = (json.loads(r["detail"]) for r in rows)
    assert first["void_backdated"] is False
    assert second["void_backdated"] is True and second["business_date"] == str(old_day)
    assert second["voided_business_date"] > second["business_date"]


# ------------------------------------------------------------------ 1.2.1: ลำดับ audit + ลบทีละก้อน
def test_failed_update_writes_no_audit(db):
    from app.models import category
    from app.models.category import Category

    a = category.get_or_create("หมวดเอ")
    category.get_or_create("หมวดบี")
    before = db.scalar("SELECT COUNT(*) FROM audit_log WHERE action='category_updated'")
    with pytest.raises(Exception):
        category.save(Category(a, "หมวดบี"))                         # ชื่อซ้ำ → UPDATE ล้ม
    assert db.scalar("SELECT COUNT(*) FROM audit_log WHERE action='category_updated'") == before


def test_audit_purge_in_batches(db):
    db.execute("INSERT INTO audit_log (action, created_at) SELECT 'ancient', NOW() - INTERVAL 5 YEAR"
               " FROM (SELECT 1 FROM information_schema.COLUMNS LIMIT 25) x")
    assert setting.purge_old_audit(batch=10, max_rounds=2) == 20       # จำกัดต่อรอบ
    assert db.scalar("SELECT COUNT(*) FROM audit_log WHERE action='ancient'") == 5
    assert setting.purge_old_audit(batch=10, max_rounds=2) == 5        # รอบถัดไปลบที่เหลือ
