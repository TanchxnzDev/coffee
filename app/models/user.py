"""ผู้ใช้และสิทธิ์ (admin / staff)

รหัสผ่านเก็บแบบ PBKDF2-SHA256 + salt (ไม่เก็บรหัสจริง) — จำนวนรอบเก็บใน hash string
ผู้ใช้ที่ hash ด้วยรอบน้อยกว่าปัจจุบัน → hash ใหม่ให้อัตโนมัติตอน login สำเร็จ (รหัสเดิมยังใช้ได้)
login ใช้เวลา ~0.5 วินาที (ตั้งใจให้ช้า เพื่อให้เดารหัสยาก) → UI ต้องเรียกใน thread เบื้องหลัง
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import os
from dataclasses import dataclass
from typing import Any

from app.database import get_db
from app.models import setting
from app.errors import ValidationError

PBKDF2_ITERATIONS = 600_000        # ตามคำแนะนำ OWASP (2023) สำหรับ PBKDF2-HMAC-SHA256
MIN_PASSWORD_LENGTH = 4
DEFAULT_ADMIN_USER = "admin"
DEFAULT_ADMIN_PASSWORD = "admin"   # ถูกบังคับเปลี่ยนตอน login ครั้งแรก
WEAK_PASSWORDS = {"admin", "1234", "12345", "123456", "password", "0000", "1111"}


@dataclass
class User:
    id: int | None
    username: str
    full_name: str = ""
    role: str = "staff"
    is_active: bool = True
    must_change_password: bool = False

    @property
    def is_admin(self) -> bool:
        return self.role == "admin"

    @property
    def display_name(self) -> str:
        return self.full_name or self.username

    @classmethod
    def from_row(cls, r: dict[str, Any]) -> "User":
        return cls(id=r["id"], username=r["username"], full_name=r["full_name"],
                   role=r["role"], is_active=bool(r["is_active"]),
                   must_change_password=bool(r.get("must_change_password") or 0))


def hash_password(password: str) -> str:
    salt = os.urandom(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, PBKDF2_ITERATIONS)
    return f"pbkdf2_sha256${PBKDF2_ITERATIONS}${base64.b64encode(salt).decode()}${base64.b64encode(dk).decode()}"


def needs_rehash(stored: str) -> bool:
    try:
        return int(stored.split("$")[1]) < PBKDF2_ITERATIONS
    except (IndexError, ValueError):
        return True


def verify_password(password: str, stored: str) -> bool:
    try:
        algo, iters, salt_b64, hash_b64 = stored.split("$")
        if algo != "pbkdf2_sha256":
            return False
        dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), base64.b64decode(salt_b64), int(iters))
        return hmac.compare_digest(dk, base64.b64decode(hash_b64))
    except (ValueError, TypeError):
        return False


def authenticate(username: str, password: str) -> User | None:
    r = get_db().query_one("SELECT * FROM users WHERE username = %s AND is_active = 1", (username.strip(),))
    if not r or not verify_password(password, r["password_hash"]):
        return None
    if needs_rehash(r["password_hash"]):  # อัปเกรดความแข็งแรงของ hash เงียบ ๆ
        get_db().execute("UPDATE users SET password_hash=%s WHERE id=%s", (hash_password(password), r["id"]))
    u = User.from_row(r)
    if is_weak(password, u.username):     # รหัสเริ่มต้น/เดาง่าย → บังคับเปลี่ยน
        u.must_change_password = True
    return u


def is_weak(password: str, username: str = "") -> bool:
    return password.lower() in WEAK_PASSWORDS or (bool(username) and password.lower() == username.lower())


def validate_new_password(password: str, username: str = "") -> None:
    if len(password) < MIN_PASSWORD_LENGTH:
        raise ValidationError(f"รหัสผ่านต้องยาวอย่างน้อย {MIN_PASSWORD_LENGTH} ตัว")
    if is_weak(password, username):
        raise ValidationError("รหัสผ่านนี้เดาง่ายเกินไป (เช่น admin, 1234 หรือเหมือนชื่อผู้ใช้) กรุณาตั้งใหม่")


def list_all() -> list[User]:
    return [User.from_row(r) for r in get_db().query("SELECT * FROM users ORDER BY role, username")]


def save(user: User, password: str | None = None) -> int:
    username = user.username.strip()
    if not username:
        raise ValidationError("กรุณาใส่ชื่อผู้ใช้")
    if user.role not in ("admin", "staff"):
        raise ValidationError("สิทธิ์ไม่ถูกต้อง")
    db = get_db()
    if user.id is None:
        if not password or len(password) < MIN_PASSWORD_LENGTH:
            raise ValidationError(f"รหัสผ่านต้องยาวอย่างน้อย {MIN_PASSWORD_LENGTH} ตัว")
        user.id = db.execute(
            "INSERT INTO users (username, full_name, password_hash, role, is_active, must_change_password)"
            " VALUES (%s,%s,%s,%s,%s,%s)",
            (username, user.full_name.strip(), hash_password(password), user.role, int(user.is_active),
             int(user.must_change_password)),
        )
        setting.audit(None, "user_created", {"entity": "user", "id": user.id, "username": username,
                                             "role": user.role})
    else:
        _guard_last_admin(user)
        old = db.query_one("SELECT username, full_name, role, is_active FROM users WHERE id=%s", (user.id,))
        db.execute("UPDATE users SET username=%s, full_name=%s, role=%s, is_active=%s WHERE id=%s",
                   (username, user.full_name.strip(), user.role, int(user.is_active), user.id))
        # บันทึก audit หลังแก้สำเร็จเท่านั้น
        setting.audit_change("user_updated", "user", user.id,
                             {k: (bool(v) if k == "is_active" else v) for k, v in old.items()} if old else None,
                             {"username": username, "full_name": user.full_name.strip(), "role": user.role,
                              "is_active": user.is_active})
        if password:
            set_password(user.id, password)
    return user.id


def set_password(user_id: int, password: str, must_change: bool = False) -> None:
    """must_change=True ใช้ตอนผู้ดูแลตั้งรหัสให้คนอื่น → เจ้าของบัญชีต้องเปลี่ยนเองตอน login ครั้งถัดไป"""
    if len(password) < MIN_PASSWORD_LENGTH:
        raise ValidationError(f"รหัสผ่านต้องยาวอย่างน้อย {MIN_PASSWORD_LENGTH} ตัว")
    get_db().execute("UPDATE users SET password_hash=%s, must_change_password=%s WHERE id=%s",
                     (hash_password(password), int(must_change), user_id))


def change_own_password(user: User, new_password: str) -> None:
    """ผู้ใช้เปลี่ยนรหัสของตัวเอง (รวมตอนถูกบังคับเปลี่ยน) — ห้ามรหัสเดาง่าย"""
    validate_new_password(new_password, user.username)
    assert user.id is not None
    set_password(user.id, new_password, must_change=False)
    user.must_change_password = False


def _guard_last_admin(user: User) -> None:
    """กันไม่ให้ admin คนสุดท้ายถูกลดสิทธิ์/ปิด (จะเข้าตั้งค่าไม่ได้อีก)"""
    if user.role == "admin" and user.is_active:
        return
    others = get_db().scalar(
        "SELECT COUNT(*) FROM users WHERE role='admin' AND is_active=1 AND id <> %s", (user.id,))
    if not others:
        raise ValidationError("ต้องมีผู้ดูแล (admin) ที่ใช้งานได้อย่างน้อย 1 คน")


def ensure_default_admin() -> bool:
    """สร้าง admin เริ่มต้นถ้ายังไม่มีผู้ใช้เลย คืนค่า True ถ้าเพิ่งสร้าง"""
    if get_db().scalar("SELECT COUNT(*) FROM users"):
        return False
    save(User(id=None, username=DEFAULT_ADMIN_USER, full_name="ผู้ดูแลระบบ", role="admin", must_change_password=True),
         password=DEFAULT_ADMIN_PASSWORD)
    return True
