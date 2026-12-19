"""ตรวจหาเวอร์ชันใหม่จากโฟลเดอร์แชร์ในร้าน (ไม่ต้องมีเซิร์ฟเวอร์ ไม่ต่อเน็ต)

ผู้ดูแลวางไฟล์ไว้ที่โฟลเดอร์แชร์ (เช่น \\\\POS-SERVER\\CoffeePOS-Update):
    latest.json
    CoffeePOS-Setup-1.2.0.exe

latest.json:
    {"version": "1.2.0", "installer": "CoffeePOS-Setup-1.2.0.exe",
     "notes": "แก้ปัญหา…\\nเพิ่ม…", "force": false}

เครื่องลูกเช็กตอนเปิดโปรแกรม → ถามว่าจะอัปเดตไหม → สำรองข้อมูลก่อน → เปิดตัวติดตั้ง → ปิดโปรแกรม
Rollback: เก็บตัวติดตั้งเวอร์ชันเก่าไว้ในโฟลเดอร์เดียวกัน (รันเวอร์ชันเก่าทับได้) + ไฟล์ backup ก่อนอัปเดต

ความปลอดภัย: latest.json ต้องมี "sha256" ของตัวติดตั้ง (tools/build_release.ps1 ใส่ให้)
ตรวจตอนเจออัปเดต และตรวจซ้ำอีกครั้งก่อนเปิดตัวติดตั้ง — ไม่ตรง/ไม่มี = ไม่ติดตั้ง + เตือน
(กันไฟล์เสีย/ถูกเปลี่ยนในโฟลเดอร์แชร์ — ยังไม่ใช่ code signing)
"""
from __future__ import annotations

import hashlib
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
    sha256: str = ""
    error: str = ""          # ไม่ว่าง = ห้ามติดตั้ง (checksum ไม่ตรง/ไม่มี) — แสดงเตือนผู้ใช้


def file_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def verify(info: UpdateInfo) -> str:
    """คืน "" ถ้าตัวติดตั้งตรงกับ sha256 ใน latest.json ไม่งั้นคืนข้อความเตือน"""
    expected = info.sha256.strip().lower()
    if len(expected) != 64 or any(c not in "0123456789abcdef" for c in expected):
        return ("ไฟล์อัปเดตไม่มีรหัสตรวจสอบ (sha256) ที่ถูกต้อง — ระบบจะไม่ติดตั้ง\n"
                "ให้ผู้ดูแลสร้างชุดอัปเดตใหม่ด้วย tools\\build_release.ps1")
    try:
        actual = file_sha256(info.installer)
    except OSError as exc:
        return f"อ่านตัวติดตั้งไม่ได้: {exc}"
    if actual != expected:
        log.warning("update: sha256 mismatch for %s (expected %s, got %s)", info.installer, expected, actual)
        return ("ตัวติดตั้งในโฟลเดอร์อัปเดตไม่ตรงกับรหัสตรวจสอบ (sha256)\n"
                "ไฟล์อาจเสียหายหรือถูกเปลี่ยน — ระบบจะไม่ติดตั้ง กรุณาแจ้งผู้ดูแลระบบ")
    return ""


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
    info = UpdateInfo(version=version, installer=installer, notes=str(data.get("notes", "")),
                      force=bool(data.get("force", False)), sha256=str(data.get("sha256", "")))
    info.error = verify(info)
    return info
