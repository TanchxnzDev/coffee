"""ใบกำกับภาษีเต็มรูป (ออกจากบิลที่ชำระแล้ว)

กฎ:
- ออกได้เฉพาะร้านที่จด VAT (เปิด VAT + มีเลขผู้เสียภาษี 13 หลัก) และบิลที่ชำระแล้ว
- 1 บิล มีใบกำกับที่ยังใช้งานได้ 1 ใบ — ยกเลิกแล้วออกใหม่ได้ (เลขใหม่ อ้างอิงใบเดิม)
- เลขที่ INV-ปปดด-ลำดับ ต่อเนื่องรายเดือน ไม่ซ้ำ/ไม่ข้าม แม้หลายเครื่องออกพร้อมกัน (ล็อกแถวตัวนับ)
- วันที่ในใบ = วันที่ขาย (วันทำการของบิล) — เวลาออกใบจริงเก็บแยกใน issued_at
- เก็บสำเนาข้อมูลผู้ซื้อ/ผู้ขาย ณ วันออก (แก้ข้อมูลลูกค้า/ร้านภายหลัง ใบเก่าไม่เปลี่ยน)
- ยกเลิกใบกำกับได้เฉพาะผู้ดูแล + ต้องมีเหตุผล — บิลที่มีใบกำกับใช้งานอยู่ ห้าม void (ดู order.void_order)
"""
from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from app import station
from app.config import ShopConfig
from app.database import get_db
from app.errors import NotFoundError, PermissionDenied, ValidationError
from app.models import setting, shop_info
from app.utils.formatting import D
from app.utils.thaitext import vat_inclusive

log = logging.getLogger(__name__)

HEAD_OFFICE = "สำนักงานใหญ่"


@dataclass
class Buyer:
    name: str
    branch: str = HEAD_OFFICE
    tax_id: str = ""
    address: str = ""
    contact: str = ""
    phone: str = ""
    email: str = ""

    def cleaned(self) -> "Buyer":
        b = Buyer(*(str(getattr(self, k) or "").strip() for k in
                    ("name", "branch", "tax_id", "address", "contact", "phone", "email")))
        b.tax_id = "".join(c for c in b.tax_id if c.isdigit())
        b.branch = normalize_branch(b.branch)
        return b


@dataclass
class TaxInvoice:
    id: int
    invoice_no: str
    order_id: int
    order_no: str
    invoice_date: date
    status: str
    buyer: Buyer
    seller: dict[str, Any]
    reference: str
    note: str
    total: Decimal
    discount: Decimal
    grand_total: Decimal
    vat_rate: Decimal
    vat_amount: Decimal
    before_vat: Decimal
    issued_at: datetime
    issued_by_name: str = ""
    cancel_reason: str = ""
    replaces_no: str = ""
    extra: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_row(cls, r: dict[str, Any]) -> "TaxInvoice":
        return cls(
            id=r["id"], invoice_no=r["invoice_no"], order_id=r["order_id"], order_no=r.get("order_no") or "",
            invoice_date=r["invoice_date"], status=r["status"],
            buyer=Buyer(r["buyer_name"], r["buyer_branch"], r["buyer_tax_id"] or "", r["buyer_address"] or "",
                        r["buyer_contact"] or "", r["buyer_phone"] or "", r["buyer_email"] or ""),
            seller=json.loads(r["seller_json"] or "{}"), reference=r["reference"] or "", note=r["note"] or "",
            total=D(r["total"]), discount=D(r["discount"]), grand_total=D(r["grand_total"]),
            vat_rate=D(r["vat_rate"]), vat_amount=D(r["vat_amount"]), before_vat=D(r["before_vat"]),
            issued_at=r["issued_at"], issued_by_name=r.get("issued_by_name") or "",
            cancel_reason=r["cancel_reason"] or "", replaces_no=r.get("replaces_no") or "",
        )


def normalize_branch(branch: str) -> str:
    """'', 'สำนักงานใหญ่', '00000' → สำนักงานใหญ่ / '1', '00001' → สาขาที่ 00001 / อื่น ๆ ใช้ตามที่พิมพ์"""
    b = (branch or "").strip()
    if not b or b in (HEAD_OFFICE, "00000", "0", "head office", "Head Office"):
        return HEAD_OFFICE
    digits = b.replace("สาขาที่", "").replace("สาขา", "").strip()
    if digits.isdigit():
        return HEAD_OFFICE if int(digits) == 0 else f"สาขาที่ {int(digits):05d}"
    return b


