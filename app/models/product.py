"""เมนู/สินค้า และตัวเลือก (ขนาด / ความหวาน / ท็อปปิ้ง)"""
from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any

from app.database import get_db
from app.models import setting
from app.errors import NotFoundError, ValidationError
from app.utils.formatting import D


@dataclass
class ProductOption:
    id: int | None
    option_type: str          # size | sweetness | topping
    option_name: str
    price_delta: Decimal = Decimal("0.00")
    sort_order: int = 0

    @classmethod
    def from_row(cls, r: dict[str, Any]) -> "ProductOption":
        return cls(id=r["id"], option_type=r["option_type"], option_name=r["option_name"],
                   price_delta=D(r["price_delta"]), sort_order=r["sort_order"])


@dataclass
class Product:
    id: int | None
    category_id: int
    name: str
    price: Decimal
    cost: Decimal = Decimal("0.00")
    barcode: str | None = None
    image_path: str | None = None
    is_active: bool = True
    track_stock: bool = False
    stock_qty: Decimal = Decimal("0.00")
    min_stock: Decimal = Decimal("0.00")
    count_frequency: str = "none"      # รอบตรวจนับ: none / daily / weekly / monthly (ตั้งที่หน้าตรวจนับ)
    category_name: str = ""
    options: list[ProductOption] = field(default_factory=list)

    @classmethod
    def from_row(cls, r: dict[str, Any]) -> "Product":
        return cls(
            id=r["id"], category_id=r["category_id"], name=r["name"],
            price=D(r["price"]), cost=D(r["cost"]), barcode=r["barcode"],
            image_path=r["image_path"], is_active=bool(r["is_active"]),
            track_stock=bool(r["track_stock"]), stock_qty=D(r["stock_qty"]),
            min_stock=D(r["min_stock"]), count_frequency=r.get("count_frequency") or "none",
            category_name=r.get("category_name") or "",
        )

    @property
    def is_low_stock(self) -> bool:
        return self.track_stock and self.stock_qty <= self.min_stock

    def options_of(self, option_type: str) -> list[ProductOption]:
        return [o for o in self.options if o.option_type == option_type]


_SELECT = """
    SELECT p.*, c.name AS category_name
    FROM products p JOIN categories c ON c.id = p.category_id
"""


def list_products(category_id: int | None = None, search: str = "",
                  active_only: bool = False, with_options: bool = False) -> list[Product]:
    where: list[str] = []
    params: list[Any] = []
    if category_id:
        where.append("p.category_id = %s")
        params.append(category_id)
    if search:
        where.append("(p.name LIKE %s OR p.barcode LIKE %s)")
        like = f"%{search.strip()}%"
        params += [like, like]
    if active_only:
        where.append("p.is_active = 1 AND c.is_active = 1")
    sql = _SELECT + (" WHERE " + " AND ".join(where) if where else "") + " ORDER BY c.sort_order, c.name, p.name"
    products = [Product.from_row(r) for r in get_db().query(sql, params)]
    if with_options and products:
        _attach_options(products)
    return products


def _attach_options(products: list[Product]) -> None:
    ids = [p.id for p in products if p.id is not None]
    placeholders = ",".join(["%s"] * len(ids))
    rows = get_db().query(
        f"SELECT * FROM product_options WHERE product_id IN ({placeholders}) ORDER BY option_type, sort_order, id",
        ids,
    )
    by_pid: dict[int, list[ProductOption]] = {}
    for r in rows:
        by_pid.setdefault(r["product_id"], []).append(ProductOption.from_row(r))
    for p in products:
        p.options = by_pid.get(p.id or 0, [])


def get(product_id: int) -> Product:
    r = get_db().query_one(_SELECT + " WHERE p.id = %s", (product_id,))
    if not r:
        raise NotFoundError("ไม่พบเมนูนี้ (อาจถูกลบไปแล้ว)")
    p = Product.from_row(r)
    _attach_options([p])
    return p


def find_by_barcode(barcode: str) -> Product | None:
    code = barcode.strip()
    if not code:
        return None
    r = get_db().query_one(_SELECT + " WHERE p.barcode = %s", (code,))
    if not r:
        # ปืนยิงตอนแป้นค้างภาษาไทย → ตัวอักษรเพี้ยน ลองแปลงกลับตามตำแหน่งแป้น
        from app.services.barcode import from_thai_layout
        alt = from_thai_layout(code)
        if alt and alt != code:
            r = get_db().query_one(_SELECT + " WHERE p.barcode = %s", (alt,))
    if not r:
        return None
    p = Product.from_row(r)
    _attach_options([p])
    return p


