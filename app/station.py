"""เครื่อง/จุดขายนี้ (station) + ตรวจเวอร์ชันโปรแกรมเทียบกับฐานข้อมูล

- device_id: สร้างครั้งแรกแล้วเก็บใน config.ini ของเครื่องนั้น (ย้ายโฟลเดอร์โปรแกรม = ยังเป็นเครื่องเดิม)
- ทุกครั้งที่เปิดโปรแกรม: ลงทะเบียน/อัปเดต last_seen + app_version ในตาราง stations
- บิลและ audit_log บันทึก station_id → รู้ว่าใครทำอะไรจากเครื่องไหน (เผื่อใช้หลายเครื่อง)

ตรวจเวอร์ชัน (ใช้หลายเครื่องต่อ DB เดียว):
- schema ใน DB ใหม่กว่าที่โปรแกรมนี้รู้จัก → เครื่องนี้ต้องอัปเดตก่อนใช้งาน (บล็อก)
- มีเครื่องอื่นเปิดด้วยเวอร์ชันใหม่กว่า → เตือนให้อัปเดต (ไม่บล็อก)
"""
from __future__ import annotations

import logging
import socket
import uuid
from dataclasses import dataclass

from app import constants as C
from app.config import AppConfig
from app.database import get_db

log = logging.getLogger(__name__)

_current_id: int | None = None
_current_name: str = ""


def current_id() -> int | None:
    return _current_id


def current_name() -> str:
    return _current_name


def register(cfg: AppConfig) -> int:
    """ลงทะเบียนเครื่องนี้ คืน station_id"""
    global _current_id, _current_name
    if not cfg.app.device_id:
        cfg.app.device_id = uuid.uuid4().hex
        try:
            cfg.save()
        except OSError:
            log.warning("cannot save device_id to config.ini")
    host = socket.gethostname()[:100]
    db = get_db()
    db.execute(
        "INSERT INTO stations (device_id, station_name, hostname, app_version) VALUES (%s,%s,%s,%s)"
        " ON DUPLICATE KEY UPDATE hostname=VALUES(hostname), app_version=VALUES(app_version), last_seen=NOW()",
        (cfg.app.device_id, host, host, C.APP_VERSION))
    row = db.query_one("SELECT id, station_name FROM stations WHERE device_id=%s", (cfg.app.device_id,))
    _current_id = int(row["id"]) if row else None
    _current_name = row["station_name"] if row else host
    return _current_id or 0


def rename(name: str) -> None:
    global _current_name
    if _current_id and name.strip():
        get_db().execute("UPDATE stations SET station_name=%s WHERE id=%s", (name.strip()[:100], _current_id))
        _current_name = name.strip()[:100]


# ------------------------------------------------------------------ version check
def parse_version(v: str) -> tuple[int, ...]:
    out = []
    for part in str(v).split("."):
        digits = "".join(ch for ch in part if ch.isdigit())
        out.append(int(digits) if digits else 0)
    return tuple(out)


@dataclass
class VersionStatus:
    block: str = ""        # ข้อความเมื่อห้ามใช้งาน (DB ใหม่กว่าโปรแกรม)
    warn: str = ""         # ข้อความเตือน (มีเครื่องอื่นใช้เวอร์ชันใหม่กว่า)


def check_versions(latest_schema: int) -> VersionStatus:
    """เรียกหลัง init_schema() — เทียบเวอร์ชันโปรแกรมกับ DB และเครื่องอื่น"""
    from app.models import setting

    status = VersionStatus()
    db_schema = int(setting.get("schema_version", "1") or 1)
    if db_schema > latest_schema:
        status.block = (f"ฐานข้อมูลถูกอัปเกรดโดยโปรแกรมเวอร์ชันใหม่กว่า (schema v{db_schema})\n"
                        f"แต่เครื่องนี้ยังเป็นเวอร์ชัน {C.APP_VERSION} (รู้จักถึง v{latest_schema})\n\n"
                        "กรุณาอัปเดตโปรแกรมเครื่องนี้ก่อนใช้งาน เพื่อป้องกันข้อมูลเสียหาย")
        return status
    highest = setting.get("app_version_max", "0") or "0"
    mine = C.APP_VERSION
    if parse_version(mine) > parse_version(highest):
        setting.set("app_version_max", mine)
    elif parse_version(mine) < parse_version(highest):
        status.warn = (f"มีเครื่องอื่นในร้านใช้โปรแกรมเวอร์ชัน {highest} แล้ว\n"
                       f"เครื่องนี้ยังเป็นเวอร์ชัน {mine} — แนะนำให้อัปเดต")
    return status
