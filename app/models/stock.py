"""สต็อก: รับเข้า / เบิกใช้ / ปรับยอด / ตัดจากการขาย + stock card

ทุกการเปลี่ยนยอดต้องผ่าน apply_movement() เพื่อให้มีประวัติเสมอ
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Any

from app.database import get_db
from app.errors import NotFoundError, PermissionDenied, ValidationError
from app.models import setting
from app.services.events import hub
from app.utils.formatting import D


@dataclass
class StockMovement:
    id: int
    product_id: int
    type: str
    quantity: Decimal
    balance_after: Decimal
    note: str
    ref_order_id: int | None
    username: str
    created_at: datetime

    @classmethod
    def from_row(cls, r: dict[str, Any]) -> "StockMovement":
        return cls(id=r["id"], product_id=r["product_id"], type=r["type"], quantity=D(r["quantity"]),
                   balance_after=D(r["balance_after"]), note=r["note"] or "", ref_order_id=r["ref_order_id"],
                   username=r.get("username") or "", created_at=r["created_at"])


def apply_movement(cur: Any, product_id: int, mtype: str, quantity: Decimal, *, note: str = "",
                   user_id: int | None = None, ref_order_id: int | None = None) -> Decimal:
    """เปลี่ยนยอดคงเหลือ + บันทึกประวัติ (ต้องเรียกภายใน db.transaction())

    quantity เป็นค่ามีเครื่องหมาย: + เข้า, - ออก  คืนค่ายอดคงเหลือใหม่
    """
    cur.execute("SELECT stock_qty FROM products WHERE id = %s FOR UPDATE", (product_id,))
    row = cur.fetchone()
    if not row:
        raise NotFoundError("ไม่พบสินค้า")
    new_balance = D(D(row["stock_qty"]) + D(quantity))
    cur.execute("UPDATE products SET stock_qty = %s WHERE id = %s", (new_balance, product_id))
    cur.execute(
        "INSERT INTO stock_movements (product_id, type, quantity, balance_after, note, ref_order_id, user_id)"
        " VALUES (%s,%s,%s,%s,%s,%s,%s)",
        (product_id, mtype, D(quantity), new_balance, note or None, ref_order_id, user_id),
    )
    return new_balance


def _positive(qty: Decimal) -> Decimal:
    q = D(qty)
    if q <= 0:
        raise ValidationError("จำนวนต้องมากกว่า 0")
    return q


def receive(product_id: int, qty: Decimal, note: str, user_id: int | None) -> Decimal:
    with get_db().transaction() as cur:
        balance = apply_movement(cur, product_id, "receive", _positive(qty), note=note, user_id=user_id)
    hub.emit("stock.changed", product_ids=[product_id])
    return balance


def use(product_id: int, qty: Decimal, note: str, user_id: int | None) -> Decimal:
    with get_db().transaction() as cur:
        balance = apply_movement(cur, product_id, "use", -_positive(qty), note=note, user_id=user_id)
    hub.emit("stock.changed", product_ids=[product_id])
    return balance


STAFF_ADJUST_KEY = "allow_staff_adjust_stock"


def staff_can_adjust() -> bool:
    """นโยบายร้าน: พนักงานปรับยอดสต็อกเองได้ไหม (ค่าเริ่มต้น: ไม่ได้ — ปรับยอดกระทบต้นทุน/กำไร)"""
    return (setting.get(STAFF_ADJUST_KEY, "0") or "0") == "1"


def require_can_adjust(user_id: int | None) -> None:
    """ตรวจสิทธิ์ที่ระดับ model (ไม่พึ่งแค่การซ่อนปุ่มในหน้าจอ)"""
    if user_id is None:
        return
    role = get_db().scalar("SELECT role FROM users WHERE id = %s", (user_id,))
    if role != "admin" and not staff_can_adjust():
        raise PermissionDenied("การปรับยอดสต็อกทำได้เฉพาะผู้ดูแล\n(ผู้ดูแลเปิดสิทธิ์ให้พนักงานได้ที่ ตั้งค่า → ผู้ใช้และสิทธิ์)")


def adjust(product_id: int, counted_qty: Decimal, note: str, user_id: int | None) -> Decimal:
    """ปรับยอดให้เท่ากับที่นับได้จริง (บันทึกส่วนต่าง)"""
    require_can_adjust(user_id)
    counted = D(counted_qty)
    if counted < 0:
        raise ValidationError("ยอดที่นับได้ต้องไม่ติดลบ")
    if not note.strip():
        raise ValidationError("กรุณาระบุเหตุผลการปรับยอด")
    with get_db().transaction() as cur:
        cur.execute("SELECT stock_qty FROM products WHERE id = %s FOR UPDATE", (product_id,))
        row = cur.fetchone()
        if not row:
            raise NotFoundError("ไม่พบสินค้า")
        delta = D(counted - D(row["stock_qty"]))
        balance = apply_movement(cur, product_id, "adjust", delta, note=note, user_id=user_id)
    setting.audit(user_id, "stock_adjust", {"product_id": product_id, "delta": delta, "note": note})
    hub.emit("stock.changed", product_ids=[product_id])
    return balance


def movements(product_id: int, limit: int = 200) -> list[StockMovement]:
    rows = get_db().query(
        "SELECT m.*, u.username FROM stock_movements m LEFT JOIN users u ON u.id = m.user_id"
        " WHERE m.product_id = %s ORDER BY m.created_at DESC, m.id DESC LIMIT %s",
        (product_id, limit),
    )
    return [StockMovement.from_row(r) for r in rows]
