"""รายงานยอดขาย (คืนค่าเป็น dict/list ล้วน — นำไปแสดงผล, export Excel หรือส่งให้ AI สรุปต่อได้)

นับเฉพาะบิล status='completed' ตามวันทำการ (orders.business_date — ตั้งเวลาตัดยอดได้)
กำไร = ยอดขายสุทธิ - ต้นทุน ณ วันที่ขาย (unit_cost ที่ snapshot ไว้ใน order_items)
"""
from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal
from typing import Any

from app.database import get_db
from app.utils.formatting import D


def _range(start: date, end: date) -> tuple[date, date]:
    """ช่วงวันทำการ [start, end] ใช้กับ business_date >= s AND business_date < e"""
    return start, end + timedelta(days=1)


def summary(start: date, end: date) -> dict[str, Any]:
    s, e = _range(start, end)
    db = get_db()
    o = db.query_one(
        "SELECT COUNT(*) AS bills, COALESCE(SUM(total),0) AS gross, COALESCE(SUM(discount),0) AS discount,"
        " COALESCE(SUM(grand_total),0) AS revenue FROM orders"
        " WHERE status='completed' AND business_date >= %s AND business_date < %s", (s, e)) or {}
    c = db.query_one(
        "SELECT COALESCE(SUM(i.unit_cost * i.quantity),0) AS cost, COALESCE(SUM(i.quantity),0) AS items"
        " FROM order_items i JOIN orders o ON o.id = i.order_id"
        " WHERE o.status='completed' AND o.business_date >= %s AND o.business_date < %s", (s, e)) or {}
    voided = db.scalar(
        "SELECT COUNT(*) FROM orders WHERE status='voided' AND business_date >= %s AND business_date < %s", (s, e))
    revenue, cost = D(o.get("revenue")), D(c.get("cost"))
    bills = int(o.get("bills") or 0)
    return {
        "start": start, "end": end, "bills": bills,
        "items": int(c.get("items") or 0),
        "gross": D(o.get("gross")), "discount": D(o.get("discount")),
        "revenue": revenue, "cost": cost, "profit": D(revenue - cost),
        "avg_bill": D(revenue / bills) if bills else Decimal("0.00"),
        "voided": int(voided or 0),
    }


def daily(start: date, end: date) -> list[dict[str, Any]]:
    s, e = _range(start, end)
    revenue = {r["day"]: r for r in get_db().query(
        "SELECT business_date AS day, COUNT(*) AS bills, SUM(grand_total) AS revenue FROM orders"
        " WHERE status='completed' AND business_date >= %s AND business_date < %s GROUP BY business_date", (s, e))}
    cost = {r["day"]: r["cost"] for r in get_db().query(
        "SELECT o.business_date AS day, SUM(i.unit_cost * i.quantity) AS cost"
        " FROM order_items i JOIN orders o ON o.id = i.order_id"
        " WHERE o.status='completed' AND o.business_date >= %s AND o.business_date < %s"
        " GROUP BY o.business_date", (s, e))}
    out: list[dict[str, Any]] = []
    d = start
    while d <= end:
        r = revenue.get(d)
        rev = D(r["revenue"]) if r else Decimal("0.00")
        cst = D(cost.get(d))
        out.append({"day": d, "bills": int(r["bills"]) if r else 0, "revenue": rev, "cost": cst,
                    "profit": D(rev - cst)})
        d += timedelta(days=1)
    return out


def top_products(start: date, end: date, limit: int = 10) -> list[dict[str, Any]]:
    s, e = _range(start, end)
    rows = get_db().query(
        "SELECT p.id, p.name, SUM(i.quantity) AS qty, SUM(i.subtotal) AS revenue,"
        " SUM(i.subtotal - i.unit_cost * i.quantity) AS profit"
        " FROM order_items i JOIN orders o ON o.id = i.order_id JOIN products p ON p.id = i.product_id"
        " WHERE o.status='completed' AND o.business_date >= %s AND o.business_date < %s"
        " GROUP BY p.id, p.name ORDER BY qty DESC, revenue DESC LIMIT %s", (s, e, limit))
    return [{"rank": n + 1, "name": r["name"], "qty": int(r["qty"]), "revenue": D(r["revenue"]),
             "profit": D(r["profit"])} for n, r in enumerate(rows)]


def by_payment(start: date, end: date) -> list[dict[str, Any]]:
    s, e = _range(start, end)
    rows = get_db().query(
        "SELECT payment_method, COUNT(*) AS bills, SUM(grand_total) AS revenue FROM orders"
        " WHERE status='completed' AND business_date >= %s AND business_date < %s"
        " GROUP BY payment_method ORDER BY revenue DESC", (s, e))
    return [{"method": r["payment_method"], "bills": int(r["bills"]), "revenue": D(r["revenue"])} for r in rows]