def validate_buyer(b: Buyer) -> Buyer:
    b = b.cleaned()
    if not b.name:
        raise ValidationError("กรุณาใส่ชื่อผู้ซื้อ (บุคคล/บริษัท)")
    if b.tax_id and len(b.tax_id) != 13:
        raise ValidationError("เลขประจำตัวผู้เสียภาษีของผู้ซื้อต้องมี 13 หลัก (หรือเว้นว่าง)")
    if len(b.name) > 200 or len(b.address) > 500:
        raise ValidationError("ชื่อหรือที่อยู่ผู้ซื้อยาวเกินไป")
    return b


def _seller_snapshot(shop: ShopConfig) -> dict[str, Any]:
    return {"name": shop.name, "legal_name": shop_info.seller_name(shop), "branch": shop.branch or HEAD_OFFICE,
            "address": shop.address, "phone": shop.phone, "tax_id": shop.tax_id, "vat_rate": shop.vat_rate,
            "footer": shop.receipt_footer}


def _next_number(cur: Any, day: date) -> str:
    period = day.strftime("%y%m")
    cur.execute("INSERT INTO doc_counters (doc_type, period, last_no) VALUES ('INV', %s, 1)"
                " ON DUPLICATE KEY UPDATE last_no = last_no + 1", (period,))
    cur.execute("SELECT last_no FROM doc_counters WHERE doc_type='INV' AND period=%s FOR UPDATE", (period,))
    return f"INV-{period}-{int(cur.fetchone()['last_no']):04d}"


def _save_customer(cur: Any, b: Buyer) -> int:
    if b.tax_id:
        cur.execute("SELECT id FROM customers WHERE tax_id=%s AND branch=%s LIMIT 1", (b.tax_id, b.branch))
    else:
        cur.execute("SELECT id FROM customers WHERE name=%s AND (tax_id IS NULL OR tax_id='') LIMIT 1", (b.name,))
    row = cur.fetchone()
    vals = (b.name, b.branch, b.tax_id or None, b.address or None, b.contact or None, b.phone or None,
            b.email or None)
    if row:
        cur.execute("UPDATE customers SET name=%s, branch=%s, tax_id=%s, address=%s, contact_name=%s, phone=%s,"
                    " email=%s WHERE id=%s", (*vals, row["id"]))
        return int(row["id"])
    cur.execute("INSERT INTO customers (name, branch, tax_id, address, contact_name, phone, email)"
                " VALUES (%s,%s,%s,%s,%s,%s,%s)", vals)
    return int(cur.lastrowid)


def issue(order_id: int, buyer: Buyer, user_id: int | None, shop: ShopConfig, reference: str = "",
          note: str = "", remember_customer: bool = True) -> TaxInvoice:
    if not shop_info.vat_registered(shop):
        raise ValidationError("ร้านยังไม่ได้ตั้งค่าการจด VAT\n"
                              "ตั้งที่ ตั้งค่า → ข้อมูลร้าน: เปิด VAT และใส่เลขผู้เสียภาษี 13 หลัก")
    b = validate_buyer(buyer)
    reference, note = reference.strip()[:60], note.strip()[:255]
    with get_db().transaction() as cur:
        cur.execute("SELECT id, order_no, status, total, discount, grand_total, business_date,"
                    " DATE(completed_at) AS paid_date FROM orders WHERE id=%s FOR UPDATE", (order_id,))
        o = cur.fetchone()
        if not o:
            raise NotFoundError("ไม่พบบิล")
        if o["status"] != "completed":
            raise ValidationError("ออกใบกำกับภาษีได้เฉพาะบิลที่ชำระแล้ว")
        cur.execute("SELECT invoice_no FROM tax_invoices WHERE order_id=%s AND status='issued'", (order_id,))
        dup = cur.fetchone()
        if dup:
            raise ValidationError(f"บิลนี้ออกใบกำกับภาษีแล้ว เลขที่ {dup['invoice_no']}\n"
                                  "ถ้าข้อมูลผิด ให้ยกเลิกใบเดิมก่อนแล้วออกใหม่")
        cur.execute("SELECT id FROM tax_invoices WHERE order_id=%s AND status='cancelled' ORDER BY id DESC LIMIT 1",
                    (order_id,))
        prev = cur.fetchone()
        day = o["business_date"] or o["paid_date"]
        rate = Decimal(str(shop.vat_rate))
        grand = D(o["grand_total"])
        vat, base = vat_inclusive(grand, rate)
        number = _next_number(cur, day)
        customer_id = _save_customer(cur, b) if remember_customer else None
        cur.execute(
            "INSERT INTO tax_invoices (invoice_no, order_id, customer_id, station_id, invoice_date, buyer_name,"
            " buyer_branch, buyer_tax_id, buyer_address, buyer_contact, buyer_phone, buyer_email, seller_json,"
            " reference, note, total, discount, grand_total, vat_rate, vat_amount, before_vat, replaces_id,"
            " issued_by) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
            (number, order_id, customer_id, station.current_id(), day, b.name, b.branch, b.tax_id or None,
             b.address or None, b.contact or None, b.phone or None, b.email or None,
             json.dumps(_seller_snapshot(shop), ensure_ascii=False), reference or None, note or None,
             D(o["total"]), D(o["discount"]), grand, rate, vat, base, prev["id"] if prev else None, user_id))
        inv_id = int(cur.lastrowid)
    setting.audit(user_id, "tax_invoice_issued", {"invoice_no": number, "order_no": o["order_no"],
                                                  "buyer": b.name, "buyer_tax_id": b.tax_id,
                                                  "grand_total": str(grand)})
    return get(inv_id)


