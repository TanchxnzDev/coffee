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
    assert setting.get("schema_version") == "3"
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
    (tmp_path / "latest.json").write_text(json.dumps({"version": C.APP_VERSION, "installer": "setup.exe"}),
                                          encoding="utf-8")
    assert updates.check(str(tmp_path)) is None                       # เวอร์ชันเท่ากัน = ไม่ต้องอัปเดต
    assert station.parse_version("1.10.0") > station.parse_version("1.9.3")
    _ = Decimal
