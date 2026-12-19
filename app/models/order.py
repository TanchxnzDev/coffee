"""บิลขาย: บันทึกบิล, พักบิล/เรียกบิลคืน, ยกเลิก (void), ค้นประวัติ

บันทึกบิล + รายการ + ตัดสต็อก อยู่ใน transaction เดียว — ถ้าพังกลางทางจะไม่มีบิลครึ่ง ๆ กลาง ๆ
"""
from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Any

from app.database import get_db
from app.errors import NotFoundError, ValidationError
from app import station, timeutil
from app.models import setting
from app.models.payment import Payment
from app.models.stock import apply_movement
from app.services.cart import Cart, CartItem, ChosenOption
from app.services.events import hub
from app.utils.formatting import D

log = logging.getLogger(__name__)


@dataclass
class OrderItem:
    product_id: int
    product_name: str
    quantity: int
    unit_price: Decimal
    unit_cost: Decimal
    options: list[dict[str, Any]]
    subtotal: Decimal

    @property
    def options_text(self) -> str:
        return ", ".join(o.get("name", "") for o in self.options)


@dataclass
class Order:
    id: int
    order_no: str
    user_id: int | None
    username: str
    total: Decimal
    discount: Decimal
    grand_total: Decimal
    payment_method: str | None
    received: Decimal
    change_amount: Decimal
    status: str
    note: str
    created_at: datetime
    completed_at: datetime | None
    void_reason: str = ""
    business_date: date | None = None
    items: list[OrderItem] = field(default_factory=list)

    @classmethod
    def from_row(cls, r: dict[str, Any]) -> "Order":
        return cls(
            id=r["id"], order_no=r["order_no"], user_id=r["user_id"], username=r.get("username") or "",
            total=D(r["total"]), discount=D(r["discount"]), grand_total=D(r["grand_total"]),
            payment_method=r["payment_method"], received=D(r["received"]),
            change_amount=D(r["change_amount"]), status=r["status"], note=r["note"] or "",
            created_at=r["created_at"], completed_at=r["completed_at"], void_reason=r.get("void_reason") or "",
            business_date=r.get("business_date"),
        )


def _next_order_no(cur: Any, today: date) -> str:
    prefix = today.strftime("%y%m%d") + "-"
    cur.execute("SELECT order_no FROM orders WHERE order_no LIKE %s ORDER BY order_no DESC LIMIT 1 FOR UPDATE",
                (prefix + "%",))
    row = cur.fetchone()
    seq = int(row["order_no"].split("-")[1]) + 1 if row else 1
    return f"{prefix}{seq:04d}"


def save_order(cart: Cart, user_id: int | None, status: str, payment: Payment | None = None,
               note: str = "") -> tuple[int, str]:
    """บันทึกบิล status = completed (ต้องมี payment) หรือ held (พักบิล) คืนค่า (order_id, order_no)"""
    if cart.is_empty():
        raise ValidationError("ยังไม่มีสินค้าในบิล")
    if status not in ("completed", "held"):
        raise ValueError(status)
    if status == "completed" and payment is None:
        raise ValidationError("ยังไม่ได้ชำระเงิน")
    total = cart.total
    discount = payment.discount if payment else Decimal("0.00")
    grand = D(total - discount)

    with get_db().transaction() as cur:
        cur.execute("SELECT NOW() AS now")          # เวลาแหล่งเดียว = เวลาฐานข้อมูล (หลายเครื่องไม่เพี้ยน)
        now = cur.fetchone()["now"]
        biz = timeutil.business_date_of(now)        # วันทำการ (ร้านเปิดเลยเที่ยงคืน)
        if cart.held_order_id:
            cur.execute("SELECT id, order_no, status FROM orders WHERE id = %s FOR UPDATE", (cart.held_order_id,))
            row = cur.fetchone()
            if not row or row["status"] != "held":
                raise ValidationError("บิลพักนี้ถูกปิดไปแล้วจากที่อื่น")
            order_id, order_no = row["id"], row["order_no"]
            cur.execute("DELETE FROM order_items WHERE order_id = %s", (order_id,))
            cur.execute(
                "UPDATE orders SET user_id=%s, total=%s, discount=%s, grand_total=%s, payment_method=%s,"
                " received=%s, change_amount=%s, status=%s, note=%s, completed_at=%s, business_date=%s WHERE id=%s",
                (user_id, total, discount, grand, payment.method if payment else None,
                 payment.received if payment else 0, payment.change if payment else 0, status, note or None,
                 now if status == "completed" else None, biz if status == "completed" else None, order_id))
        else:
            order_no = _next_order_no(cur, biz)      # เลขบิลนับตามวันทำการ
            cur.execute(
                "INSERT INTO orders (order_no, station_id, user_id, total, discount, grand_total, payment_method,"
                " received, change_amount, status, note, created_at, completed_at, business_date)"
                " VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                (order_no, station.current_id(), user_id, total, discount, grand, payment.method if payment else None,
                 payment.received if payment else 0, payment.change if payment else 0, status, note or None,
                 now, now if status == "completed" else None, biz if status == "completed" else None))
            order_id = cur.lastrowid

        for item in cart.items:
            cur.execute(
                "INSERT INTO order_items (order_id, product_id, product_name, quantity, unit_price, unit_cost,"
                " options_json, subtotal) VALUES (%s,%s,%s,%s,%s,%s,%s,%s)",
                (order_id, item.product_id, item.display_name, item.quantity, item.unit_price, item.unit_cost,
                 item.options_json(), item.subtotal))

        if status == "completed":
            _deduct_stock(cur, cart.items, order_id, user_id, order_no)

    log.info("Order %s saved as %s (grand=%s)", order_no, status, grand)
    if status == "completed" and payment is not None:
        hub.emit("order.completed", order_id=int(order_id), order_no=str(order_no), grand_total=str(grand),
                 method=payment.method, user_id=user_id)
    return int(order_id), str(order_no)


