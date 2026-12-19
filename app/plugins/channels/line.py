"""ปลั๊กอิน LINE: แจ้งเตือนผ่าน LINE Messaging API (LINE Official Account ของลูกค้าเอง)

รอบนี้ส่งอย่างเดียว — การรับข้อความต้องมี webhook (URL สาธารณะ HTTPS) ซึ่งเครื่องหน้าร้านไม่มี
Channel Secret เก็บไว้ใช้ตอนทำ webhook ในอนาคต
"""
from __future__ import annotations

import logging
from typing import Any

import httpx

from app.plugins.base import PermanentPluginError, PluginError, SettingField, event_field
from app.plugins.channels.base import CHANNEL_EVENTS, DEFAULT_EVENTS, ChannelPlugin

log = logging.getLogger(__name__)
API = "https://api.line.me/v2/bot"


class LinePlugin(ChannelPlugin):
    id = "line"
    name = "LINE"
    icon = "💬"
    max_len = 4900
    description = "แจ้งเตือนเข้า LINE ผ่าน LINE Official Account ของคุณเอง (ส่งอย่างเดียว)"
    fields = [
        SettingField("token", "Channel Access Token", "secret", required=True, credential=True,
                     help="LINE Developers → Messaging API → Channel access token (long-lived)"),
        SettingField("secret", "Channel Secret", "secret",
                     help="ยังไม่ใช้ในรอบนี้ (สำหรับรับข้อความในอนาคต) — เว้นว่างได้"),
        SettingField("target_type", "ส่งถึง", "choice", default="push", credential=True,
                     choices=[("push", "ระบุผู้รับ (User ID / Group ID)"),
                              ("broadcast", "ทุกคนที่แอดเพื่อน LINE OA")]),
        SettingField("target_ids", "User ID / Group ID", "text", credential=True,
                     help="ขึ้นต้นด้วย U… (คน) หรือ C… (กลุ่ม) คั่นด้วย , ได้หลายคน"),
        event_field(CHANNEL_EVENTS, DEFAULT_EVENTS),
    ]
    guide = """วิธีตั้งค่า LINE
1. สร้าง LINE Official Account (ฟรี) ที่ https://manager.line.biz
2. ในหน้า LINE OA Manager → ตั้งค่า → Messaging API → เปิดใช้ (ระบบจะสร้าง channel ใน LINE Developers)
3. เข้า https://developers.line.biz → เลือก Provider → channel ของร้าน
   • แท็บ Basic settings: ดู "Your user ID" (ขึ้นต้นด้วย U…) = User ID ของคุณเอง
   • แท็บ Messaging API: กด Issue ที่ Channel access token (long-lived) → คัดลอก
4. สแกน QR ของ LINE OA ด้วยมือถือเพื่อแอดเพื่อน (ไม่แอด = ส่งไม่ได้)
5. วาง Token + User ID ที่นี่ → กด "ทดสอบ" → ต้องมีข้อความเข้า LINE → ติ๊ก "เปิดใช้"

ข้อควรรู้
• จำนวนข้อความที่ส่งได้ต่อเดือนขึ้นกับแพ็กเกจ LINE OA ของคุณ (แพ็กเกจฟรีมีโควต้าจำกัด)
• ถ้าต้องการพิมพ์ถามยอดจากมือถือ แนะนำใช้ปลั๊กอิน Telegram (LINE ต้องมีเซิร์ฟเวอร์รับข้อความ)"""

    def _headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.require('token')}", "Content-Type": "application/json"}

    def _request(self, method: str, path: str, body: dict[str, Any] | None = None) -> Any:
        try:
            r = httpx.request(method, f"{API}{path}", headers=self._headers(), json=body, timeout=15.0)
        except httpx.TimeoutException as exc:
            raise PluginError("LINE ตอบช้าเกินไป ลองใหม่อีกครั้ง") from exc
        except httpx.HTTPError as exc:
            raise PluginError("เชื่อมต่อ LINE ไม่ได้ — ตรวจสอบอินเทอร์เน็ต") from exc
        if r.status_code < 300:
            try:
                return r.json()
            except ValueError:
                return {}
        try:
            msg = str(r.json().get("message", ""))
        except ValueError:
            msg = r.text[:200]
        low = msg.lower()
        if r.status_code == 401:
            raise PermanentPluginError("Channel Access Token ไม่ถูกต้อง หรือหมดอายุ")
        if r.status_code == 429:
            if "monthly limit" in low:
                raise PluginError("โควต้าข้อความ LINE OA ของเดือนนี้หมดแล้ว (ขึ้นกับแพ็กเกจ LINE OA)")
            raise PluginError("ส่งถี่เกินไป LINE ให้รอสักครู่")
        if r.status_code == 400 and ("to" in low or "invalid" in low):
            raise PermanentPluginError(f"ผู้รับไม่ถูกต้อง — ตรวจ User/Group ID และต้องแอดเพื่อน LINE OA ก่อน ({msg[:120]})")
        if r.status_code == 403:
            raise PermanentPluginError("Token นี้ไม่มีสิทธิ์ส่งข้อความแบบนี้")
        if r.status_code >= 500:
            raise PluginError("ระบบของ LINE ขัดข้องชั่วคราว ลองใหม่อีกสักครู่")
        raise PluginError(f"LINE ผิดพลาด (HTTP {r.status_code}): {msg[:200]}")

    def _targets(self) -> list[str]:
        return [t.strip() for t in str(self.setting("target_ids") or "").replace(";", ",").split(",") if t.strip()]

    def send_text(self, text: str) -> None:
        message = [{"type": "text", "text": text}]
        if self.setting("target_type") == "broadcast":
            self._request("POST", "/message/broadcast", {"messages": message})
            return
        targets = self._targets()
        if not targets:
            raise PermanentPluginError("ยังไม่ได้ใส่ User ID / Group ID")
        for t in targets:
            self._request("POST", "/message/push", {"to": t, "messages": message})

    def test(self) -> str:
        info = self._request("GET", "/info")
        if self.setting("target_type") != "broadcast" and not self._targets():
            raise PermanentPluginError(f"Token ใช้ได้ (บัญชี {info.get('displayName', '')}) แต่ยังไม่ได้ใส่ User ID")
        from app.plugins.formatters import format_event

        self.send_text(format_event("test", {}, self.manager.cfg.shop.name))
        return f"ส่งข้อความทดสอบจาก LINE OA \"{info.get('displayName', '')}\" แล้ว — ดูใน LINE ได้เลย"
