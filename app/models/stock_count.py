"""ตรวจนับสต็อก (Stock Count) + รายงานความเคลื่อนไหวสต็อก

ขั้นตอน:
  1. กำหนดรอบนับรายสินค้า: ทุกวัน / ทุก 7 วัน / ทุกเดือน      (set_frequency)
  2. สร้างใบตรวจนับ → ระบบ snapshot ยอดในระบบ ณ ตอนเริ่ม       (create_count)
  3. กรอกยอดที่นับได้ทีละรายการ (บันทึกเป็นร่าง นับต่อทีหลังได้)  (set_counted)
  4. ยืนยัน → ปรับยอดตามส่วนต่างทุกรายการใน transaction เดียว   (complete)

ส่วนต่าง = ยอดที่นับได้ - ยอดในระบบตอนเริ่มนับ แล้ว "บวก/ลบ" จากยอดปัจจุบัน
→ ถ้ามีการขายระหว่างนับ ยอดขายนั้นไม่ถูกทับ
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Any

from app import constants as C
from app.database import get_db
from app.errors import NotFoundError, ValidationError
from app.models import setting
from app.models.product import Product
from app.models.product import list_products
from app.models.stock import apply_movement
from app.services.events import hub
from app import timeutil
from app.utils.formatting import D

FREQ_DAYS = {"daily": 1, "weekly": 7, "monthly": 30}


@dataclass
class CountItem:
    id: int
    product_id: int
    product_name: str
    system_qty: Decimal
    counted_qty: Decimal | None
    unit_cost: Decimal
    note: str = ""

    @property
    def variance(self) -> Decimal | None:
        return None if self.counted_qty is None else D(self.counted_qty - self.system_qty)

    @property
    def variance_value(self) -> Decimal:
        v = self.variance
        return D(v * self.unit_cost) if v is not None else Decimal("0.00")


@dataclass
class StockCount:
    id: int
    count_no: str
    period: str
    status: str
    note: str
    created_by: str
    created_at: datetime
    completed_by: str
    completed_at: datetime | None
    item_count: int = 0
    counted_count: int = 0
    items: list[CountItem] = field(default_factory=list)

    @property
    def variance_value(self) -> Decimal:
        return D(sum((i.variance_value for i in self.items), Decimal(0)))

    @classmethod
    def from_row(cls, r: dict[str, Any]) -> "StockCount":
        return cls(id=r["id"], count_no=r["count_no"], period=r["period"], status=r["status"], note=r["note"] or "",
                   created_by=r.get("created_name") or "", created_at=r["created_at"],
                   completed_by=r.get("completed_name") or "", completed_at=r["completed_at"],
                   item_count=int(r.get("item_count") or 0), counted_count=int(r.get("counted_count") or 0))


# ------------------------------------------------------------------ รอบการนับ
def set_frequency(product_ids: list[int], frequency: str) -> int:
    if frequency not in C.COUNT_FREQUENCIES:
        raise ValidationError("รอบการนับไม่ถูกต้อง")
    if not product_ids:
        return 0
    marks = ",".join(["%s"] * len(product_ids))
    return get_db().execute(f"UPDATE products SET count_frequency = %s WHERE id IN ({marks})",
                            [frequency, *product_ids])


def last_counted() -> dict[int, datetime]:
    """วันเวลาที่นับครั้งล่าสุด (เฉพาะใบที่ยืนยันแล้วและกรอกยอดไว้) ต่อสินค้า"""
    rows = get_db().query(
        "SELECT i.product_id, MAX(c.completed_at) AS last_at FROM stock_count_items i"
        " JOIN stock_counts c ON c.id = i.count_id"
        " WHERE c.status = 'completed' AND i.counted_qty IS NOT NULL GROUP BY i.product_id")
    return {r["product_id"]: r["last_at"] for r in rows}


def is_due(frequency: str, last: datetime | None, today: date) -> bool:
    if frequency not in FREQ_DAYS:
        return False
    if last is None:
        return True
    return (today - last.date()).days >= FREQ_DAYS[frequency]


def tracked_products() -> list[Product]:
    return [p for p in list_products() if p.track_stock and p.is_active]


def due_products(today: date | None = None) -> list[Product]:
    today = today or date.today()
    last = last_counted()
    return [p for p in tracked_products() if is_due(p.count_frequency, last.get(p.id or 0), today)]


# ------------------------------------------------------------------ ใบตรวจนับ
def _products_for(period: str) -> list[Product]:
    if period == "due":
        return due_products()
    if period == "all":
        return tracked_products()
    if period in FREQ_DAYS:
        return [p for p in tracked_products() if p.count_frequency == period]
    raise ValidationError("รอบการนับไม่ถูกต้อง")


def _next_count_no(cur: Any, today: date) -> str:
    prefix = f"SC{today:%y%m%d}-"
    cur.execute("SELECT count_no FROM stock_counts WHERE count_no LIKE %s ORDER BY count_no DESC LIMIT 1 FOR UPDATE",
                (prefix + "%",))
    row = cur.fetchone()
    seq = int(row["count_no"].split("-")[1]) + 1 if row else 1
    return f"{prefix}{seq:02d}"


def create_count(period: str, user_id: int | None, note: str = "") -> int:
    products = _products_for(period)
    if not products:
        if period == "due":
            raise ValidationError("วันนี้ไม่มีสินค้าที่ถึงรอบตรวจนับ\n(กำหนดรอบได้ที่แท็บ \"รอบการนับ\")")
        raise ValidationError("ไม่มีสินค้าในรอบนี้\nกำหนดรอบการนับได้ที่แท็บ \"รอบการนับ\" "
                              "(เฉพาะสินค้าที่เปิด \"ตัดสต็อกเมื่อขาย\")")
    with get_db().transaction() as cur:
        count_no = _next_count_no(cur, date.today())
        cur.execute("INSERT INTO stock_counts (count_no, period, note, created_by) VALUES (%s,%s,%s,%s)",
                    (count_no, period, note or None, user_id))
        count_id = int(cur.lastrowid)
        for p in products:
            # อ่านยอดล่าสุดใน transaction เดียวกัน (snapshot ณ ตอนเริ่มนับ)
            cur.execute("SELECT stock_qty, cost FROM products WHERE id = %s", (p.id,))
            row = cur.fetchone()
            cur.execute("INSERT INTO stock_count_items (count_id, product_id, system_qty, unit_cost)"
                        " VALUES (%s,%s,%s,%s)", (count_id, p.id, row["stock_qty"], row["cost"]))
    return count_id


_COUNT_SELECT = """
    SELECT c.*, cu.username AS created_name, pu.username AS completed_name,
           (SELECT COUNT(*) FROM stock_count_items i WHERE i.count_id = c.id) AS item_count,
           (SELECT COUNT(*) FROM stock_count_items i WHERE i.count_id = c.id AND i.counted_qty IS NOT NULL)
               AS counted_count
    FROM stock_counts c
    LEFT JOIN users cu ON cu.id = c.created_by
    LEFT JOIN users pu ON pu.id = c.completed_by