def _deduct_stock(cur: Any, items: list[CartItem], order_id: int, user_id: int | None, order_no: str) -> None:
    qty_by_product: dict[int, int] = {}
    for it in items:
        qty_by_product[it.product_id] = qty_by_product.get(it.product_id, 0) + it.quantity
    ids = list(qty_by_product)
    cur.execute(f"SELECT id FROM products WHERE track_stock = 1 AND id IN ({','.join(['%s'] * len(ids))})", ids)
    for row in cur.fetchall():
        pid = row["id"]
        apply_movement(cur, pid, "sell", -Decimal(qty_by_product[pid]), note=f"บิล {order_no}",
                       user_id=user_id, ref_order_id=order_id)


def list_held() -> list[Order]:
    rows = get_db().query(
        "SELECT o.*, u.username FROM orders o LEFT JOIN users u ON u.id = o.user_id"
        " WHERE o.status = 'held' ORDER BY o.created_at")
    return [Order.from_row(r) for r in rows]


def load_into_cart(order_id: int) -> Cart:
    """เรียกบิลพักกลับมาเป็นตะกร้า (ยังไม่เปลี่ยนสถานะ จนกว่าจะชำระ/พักใหม่/ยกเลิก)"""
    order = get_order(order_id)
    if order.status != "held":
        raise ValidationError("บิลนี้ไม่ได้อยู่ในสถานะพักบิล")
    db = get_db()
    cart = Cart(held_order_id=order.id, held_order_no=order.order_no)
    for it in order.items:
        prod = db.query_one("SELECT name, price, cost, track_stock FROM products WHERE id = %s", (it.product_id,))
        opts = tuple(ChosenOption(o["type"], o["name"], D(o["price_delta"])) for o in it.options)
        cart.items.append(CartItem(
            product_id=it.product_id,
            name=prod["name"] if prod else it.product_name,
            base_price=D(it.unit_price - sum((o.price_delta for o in opts), Decimal(0))),
            unit_cost=D(prod["cost"]) if prod else it.unit_cost,
            options=opts, quantity=it.quantity,
            track_stock=bool(prod["track_stock"]) if prod else False,
        ))
    return cart


def discard_held(order_id: int, user_id: int | None) -> None:
    n = get_db().execute(
        "UPDATE orders SET status='voided', voided_at=NOW(), voided_by=%s, void_reason=%s"
        " WHERE id=%s AND status='held'", (user_id, "ยกเลิกบิลพัก", order_id))
    if not n:
        raise ValidationError("บิลพักนี้ถูกปิดไปแล้ว")


class BackdatedVoidError(ValidationError):
    """บิลเป็นของวันทำการก่อนหน้า — ต้องยืนยันชัดเจน (allow_backdated=True) เพราะยอดของวันนั้นจะเปลี่ยนย้อนหลัง"""


