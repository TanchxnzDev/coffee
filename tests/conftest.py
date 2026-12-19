"""ใช้ฐานข้อมูลแยก coffee_pos_test (ลบสร้างใหม่ทุกครั้งที่รัน test) — ไม่แตะข้อมูลจริง

ตั้งค่าการเชื่อมต่อด้วย env: POS_TEST_HOST, POS_TEST_PORT, POS_TEST_USER, POS_TEST_PASSWORD
ค่าเริ่มต้นตรงกับ XAMPP (root ไม่มีรหัสผ่าน)
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

import mysql.connector
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import database  # noqa: E402
from app.config import DatabaseConfig  # noqa: E402

TEST_DB = "coffee_pos_test"


def _cfg() -> tuple[DatabaseConfig, str]:
    cfg = DatabaseConfig(
        host=os.getenv("POS_TEST_HOST", "127.0.0.1"),
        port=int(os.getenv("POS_TEST_PORT", "3306")),
        name=TEST_DB,
        user=os.getenv("POS_TEST_USER", "root"),
    )
    return cfg, os.getenv("POS_TEST_PASSWORD", "")


@pytest.fixture(autouse=True)
def fast_password_hash(monkeypatch):
    """test สร้าง/ตรวจรหัสบ่อย → ลดรอบ PBKDF2 ให้เร็ว (โค้ดจริงใช้ 600,000 รอบ)"""
    from app.models import user

    monkeypatch.setattr(user, "PBKDF2_ITERATIONS", 1000)


@pytest.fixture(scope="session")
def db_cfg() -> tuple[DatabaseConfig, str]:
    return _cfg()


@pytest.fixture()
def db(db_cfg: tuple[DatabaseConfig, str]) -> database.Database:
    cfg, pw = db_cfg
    try:
        raw = mysql.connector.connect(host=cfg.host, port=cfg.port, user=cfg.user, password=pw)
    except mysql.connector.Error as exc:
        pytest.skip(f"MySQL ไม่พร้อม: {exc}")
    cur = raw.cursor()
    cur.execute(f"DROP DATABASE IF EXISTS `{TEST_DB}`")
    raw.commit()
    raw.close()
    d = database.init_db(cfg, pw)
    d.init_schema()
    from app.models import seed

    seed.seed_if_empty()
    return d
