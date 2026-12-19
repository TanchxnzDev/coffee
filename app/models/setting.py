"""ค่าที่เก็บในฐานข้อมูล (settings) และบันทึกการกระทำสำคัญ (audit_log)

ค่าที่ต้องรู้ก่อนต่อ DB (host/user ฯลฯ) อยู่ใน config.ini
ค่าที่เป็นสถานะของระบบ (เช่น backup ล่าสุดเมื่อไร) อยู่ที่นี่
"""
from __future__ import annotations

import json
import logging
from typing import Any

from app.database import get_db

log = logging.getLogger(__name__)


def get(key: str, default: str | None = None) -> str | None:
    v = get_db().scalar("SELECT setting_value FROM settings WHERE setting_key = %s", (key,))
    return default if v is None else str(v)


def set(key: str, value: str) -> None:  # noqa: A001 - ชื่อสั้นอ่านง่าย
    get_db().execute(
        "INSERT INTO settings (setting_key, setting_value) VALUES (%s, %s)"
        " ON DUPLICATE KEY UPDATE setting_value = VALUES(setting_value)",
        (key, value),
    )


def audit(user_id: int | None, action: str, detail: dict[str, Any] | str = "") -> None:
    """บันทึกว่าใครทำอะไร (void บิล, ปรับสต็อก, กู้คืนข้อมูล ...) — ห้ามทำให้งานหลักพังถ้าบันทึกไม่ได้"""
    text = json.dumps(detail, ensure_ascii=False, default=str) if isinstance(detail, dict) else detail
    try:
        from app import station

        get_db().execute("INSERT INTO audit_log (user_id, station_id, action, detail) VALUES (%s,%s,%s,%s)",
                         (user_id, station.current_id(), action, text))
    except Exception:
        log.warning("audit log failed: %s %s", action, text, exc_info=True)