def void_order(order_id: int, user_id: int | None, reason: str, allow_backdated: bool = False) -> None:
    """ยกเลิกบิลที่ชำระแล้ว + คืนสต็อกตามที่เคยตัดไปจริง

    นโยบายชั่วคราว (รอนักบัญชีกำหนดรูปแบบรายงาน): บิลของวันทำการปัจจุบัน void ได้ปกติ
    บิลวันก่อนหน้า → ปฏิเสธ เว้นแต่ allow_backdated=True (หน้าจอให้พิมพ์ยืนยันก่อน) และ audit บันทึก void_backdated
    """
    if not reason.strip():
        raise ValidationError("กรุณาระบุเหตุผลการยกเลิกบิล")
    with get_db().transaction() as cur:
        cur.execute("SELECT id, order_no, status, business_date, DATE(completed_at) AS paid_date, NOW() AS now"
                    " FROM orders WHERE id = %s FOR UPDATE", (order_id,))
        row = cur.fetchone()
        if not row:
            raise NotFoundError("ไม่พบบิล")
        if row["status"] != "completed":
            raise ValidationError("ยกเลิกได้เฉพาะบิลที่ชำระแล้ว")
        cur.execute("SELECT invoice_no FROM tax_invoices WHERE order_id=%s AND status='issued'", (order_id,))
        inv = cur.fetchone()
        if inv:
            raise ValidationError(f"บิลนี้ออกใบกำกับภาษีเต็มรูปแล้ว (เลขที่ {inv['invoice_no']})\n"
                                  "ต้องยกเลิกใบกำกับภาษีก่อน จึงจะยกเลิกบิลได้")
        bill_day = row["business_date"] or row["paid_date"]
        today = timeutil.business_date_of(row["now"])
        backdated = bool(bill_day and bill_day < today)
        if backdated and not allow_backdated:
            raise BackdatedVoidError(f"บิล {row['order_no']} เป็นยอดของวันที่ {bill_day:%d/%m/%Y} (ไม่ใช่วันนี้)\n"
                                     "ยกเลิกแล้วยอดขายของวันนั้นจะเปลี่ยนย้อนหลัง — ต้องยืนยันก่อน")
        cur.execute("SELECT product_id, SUM(quantity) AS q FROM stock_movements"
                    " WHERE ref_order_id = %s AND type = 'sell' GROUP BY product_id", (order_id,))
        for m in cur.fetchall():
            apply_movement(cur, m["product_id"], "void", -D(m["q"]), note=f"ยกเลิกบิล {row['order_no']}",
                           user_id=user_id, ref_order_id=order_id)
        cur.execute("UPDATE orders SET status='voided', voided_at=NOW(), voided_by=%s, void_reason=%s WHERE id=%s",
                    (user_id, reason.strip(), order_id))
    setting.audit(user_id, "void_order", {"order_id": order_id, "order_no": row["order_no"], "reason": reason,
                                          "business_date": str(bill_day), "voided_business_date": str(today),
                                          "void_backdated": backdated})
    grand = get_db().scalar("SELECT grand_total FROM orders WHERE id=%s", (order_id,))
    hub.emit("order.voided", order_id=order_id, order_no=row["order_no"], grand_total=str(grand or 0),
             reason=reason.strip(), user_id=user_id, backdated=backdated, business_date=str(bill_day))
    hub.emit("stock.changed", product_ids=[])


def get_order(order_id: int) -> Order:
    db = get_db()
    r = db.query_one("SELECT o.*, u.username FROM orders o LEFT JOIN users u ON u.id = o.user_id WHERE o.id = %s",
                     (order_id,))
    if not r:
        raise NotFoundError("ไม่พบบิล")
    order = Order.from_row(r)
    for it in db.query("SELECT * FROM order_items WHERE order_id = %s ORDER BY id", (order_id,)):
        order.items.append(OrderItem(
            product_id=it["product_id"], product_name=it["product_name"], quantity=it["quantity"],
            unit_price=D(it["unit_price"]), unit_cost=D(it["unit_cost"]),
            options=json.loads(it["options_json"] or "[]"), subtotal=D(it["subtotal"])))
    return order


def list_orders(start: date, end: date, status: str | None = None) -> list[Order]:
    """บิลในช่วงวันทำการ [start, end] (รวมวัน end; บิลพักใช้วันที่สร้าง)"""
    sql = ("SELECT o.*, u.username FROM orders o LEFT JOIN users u ON u.id = o.user_id"
           " WHERE COALESCE(o.business_date, DATE(o.created_at)) >= %s"
           " AND COALESCE(o.business_date, DATE(o.created_at)) < %s")
    params: list[Any] = [start, end + timedelta(days=1)]
    if status:
        sql += " AND o.status = %s"
        params.append(status)
    sql += " ORDER BY o.created_at DESC"
    return [Order.from_row(r) for r in get_db().query(sql, params)]
