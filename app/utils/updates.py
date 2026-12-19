"""ตรวจหาเวอร์ชันใหม่จากโฟลเดอร์แชร์ในร้าน (ไม่ต้องมีเซิร์ฟเวอร์ ไม่ต่อเน็ต)

ผู้ดูแลวางไฟล์ไว้ที่โฟลเดอร์แชร์ (เช่น \\\\POS-SERVER\\CoffeePOS-Update):
    latest.json
    CoffeePOS-Setup-1.2.0.exe

latest.json:
    {"version": "1.2.0", "installer": "CoffeePOS-Setup-1.2.0.exe",
     "notes": "แก้ปัญหา…\\nเพิ่ม…", "force": false}

เครื่องลูกเช็กตอนเปิดโปรแกรม → ถามว่าจะอัปเดตไหม → สำรองข้อมูลก่อน → เปิดตัวติดตั้ง → ปิดโปรแกรม
Rollback: เก็บตัวติดตั้งเวอร์ชันเก่าไว้ในโฟลเดอร์เดียวกัน (รันเวอร์ชันเก่าทับได้) + ไฟล์ backup ก่อนอัปเดต
"""
from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from pathlib import Path

from app import constants as C
from app.station import parse_version

log = logging.getLogger(__name__)


@dataclass
class UpdateInfo:
    version: str
    installer: Path
    notes: str
    force: bool


def check(update_dir: str) -> UpdateInfo | None:
    """คืน UpdateInfo ถ้ามีเวอร์ชันใหม่กว่าที่ติดตั้งอยู่ (หาโฟลเดอร์ไม่เจอ/ไฟล์ผิด → None + log)"""
    if not update_dir:
        return None
    folder = Path(update_dir)
    try:
        data = json.loads((folder / "latest.json").read_text(encoding="utf-8-sig"))
    except FileNotFoundError:
        log.info("update: latest.json not found in %s", folder)
        return None
    except (OSError, ValueError) as exc:
        log.warning("update: cannot read latest.json: %s", exc)
        return None
    version = str(data.get("version", ""))
    if not version or parse_version(version) <= parse_version(C.APP_VERSION):
        return None
    installer = folder / str(data.get("installer", ""))
    if not installer.is_file():
        log.warning("update: installer %s not found", installer)
        return None
    return UpdateInfo(version=version, installer=installer, notes=str(data.get("notes", "")),
                      force=bool(data.get("force", False)))