def validate(p: Product) -> None:
    if not p.name.strip():
        raise ValidationError("กรุณาใส่ชื่อเมนู")
    if not p.category_id:
        raise ValidationError("กรุณาเลือกหมวด")
    if p.price < 0 or p.cost < 0:
        raise ValidationError("ราคาและต้นทุนต้องไม่ติดลบ")
    if p.min_stock < 0:
        raise ValidationError("จำนวนขั้นต่ำต้องไม่ติดลบ")
    for o in p.options:
        if not o.option_name.strip():
            raise ValidationError("ตัวเลือกต้องมีชื่อ")
        if o.option_type not in ("size", "sweetness", "topping"):
            raise ValidationError("ประเภทตัวเลือกไม่ถูกต้อง")


AUDIT_FIELDS = ("name", "category_id", "price", "cost", "barcode", "is_active", "track_stock", "min_stock")


def _audit_view(p: Product) -> dict[str, Any]:
    d = {f: getattr(p, f) for f in AUDIT_FIELDS}
    d["options"] = ", ".join(f"{o.option_name}+{o.price_delta}" for o in p.options)
    return d


def save(p: Product) -> int:
    """บันทึกเมนู + ตัวเลือกทั้งหมดใน transaction เดียว (ไม่แตะ stock_qty — ใช้ models.stock)
    audit: บันทึกค่าเก่า → ใหม่ ของราคา/ต้นทุน/ชื่อ/สถานะ ฯลฯ"""
    validate(p)
    barcode = (p.barcode or "").strip() or None
    db = get_db()
    before = _audit_view(get(p.id)) if p.id else None
    if barcode:
        dup = db.query_one("SELECT id, name FROM products WHERE barcode = %s AND id <> %s", (barcode, p.id or 0))
        if dup:
            raise ValidationError(f"บาร์โค้ดนี้ใช้กับเมนู \"{dup['name']}\" แล้ว")
    with db.transaction() as cur:
        values = (p.category_id, p.name.strip(), p.price, p.cost, barcode, p.image_path,
                  int(p.is_active), int(p.track_stock), p.min_stock)
        if p.id is None:
            cur.execute(
                "INSERT INTO products (category_id, name, price, cost, barcode, image_path, is_active, track_stock, min_stock)"
                " VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)", values)
            p.id = cur.lastrowid
        else:
            cur.execute(
                "UPDATE products SET category_id=%s, name=%s, price=%s, cost=%s, barcode=%s, image_path=%s,"
                " is_active=%s, track_stock=%s, min_stock=%s WHERE id=%s", values + (p.id,))
        cur.execute("DELETE FROM product_options WHERE product_id = %s", (p.id,))
        for i, o in enumerate(p.options):
            cur.execute(
                "INSERT INTO product_options (product_id, option_type, option_name, price_delta, sort_order)"
                " VALUES (%s,%s,%s,%s,%s)", (p.id, o.option_type, o.option_name.strip(), o.price_delta, i))
    assert p.id is not None
    after = _audit_view(p)
    after["barcode"] = barcode
    after["name"] = p.name.strip()
    setting.audit_change("product_created" if before is None else "product_updated", "product", p.id, before,
                         after, product=p.name.strip())
    return p.id


def delete(product_id: int) -> str:
    """ลบเมนู ถ้ามีประวัติขายแล้วจะ 'ปิดขาย' แทนการลบ (รักษารายงานย้อนหลัง)

    คืนค่า "deleted" หรือ "deactivated"
    """
    db = get_db()
    name = db.scalar("SELECT name FROM products WHERE id = %s", (product_id,))
    sold = db.scalar("SELECT COUNT(*) FROM order_items WHERE product_id = %s", (product_id,))
    if sold:
        db.execute("UPDATE products SET is_active = 0 WHERE id = %s", (product_id,))
        setting.audit(None, "product_deactivated", {"entity": "product", "id": product_id, "product": name})
        return "deactivated"
    db.execute("DELETE FROM products WHERE id = %s", (product_id,))
    setting.audit(None, "product_deleted", {"entity": "product", "id": product_id, "product": name})
    return "deleted"


def negative_stock() -> list[Product]:
    """สินค้าที่ยอดในระบบติดลบ (ขายเกินที่รับเข้า) — ควรตรวจนับ/ปรับยอด"""
    rows = get_db().query(_SELECT + " WHERE p.track_stock = 1 AND p.stock_qty < 0 ORDER BY p.stock_qty, p.name")
    return [Product.from_row(r) for r in rows]


def low_stock() -> list[Product]:
    rows = get_db().query(_SELECT + " WHERE p.track_stock = 1 AND p.is_active = 1 AND p.stock_qty <= p.min_stock ORDER BY p.name")
    return [Product.from_row(r) for r in rows]
