"""คำสั่งแชตสองทาง (ใช้ร่วมกันทุกช่องทางที่รับข้อความได้ เช่น Telegram)

ทุกคำสั่งอ่านอย่างเดียว ไม่มีคำสั่งแก้ข้อมูลผ่านแชต
"""
from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from app.plugins import formatters
from app.plugins.base import PluginError

if TYPE_CHECKING:
    from app.plugins.manager import PluginManager

log = logging.getLogger(__name__)

HELP = """คำสั่งที่ใช้ได้
/ยอด หรือ /today — ยอดวันนี้
/ยอด เมื่อวาน | /ยอด 7 | /ยอด เดือน
/สต็อก หรือ /stock — สินค้าใกล้หมด + ถึงรอบนับ
/ถาม <คำถาม> หรือ /ask — ถาม AI เรื่องยอดขาย/สต็อก
/help — คำสั่งทั้งหมด"""

BOT_COMMANDS = [("today", "ยอดขายวันนี้"), ("sales", "ยอด: /sales 7 หรือ /sales month"),
                ("stock", "สินค้าใกล้หมด"), ("ask", "ถาม AI: /ask คำถาม"), ("help", "คำสั่งทั้งหมด")]


def handle(text: str, manager: "PluginManager") -> str:
    """รับข้อความจากแชต คืนข้อความตอบกลับ (ไม่ใช่คำสั่ง → คืน "")"""
    text = (text or "").strip()
    if not text.startswith("/"):
        return ""
    cmd, _, arg = text[1:].partition(" ")
    cmd = cmd.split("@")[0].lower()       # /today@MyBot → today
    try:
        if cmd in ("ยอด", "today", "sales", "ขาย"):
            start, end, title = formatters.period_from_arg(arg)
            return formatters.sales_text(start, end, title)
        if cmd in ("สต็อก", "stock", "สต๊อก"):
            return formatters.stock_text()
        if cmd in ("ถาม", "ask", "ai"):
            if not arg.strip():
                return "พิมพ์คำถามต่อท้าย เช่น /ถาม วันนี้ขายลาเต้ได้กี่แก้ว"
            ai = manager.active_ai()
            if ai is None:
                return "ยังไม่ได้เปิดปลั๊กอิน AI (ตั้งค่าที่โปรแกรม → ปลั๊กอิน)"
            return ai.ask(arg.strip(), purpose="chat")  # type: ignore[attr-defined]
        if cmd in ("help", "start", "ช่วย", "เมนู"):
            return HELP
        return "ไม่รู้จักคำสั่งนี้\n\n" + HELP
    except PluginError as exc:
        return f"⚠️ {exc.message}"
    except Exception:
        log.exception("chat command failed: %s", text)
        return "⚠️ เกิดข้อผิดพลาด ลองใหม่อีกครั้ง (รายละเอียดอยู่ใน log ของโปรแกรม)"