def cancel(invoice_id: int, user_id: int | None, reason: str) -> None:
    if not reason.strip():
        raise ValidationError("กรุณาระบุเหตุผลการยกเลิกใบกำกับภาษี")
    if user_id is not None and get_db().scalar("SELECT role FROM users WHERE id=%s", (user_id,)) != "admin":
        raise PermissionDenied("ยกเลิกใบกำกับภาษีได้เฉพาะผู้ดูแล")
    with get_db().transaction() as cur:
        cur.execute("SELECT invoice_no, status FROM tax_invoices WHERE id=%s FOR UPDATE", (invoice_id,))
        r = cur.fetchone()
        if not r:
            raise NotFoundError("ไม่พบใบกำกับภาษี")
        if r["status"] != "issued":
            raise ValidationError("ใบกำกับภาษีนี้ถูกยกเลิกไปแล้ว")
        cur.execute("UPDATE tax_invoices SET status='cancelled', cancelled_at=NOW(), cancelled_by=%s,"
                    " cancel_reason=%s WHERE id=%s", (user_id, reason.strip()[:255], invoice_id))
    setting.audit(user_id, "tax_invoice_cancelled", {"invoice_no": r["invoice_no"], "reason": reason.strip()})


_SELECT = ("SELECT t.*, o.order_no, u.username AS issued_by_name, p.invoice_no AS replaces_no"
           " FROM tax_invoices t JOIN orders o ON o.id = t.order_id"
           " LEFT JOIN users u ON u.id = t.issued_by LEFT JOIN tax_invoices p ON p.id = t.replaces_id")


def get(invoice_id: int) -> TaxInvoice:
    r = get_db().query_one(_SELECT + " WHERE t.id=%s", (invoice_id,))
    if not r:
        raise NotFoundError("ไม่พบใบกำกับภาษี")
    return TaxInvoice.from_row(r)


def active_for_order(order_id: int) -> TaxInvoice | None:
    r = get_db().query_one(_SELECT + " WHERE t.order_id=%s AND t.status='issued'", (order_id,))
    return TaxInvoice.from_row(r) if r else None


def list_invoices(start: date, end: date) -> list[TaxInvoice]:
    rows = get_db().query(_SELECT + " WHERE t.invoice_date BETWEEN %s AND %s ORDER BY t.invoice_no", (start, end))
    return [TaxInvoice.from_row(r) for r in rows]


def search_customers(q: str, limit: int = 20) -> list[dict[str, Any]]:
    q = q.strip()
    if not q:
        return get_db().query("SELECT * FROM customers ORDER BY updated_at DESC LIMIT %s", (limit,))
    like = f"%{q}%"
    return get_db().query("SELECT * FROM customers WHERE name LIKE %s OR tax_id LIKE %s OR phone LIKE %s"
                          " ORDER BY updated_at DESC LIMIT %s", (like, like, like, limit))


def buyer_from_customer(c: dict[str, Any]) -> Buyer:
    return Buyer(c["name"], c["branch"], c["tax_id"] or "", c["address"] or "", c["contact_name"] or "",
                 c["phone"] or "", c["email"] or "")
