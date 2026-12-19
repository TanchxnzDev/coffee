"""เครื่องมือที่ AI เรียกได้ — อ่านข้อมูลอย่างเดียว ห่อฟังก์ชันรายงานที่มีอยู่แล้ว

AI ไม่ได้เขียน SQL เอง และแก้ข้อมูลไม่ได้
TOOLS = รายการเครื่องมือแบบกลาง (ชื่อ, คำอธิบาย, JSON schema) → ตัวแปลงแต่ละเจ้าแปลงเป็นรูปแบบของตัวเอง
"""
from __future__ import annotations

import json
from datetime import date, timedelta
from decimal import Decimal
from typing import Any

from app import timeutil
from app import constants as C

_DATE = {"type": "string", "description": "วันที่รูปแบบ YYYY-MM-DD (ปี ค.ศ.)"}
_RANGE = {"type": "object", "properties": {"start": _DATE, "end": _DATE}, "required": ["start", "end"],
          "additionalProperties": False}
_NONE = {"type": "object", "properties": {}, "additionalProperties": False}

TOOLS: list[dict[str, Any]] = [
    {"name": "get_sales_summary", "schema": _RANGE,
     "description": "สรุปยอดขายช่วงวันที่ [start, end]: จำนวนบิล, ชิ้น, ยอดก่อน/หลังส่วนลด, ต้นทุน, กำไรขั้นต้น, "
                    "เฉลี่ยต่อบิล, จำนวนบิลที่ยกเลิก"},
    {"name": "get_daily_sales", "schema": _RANGE,
     "description": "ยอดขายรายวันในช่วง [start, end] (ไม่เกิน 92 วัน): วันที่, บิล, ยอดขาย, ต้นทุน, กำไร"},
    {"name": "get_top_products", "schema": {
        "type": "object", "additionalProperties": False, "required": ["start", "end"],
        "properties": {"start": _DATE, "end": _DATE,
                       "limit": {"type": "integer", "description": "จำนวนอันดับ (1-50) ค่าเริ่มต้น 10"}}},
     "description": "เมนูขายดีเรียงตามจำนวนชิ้นในช่วง [start, end]: ชื่อ, จำนวน, ยอดขาย, กำไร"},
    {"name": "get_payment_breakdown", "schema": _RANGE,
     "description": "ยอดขายแยกตามช่องทางชำระ (เงินสด / QR พร้อมเพย์ / บัตร) ในช่วง [start, end]"},
    {"name": "get_low_stock", "schema": _NONE,
     "description": "สินค้าที่ตัดสต็อกและคงเหลือต่ำกว่าหรือเท่ากับขั้นต่ำ ณ ตอนนี้ รวมรายการที่ยอดติดลบ (negative=true)"},
    {"name": "get_stock_movement", "schema": _RANGE,
     "description": "ความเคลื่อนไหวสต็อกต่อสินค้าในช่วง [start, end]: ยกมา, รับเข้า, ขาย, เบิกใช้, คืน, ปรับยอด, "
                    "ตรวจนับ, คงเหลือ, มูลค่าส่วนต่างจากการตรวจนับ"},
    {"name": "get_menu", "schema": _NONE,
     "description": "รายการเมนูทั้งหมด: ชื่อ, หมวด, ราคา, ต้นทุน, เปิดขายหรือไม่, ตัดสต็อกหรือไม่, คงเหลือ"},
]

BILL_TOOL = {"name": "get_bills", "schema": _RANGE,
             "description": "รายการบิลในช่วง [start, end] (สูงสุด 200 บิล): เลขบิล, เวลา, ยอด, ช่องทาง, สถานะ, รายการสินค้า"}


def tools_for(detail: bool) -> list[dict[str, Any]]:
    return TOOLS + ([BILL_TOOL] if detail else [])


def _d(text: Any, default: date) -> date:
    try:
        return date.fromisoformat(str(text)[:10])
    except (ValueError, TypeError):
        return default


def _range(args: dict[str, Any], max_days: int = 400) -> tuple[date, date]:
    today = timeutil.business_today()
    s, e = _d(args.get("start"), today), _d(args.get("end"), today)
    if s > e:
        s, e = e, s
    if (e - s).days > max_days:
        s = e - timedelta(days=max_days)
    return s, e


def _clean(obj: Any) -> Any:
    if isinstance(obj, Decimal):
        return float(obj)
    if isinstance(obj, (date,)):
        return obj.isoformat()
    if isinstance(obj, dict):
        return {k: _clean(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_clean(v) for v in obj]
    return obj


def run_tool(name: str, args: dict[str, Any] | None, detail: bool = False) -> dict[str, Any]:
    """เรียกเครื่องมือ คืน dict ที่แปลงเป็น JSON ได้ (error ก็คืนเป็น dict ให้ AI อ่าน)"""
    from app.models import order, product, report, stock_count

    args = args or {}
    try:
        if name == "get_sales_summary":
            s, e = _range(args)
            return _clean(report.summary(s, e))
        if name == "get_daily_sales":
            s, e = _range(args, 92)
            return {"days": _clean(report.daily(s, e))}
        if name == "get_top_products":
            s, e = _range(args)
            limit = max(1, min(50, int(args.get("limit") or 10)))
            return {"start": s.isoformat(), "end": e.isoformat(), "top": _clean(report.top_products(s, e, limit))}
        if name == "get_payment_breakdown":
            s, e = _range(args)
            rows = report.by_payment(s, e)
            return {"payments": [{"method": C.PAYMENT_METHODS.get(r["method"] or "", "-"), "bills": r["bills"],
                                  "revenue": float(r["revenue"])} for r in rows]}
        if name == "get_low_stock":
            return {"items": [{"name": p.name, "qty": float(p.stock_qty), "min_stock": float(p.min_stock),
                               "negative": p.stock_qty < 0} for p in product.low_stock()]}
        if name == "get_stock_movement":
            s, e = _range(args, 92)
            return {"rows": _clean([{k: v for k, v in r.items() if k != "product_id"}
                                    for r in stock_count.movement_summary(s, e)])}
        if name == "get_menu":
            return {"menu": [{"name": p.name, "category": p.category_name, "price": float(p.price),
                              "cost": float(p.cost), "active": p.is_active, "track_stock": p.track_stock,
                              "stock_qty": float(p.stock_qty) if p.track_stock else None}
                             for p in product.list_products()]}
        if name == "get_bills" and detail:
            s, e = _range(args, 31)
            bills = order.list_orders(s, e)[:200]
            out = []
            for o in bills:
                full = order.get_order(o.id)
                out.append({"no": o.order_no, "time": str(o.completed_at or o.created_at),
                            "total": float(o.grand_total), "method": C.PAYMENT_METHODS.get(o.payment_method or "", "-"),
                            "status": C.ORDER_STATUS[o.status],
                            "items": [f"{i.product_name} x{i.quantity}" for i in full.items]})
            return {"bills": out}
        return {"error": f"ไม่รู้จักเครื่องมือ {name}"}
    except Exception as exc:  # ให้ AI รู้ว่าเครื่องมือพัง แทนที่จะเดาตัวเลข
        return {"error": f"{type(exc).__name__}: {exc}"}


def tool_result_text(result: dict[str, Any]) -> str:
    return json.dumps(result, ensure_ascii=False)
