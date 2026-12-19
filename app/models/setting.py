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


# ผู้ใช้ที่ login อยู่ (ตั้งโดยหน้าต่างหลัก) — ใช้เป็นผู้กระทำเมื่อ model บันทึก audit เอง
_current_user_id: int | None = None
AUDIT_RETENTION_KEY = "audit_retention_days"
AUDIT_RETENTION_DEFAULT = 1095        # 3 ปี


def set_current_user(user_id: int | None) -> None:
    global _current_user_id
    _current_user_id = user_id


def audit(user_id: int | None, action: str, detail: dict[str, Any] | str = "") -> None:
    """บันทึกว่าใครทำอะไร (void บิล, ปรับสต็อก, แก้ราคา, กู้คืนข้อมูล ...) — ห้ามทำให้งานหลักพังถ้าบันทึกไม่ได้
    ห้ามส่งรหัสผ่าน/คีย์มาใน detail"""
    if user_id is None:
        user_id = _current_user_id
    text = json.dumps(detail, ensure_ascii=False, default=str) if isinstance(detail, dict) else detail
    try:
        from app import station

        get_db().execute("INSERT INTO audit_log (user_id, station_id, action, detail) VALUES (%s,%s,%s,%s)",
                         (user_id, station.current_id(), action, text))
    except Exception:
        log.warning("audit log failed: %s %s", action, text, exc_info=True)


def diff(before: dict[str, Any] | None, after: dict[str, Any]) -> dict[str, list[Any]]:
    """{field: [ค่าเก่า, ค่าใหม่]} เฉพาะช่องที่เปลี่ยน (เทียบแบบข้อความ กัน Decimal('55') vs Decimal('55.00'))"""
    before = before or {}
    return {k: [before.get(k), v] for k, v in after.items() if _norm(before.get(k)) != _norm(v)}


def _norm(v: Any) -> Any:
    from decimal import Decimal, InvalidOperation

    if isinstance(v, bool) or v is None:
        return "" if v is None else v
    if isinstance(v, (int, float, Decimal)):
        try:
            return Decimal(str(v)).normalize()
        except InvalidOperation:
            return str(v)
    return str(v)


def audit_change(action: str, entity: str, entity_id: Any, before: dict[str, Any] | None,
                 after: dict[str, Any], **extra: Any) -> None:
    """บันทึกการแก้ไขแบบมีค่าเก่า → ใหม่ (ไม่บันทึกถ้าไม่มีอะไรเปลี่ยน)"""
    changes = diff(before, after)
    if before is not None and not changes:
        return
    audit(None, action, {"entity": entity, "id": entity_id, "changes": changes, **extra})


PURGE_BATCH = 1000
PURGE_MAX_ROUNDS = 20       # ต่อการเปิดโปรแกรม 1 ครั้ง ลบสูงสุด 20,000 แถว ที่เหลือลบรอบถัดไป (เปิดโปรแกรมไม่ช้า)


def purge_old_audit(batch: int = PURGE_BATCH, max_rounds: int = PURGE_MAX_ROUNDS) -> int:
    """ลบ audit ที่เก่ากว่าระยะเก็บ (ค่าเริ่มต้น 3 ปี) ทีละก้อน — เรียกตอนเปิดโปรแกรม คืนจำนวนที่ลบ"""
    total = 0
    try:
        days = int(get(AUDIT_RETENTION_KEY, str(AUDIT_RETENTION_DEFAULT)) or AUDIT_RETENTION_DEFAULT)
        if days <= 0:
            return 0
        for _ in range(max_rounds):
            n = get_db().execute("DELETE FROM audit_log WHERE created_at < NOW() - INTERVAL %s DAY ORDER BY id"
                                 " LIMIT %s", (days, batch))
            total += n
            if n < batch:
                break
    except Exception:
        log.warning("audit purge failed", exc_info=True)
    return total


def recent_audit(start: Any, end: Any, limit: int = 1000) -> list[dict[str, Any]]:
    return get_db().query(
        "SELECT a.*, u.username, s.station_name FROM audit_log a LEFT JOIN users u ON u.id = a.user_id"
        " LEFT JOIN stations s ON s.id = a.station_id WHERE a.created_at >= %s AND a.created_at < %s"
        " ORDER BY a.id DESC LIMIT %s", (start, end, limit))
