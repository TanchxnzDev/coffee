"""แปลง event เป็นข้อความภาษาไทยสำหรับแชต (ใช้ร่วมกันทุกช่องทาง: Telegram, LINE, ...)"""
from __future__ import annotations

from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Any

from app import timeutil
from app import constants as C
from app.utils.formatting import money, qty, thai_date


def _m(v: Any) -> str:
    return money(Decimal(str(v or 0)))


def day_summary(day: date | None = None) -> dict[str, Any]:
    """สรุปยอดประจำวัน (เก็บเป็น snapshot ใน payload ของ day.closed)"""
    from app.models import product, report, stock_count

    d = day or timeutil.business_today()
    s = report.summary(d, d)
    return {
        "date": d.isoformat(),
        "bills": s["bills"], "items": s["items"], "revenue": str(s["revenue"]), "cost": str(s["cost"]),
        "profit": str(s["profit"]), "discount": str(s["discount"]), "avg_bill": str(s["avg_bill"]),
        "voided": s["voided"],
        "top": [{"name": t["name"], "qty": t["qty"], "revenue": str(t["revenue"])} for t in report.top_products(d, d, 5)],
        "payment": [{"method": p["method"], "bills": p["bills"], "revenue": str(p["revenue"])}
                    for p in report.by_payment(d, d)],
        "low_stock": [{"name": p.name, "qty": str(p.stock_qty), "min": str(p.min_stock)} for p in product.low_stock()],
        "negative_stock": [{"name": p.name, "qty": str(p.stock_qty)} for p in product.negative_stock()],
        "count_due": len(stock_count.due_products()),
    }


def format_day_summary(s: dict[str, Any], shop: str, ai_text: str = "") -> str:
    d = date.fromisoformat(s["date"])
    lines = [f"☕ {shop}", f"📊 สรุปยอดวันที่ {thai_date(d)}", "",
             f"ยอดขายสุทธิ  {_m(s['revenue'])}", f"จำนวนบิล  {s['bills']} บิล ({s['items']} ชิ้น)",
             f"เฉลี่ยต่อบิล  {_m(s['avg_bill'])}", f"กำไรขั้นต้น  {_m(s['profit'])}"]
    if Decimal(s["discount"] or 0):
        lines.append(f"ส่วนลดรวม  {_m(s['discount'])}")
    if s["voided"]:
        lines.append(f"⚠️ ยกเลิกบิล  {s['voided']} บิล")
    if s["payment"]:
        lines += ["", "💳 ช่องทางชำระ"] + [
            f"• {C.PAYMENT_METHODS.get(p['method'] or '', '-')}: {_m(p['revenue'])} ({p['bills']} บิล)" for p in s["payment"]]
    if s["top"]:
        lines += ["", "🏆 ขายดี"] + [f"{i}. {t['name']} × {t['qty']}" for i, t in enumerate(s["top"], 1)]
    if s.get("negative_stock"):
        lines += ["", f"🔴 สต็อกติดลบ {len(s['negative_stock'])} รายการ (ควรตรวจนับ)"] + [
            f"• {p['name']} {qty(p['qty'])}" for p in s["negative_stock"][:8]]
    if s["low_stock"]:
        lines += ["", f"📦 ใกล้หมด {len(s['low_stock'])} รายการ"] + [
            f"• {p['name']} เหลือ {qty(p['qty'])}" for p in s["low_stock"][:8]]
    if s.get("count_due"):
        lines.append(f"✅ ถึงรอบตรวจนับ {s['count_due']} รายการ")
    if ai_text:
        lines += ["", "🤖 AI สรุป", ai_text.strip()]
    return "\n".join(lines)