"""


def list_counts(limit: int = 200) -> list[StockCount]:
    rows = get_db().query(_COUNT_SELECT + " ORDER BY (c.status = 'draft') DESC, c.created_at DESC LIMIT %s",
                          (limit,))
    return [StockCount.from_row(r) for r in rows]


def get_count(count_id: int) -> StockCount:
    db = get_db()
    r = db.query_one(_COUNT_SELECT + " WHERE c.id = %s", (count_id,))
    if not r:
        raise NotFoundError("ไม่พบใบตรวจนับ")
    sc = StockCount.from_row(r)
    for it in db.query("SELECT i.*, p.name AS product_name FROM stock_count_items i"
                       " JOIN products p ON p.id = i.product_id WHERE i.count_id = %s ORDER BY p.name", (count_id,)):
        sc.items.append(CountItem(id=it["id"], product_id=it["product_id"], product_name=it["product_name"],
                                  system_qty=D(it["system_qty"]),
                                  counted_qty=None if it["counted_qty"] is None else D(it["counted_qty"]),
                                  unit_cost=D(it["unit_cost"]), note=it["note"] or ""))
    return sc


def _require_draft(cur: Any, count_id: int) -> dict[str, Any]:
    cur.execute("SELECT id, count_no, status FROM stock_counts WHERE id = %s FOR UPDATE", (count_id,))
    row = cur.fetchone()
    if not row:
        raise NotFoundError("ไม่พบใบตรวจนับ")
    if row["status"] != "draft":
        raise ValidationError("ใบตรวจนับนี้ปิดไปแล้ว แก้ไขไม่ได้")
    return row


def set_counted(item_id: int, counted: Decimal | None, note: str | None = None) -> None:
    if counted is not None and D(counted) < 0:
        raise ValidationError("ยอดที่นับได้ต้องไม่ติดลบ")
    with get_db().transaction() as cur:
        cur.execute("SELECT count_id FROM stock_count_items WHERE id = %s", (item_id,))
        row = cur.fetchone()
        if not row:
            raise NotFoundError("ไม่พบรายการ")
        _require_draft(cur, row["count_id"])
        if note is None:
            cur.execute("UPDATE stock_count_items SET counted_qty = %s WHERE id = %s",
                        (None if counted is None else D(counted), item_id))
        else:
            cur.execute("UPDATE stock_count_items SET counted_qty = %s, note = %s WHERE id = %s",
                        (None if counted is None else D(counted), note or None, item_id))


def complete(count_id: int, user_id: int | None) -> dict[str, Any]:
    """ยืนยันใบตรวจนับ → ปรับยอดตามส่วนต่าง คืนค่าสรุป {adjusted, unchanged, skipped, value}"""
    from app.models.stock import require_can_adjust

    require_can_adjust(user_id)   # ยืนยันใบตรวจนับ = ปรับยอด → สิทธิ์เดียวกัน
    result = {"adjusted": 0, "unchanged": 0, "skipped": 0, "value": Decimal("0.00")}
    with get_db().transaction() as cur:
        head = _require_draft(cur, count_id)
        cur.execute("SELECT * FROM stock_count_items WHERE count_id = %s", (count_id,))
        items = cur.fetchall()
        if not any(it["counted_qty"] is not None for it in items):
            raise ValidationError("ยังไม่ได้กรอกยอดที่นับได้เลย")
        for it in items:
            if it["counted_qty"] is None:
                result["skipped"] += 1
                continue
            variance = D(D(it["counted_qty"]) - D(it["system_qty"]))
            if variance == 0:
                result["unchanged"] += 1
                continue
            apply_movement(cur, it["product_id"], "count", variance, note=f"ตรวจนับ {head['count_no']}",
                           user_id=user_id)
            result["adjusted"] += 1
            result["value"] = D(result["value"] + variance * D(it["unit_cost"]))
        cur.execute("UPDATE stock_counts SET status='completed', completed_by=%s, completed_at=NOW() WHERE id=%s",
                    (user_id, count_id))
    setting.audit(user_id, "stock_count_complete", {"count_no": head["count_no"], **result})
    hub.emit("stock.count_completed", count_no=head["count_no"], adjusted=result["adjusted"],
             unchanged=result["unchanged"], skipped=result["skipped"], value=str(result["value"]))
    hub.emit("stock.changed", product_ids=[])
    return result


def cancel(count_id: int, user_id: int | None) -> None:
    with get_db().transaction() as cur:
        head = _require_draft(cur, count_id)
        cur.execute("UPDATE stock_counts SET status='cancelled', completed_by=%s, completed_at=NOW() WHERE id=%s",
                    (user_id, count_id))
    setting.audit(user_id, "stock_count_cancel", {"count_no": head["count_no"]})


# ------------------------------------------------------------------ รายงานความเคลื่อนไหว
MOVE_TYPES = ("receive", "sell", "use", "void", "adjust", "count")


def movement_summary(start: date, end: date) -> list[dict[str, Any]]:
    """ต่อสินค้า: ยกมา → รับเข้า/ขาย/เบิก/คืนจากยกเลิก/ปรับยอด/ตรวจนับ → คงเหลือ ในช่วง [start, end]"""
    s, e = timeutil.business_range(start, end)   # ช่วงตามวันทำการ (เวลาตัดยอดเดียวกับรายงานขาย)
    db = get_db()
    in_range: dict[int, dict[str, Decimal]] = {}
    for r in db.query("SELECT product_id, type, SUM(quantity) AS q FROM stock_movements"
                      " WHERE created_at >= %s AND created_at < %s GROUP BY product_id, type", (s, e)):
        in_range.setdefault(r["product_id"], {})[r["type"]] = D(r["q"])
    after = {r["product_id"]: D(r["q"]) for r in db.query(
        "SELECT product_id, SUM(quantity) AS q FROM stock_movements WHERE created_at >= %s GROUP BY product_id", (e,))}
    out: list[dict[str, Any]] = []
    for p in list_products():
        if not p.track_stock and p.id not in in_range:
            continue
        moves = in_range.get(p.id or 0, {})
        closing = D(p.stock_qty - after.get(p.id or 0, Decimal(0)))
        net = D(sum(moves.values(), Decimal(0)))
        row: dict[str, Any] = {"product_id": p.id, "name": p.name, "category": p.category_name,
                               "opening": D(closing - net), "closing": closing, "cost": p.cost}
        for t in MOVE_TYPES:
            row[t] = moves.get(t, Decimal("0.00"))
        row["count_value"] = D(row["count"] * p.cost)
        out.append(row)
    return out
