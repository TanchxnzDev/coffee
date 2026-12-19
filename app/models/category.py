"""หมวดหมู่เมนู (กาแฟ, ชา, เบเกอรี่ ...)"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from app.database import get_db
from app.models import setting
from app.errors import ValidationError


@dataclass
class Category:
    id: int | None
    name: str
    sort_order: int = 0
    is_active: bool = True

    @classmethod
    def from_row(cls, r: dict[str, Any]) -> "Category":
        return cls(id=r["id"], name=r["name"], sort_order=r["sort_order"], is_active=bool(r["is_active"]))


def list_all(active_only: bool = False) -> list[Category]:
    sql = "SELECT * FROM categories"
    if active_only:
        sql += " WHERE is_active = 1"
    sql += " ORDER BY sort_order, name"
    return [Category.from_row(r) for r in get_db().query(sql)]


def get_by_name(name: str) -> Category | None:
    r = get_db().query_one("SELECT * FROM categories WHERE name = %s", (name.strip(),))
    return Category.from_row(r) if r else None


def save(cat: Category) -> int:
    name = cat.name.strip()
    if not name:
        raise ValidationError("กรุณาใส่ชื่อหมวด")
    db = get_db()
    if cat.id is None:
        cat.id = db.execute(
            "INSERT INTO categories (name, sort_order, is_active) VALUES (%s, %s, %s)",
            (name, cat.sort_order, int(cat.is_active)),
        )
        setting.audit(None, "category_created", {"entity": "category", "id": cat.id, "name": name})
    else:
        old = db.query_one("SELECT name, is_active FROM categories WHERE id=%s", (cat.id,))
        db.execute(
            "UPDATE categories SET name=%s, sort_order=%s, is_active=%s WHERE id=%s",
            (name, cat.sort_order, int(cat.is_active), cat.id),
        )
        # บันทึก audit หลังแก้สำเร็จเท่านั้น (UPDATE พัง = ไม่มีบันทึกของสิ่งที่ไม่ได้เกิด)
        setting.audit_change("category_updated", "category", cat.id,
                             {"name": old["name"], "is_active": bool(old["is_active"])} if old else None,
                             {"name": name, "is_active": cat.is_active})
    return cat.id


def get_or_create(name: str) -> int:
    existing = get_by_name(name)
    if existing and existing.id is not None:
        return existing.id
    next_order = int(get_db().scalar("SELECT COALESCE(MAX(sort_order), 0) + 1 FROM categories") or 1)
    return save(Category(id=None, name=name, sort_order=next_order))


def delete(cat_id: int) -> None:
    count = get_db().scalar("SELECT COUNT(*) FROM products WHERE category_id = %s", (cat_id,))
    if count:
        raise ValidationError(f"ลบไม่ได้ ยังมีเมนูในหมวดนี้ {count} รายการ\nย้ายเมนูไปหมวดอื่นก่อน")
    name = get_db().scalar("SELECT name FROM categories WHERE id = %s", (cat_id,))
    get_db().execute("DELETE FROM categories WHERE id = %s", (cat_id,))
    setting.audit(None, "category_deleted", {"entity": "category", "id": cat_id, "name": name})