def format_event(event: str, p: dict[str, Any], shop: str) -> str:
    if event == "day.closed":
        return format_day_summary(p["summary"], shop, p.get("ai_text", ""))
    if event == "order.completed":
        return (f"🧾 บิล {p['order_no']}  {_m(p['grand_total'])}  "
                f"({C.PAYMENT_METHODS.get(p.get('method') or '', '-')}) โดย {p.get('username') or '-'}")
    if event == "order.voided":
        back = f"\n⏪ ยกเลิกย้อนหลัง — บิลของวันที่ {p.get('business_date')}" if p.get("backdated") else ""
        return (f"⚠️ ยกเลิกบิล {p['order_no']}\nยอด {_m(p['grand_total'])}\n"
                f"เหตุผล: {p.get('reason') or '-'}\nโดย: {p.get('username') or '-'}{back}")
    if event == "stock.low":
        return "📦 สินค้าใกล้หมด\n" + "\n".join(
            f"• {i['name']} เหลือ {qty(i['qty'])} (ขั้นต่ำ {qty(i['min'])})" for i in p["items"])
    if event == "stock.count_completed":
        return (f"✅ ยืนยันใบตรวจนับ {p['count_no']}\nปรับยอด {p['adjusted']} รายการ, ตรง {p['unchanged']}, "
                f"ข้าม {p['skipped']}\nมูลค่าส่วนต่าง {_m(p['value'])}")
    if event == "backup.completed":
        return f"💾 สำรองข้อมูลแล้ว ({p.get('file', '')})"
    if event == "backup.failed":
        return f"❌ สำรองข้อมูลไม่สำเร็จ\n{p.get('error', '')}"
    if event == "system.db_down":
        return f"🔴 ฐานข้อมูลของร้านเชื่อมต่อไม่ได้มา {p.get('minutes', '?')} นาทีแล้ว — ตรวจสอบ XAMPP/ไฟ/เครื่อง"
    if event == "test":
        return f"✅ ทดสอบการเชื่อมต่อจาก Coffee POS ({shop}) สำเร็จ\n{datetime.now():%d/%m/%Y %H:%M}"
    return f"[{event}] {p}"


def sales_text(start: date, end: date, title: str) -> str:
    """ข้อความตอบคำสั่ง /ยอด"""
    from app.models import report

    s = report.summary(start, end)
    top = report.top_products(start, end, 3)
    period = thai_date(start) if start == end else f"{thai_date(start)} – {thai_date(end)}"
    lines = [f"📊 {title} ({period})", f"ยอดขาย {_m(s['revenue'])} • {s['bills']} บิล",
             f"กำไรขั้นต้น {_m(s['profit'])} • เฉลี่ย/บิล {_m(s['avg_bill'])}"]
    if s["voided"]:
        lines.append(f"ยกเลิก {s['voided']} บิล")
    if top:
        lines.append("ขายดี: " + ", ".join(f"{t['name']} ×{t['qty']}" for t in top))
    return "\n".join(lines)


def stock_text() -> str:
    from app.models import product, stock_count

    low = product.low_stock()
    negative = product.negative_stock()
    due = stock_count.due_products()
    lines = ["📦 สต็อก"]
    if negative:
        lines += [f"🔴 ติดลบ {len(negative)} รายการ (ควรตรวจนับ):"] + [f"• {p.name} {qty(p.stock_qty)}" for p in negative[:10]]
    lines += ([f"ใกล้หมด {len(low)} รายการ:"] + [f"• {p.name} เหลือ {qty(p.stock_qty)} (ขั้นต่ำ {qty(p.min_stock)})"
                                                for p in low[:15]]) if low else ["ไม่มีสินค้าใกล้หมด ✅"]
    if due:
        lines.append(f"ถึงรอบตรวจนับ {len(due)} รายการ: " + ", ".join(p.name for p in due[:10]))
    return "\n".join(lines)


def period_from_arg(arg: str) -> tuple[date, date, str]:
    today = timeutil.business_today()
    a = arg.strip().lower()
    if a in ("7", "7วัน", "week", "สัปดาห์"):
        return today - timedelta(days=6), today, "ยอด 7 วันล่าสุด"
    if a in ("เดือน", "month", "m"):
        return today.replace(day=1), today, "ยอดเดือนนี้"
    if a in ("เมื่อวาน", "yesterday", "y"):
        y = today - timedelta(days=1)
        return y, y, "ยอดเมื่อวาน"
    return today, today, "ยอดวันนี้"
