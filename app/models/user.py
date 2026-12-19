"""ผู้ใช้และสิทธิ์ (admin / staff)

รหัสผ่านเก็บแบบ PBKDF2-SHA256 + salt (ไม่เก็บรหัสจริง)
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import os
from dataclasses import dataclass
from typing import Any

from app.database import get_db
from app.errors import ValidationError

PBKDF2_ITERATIONS = 200_000
DEFAULT_ADMIN_USER = "admin"
DEFAULT_ADMIN_PASSWORD = "admin"   # บังคับเตือนให้เปลี่ยนหลัง login ครั้งแรก


@dataclass
class User:
    id: int | None
    username: str
    full_name: str = ""
    role: str = "staff"
    is_active: bool = True

    @property
    def is_admin(self) -> bool:
        return self.role == "admin"

    @property
    def display_name(self) -> str:
        return self.full_name or self.username

    @classmethod
    def from_row(cls, r: dict[str, Any]) -> "User":
        return cls(id=r["id"], username=r["username"], full_name=r["full_name"],
                   role=r["role"], is_active=bool(r["is_active"]))


def hash_password(password: str) -> str:
    salt = os.urandom(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, PBKDF2_ITERATIONS)
    return f"pbkdf2_sha256${PBKDF2_ITERATIONS}${base64.b64encode(salt).decode()}${base64.b64encode(dk).decode()}"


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
    if r and verify_password(password, r["password_hash"]):
        return User.from_row(r)
    return None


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
        if not password or len(password) < 4:
            raise ValidationError("รหัสผ่านต้องยาวอย่างน้อย 4 ตัว")
        user.id = db.execute(
            "INSERT INTO users (username, full_name, password_hash, role, is_active) VALUES (%s,%s,%s,%s,%s)",
            (username, user.full_name.strip(), hash_password(password), user.role, int(user.is_active)),
        )
    else:
        _guard_last_admin(user)
        db.execute("UPDATE users SET username=%s, full_name=%s, role=%s, is_active=%s WHERE id=%s",
                   (username, user.full_name.strip(), user.role, int(user.is_active), user.id))
        if password:
            set_password(user.id, password)
    return user.id


def set_password(user_id: int, password: str) -> None:
    if len(password) < 4:
        raise ValidationError("รหัสผ่านต้องยาวอย่างน้อย 4 ตัว")
    get_db().execute("UPDATE users SET password_hash=%s WHERE id=%s", (hash_password(password), user_id))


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
    save(User(id=None, username=DEFAULT_ADMIN_USER, full_name="ผู้ดูแลระบบ", role="admin"),
         password=DEFAULT_ADMIN_PASSWORD)
    return True
