"""ปลั๊กอิน Telegram: แจ้งเตือน + รับคำสั่ง (/ยอด /สต็อก /ถาม) ผ่าน Bot API

รับคำสั่งด้วย long polling (getUpdates) → ไม่ต้องมี URL สาธารณะ ทำงานหลังเราเตอร์บ้านได้
ตอบเฉพาะ Chat ID ที่อยู่ในรายชื่ออนุญาต
"""
from __future__ import annotations

import logging
import threading
import time
from typing import Any

import httpx

from app.plugins import commands
from app.plugins.base import ActionResult, PermanentPluginError, PluginError, SettingField, event_field
from app.plugins.channels.base import CHANNEL_EVENTS, DEFAULT_EVENTS, ChannelPlugin, split_text

log = logging.getLogger(__name__)
API = "https://api.telegram.org"


def parse_chat_ids(text: Any) -> list[int]:
    out = []
    for part in str(text or "").replace(";", ",").replace("\n", ",").split(","):
        part = part.strip()
        if part.lstrip("-").isdigit():
            out.append(int(part))
    return out


class TelegramPlugin(ChannelPlugin):
    id = "telegram"
    name = "Telegram"
    icon = "✈️"
    description = "แจ้งเตือนเข้า Telegram และพิมพ์ถามยอดขาย/สต็อกจากมือถือได้ (ใช้บอทของคุณเอง)"
    fields = [
        SettingField("token", "Bot Token", "secret", required=True, credential=True,
                     help="ได้จาก @BotFather หลังสร้างบอท"),
        SettingField("chat_ids", "Chat ID ที่อนุญาต", "text", credential=True,
                     help="คั่นด้วย , ได้หลายคน/กลุ่ม — กด \"หา Chat ID ให้\" หลังทักบอทแล้ว"),
        event_field(CHANNEL_EVENTS, DEFAULT_EVENTS),
        SettingField("commands", "เปิดรับคำสั่งจากแชต", "bool", default=True,
                     help="/ยอด /สต็อก /ถาม (อ่านอย่างเดียว ตอบเฉพาะ Chat ID ที่อนุญาต)"),
    ]
    actions = [("find_chat", "หา Chat ID ให้")]
    guide = """วิธีตั้งค่า Telegram
1. ในแอป Telegram ค้นหา @BotFather → พิมพ์ /newbot → ตั้งชื่อบอท → ได้ Bot Token (เช่น 123456:ABC-xyz…)
2. คัดลอก Token มาวางในช่อง Bot Token → กด "บันทึก"
3. ในแอป Telegram เปิดแชตกับบอทที่สร้าง แล้วกด Start (หรือพิมพ์อะไรก็ได้)
   • ถ้าจะใช้ในกลุ่ม: เพิ่มบอทเข้ากลุ่ม แล้วพิมพ์ข้อความในกลุ่ม 1 ครั้ง
4. กลับมาที่นี่ กด "หา Chat ID ให้" → ระบบเติม Chat ID ให้
5. กด "ทดสอบ" → ต้องมีข้อความ "ทดสอบ…สำเร็จ" เด้งเข้า Telegram → ติ๊ก "เปิดใช้"

คำสั่งที่พิมพ์ในแชตได้: /ยอด, /ยอด 7, /ยอด เดือน, /สต็อก, /ถาม <คำถาม>, /help
Token เก็บใน Windows Credential Manager ของเครื่องนี้เท่านั้น"""

    def __init__(self, manager: Any) -> None:
        super().__init__(manager)
        self._poll_thread: threading.Thread | None = None
        self._stop = threading.Event()
        self._offset = 0

    # ------------------------------------------------------------ HTTP
    def _call(self, method: str, payload: dict[str, Any] | None = None, timeout: float = 15.0,
              token: str | None = None) -> Any:
        token = token or self.require("token")
        try:
            r = httpx.post(f"{API}/bot{token}/{method}", json=payload or {}, timeout=timeout)
        except httpx.TimeoutException as exc:
            raise PluginError("Telegram ตอบช้าเกินไป ลองใหม่อีกครั้ง") from exc
        except httpx.HTTPError as exc:
            raise PluginError("เชื่อมต่อ Telegram ไม่ได้ — ตรวจสอบอินเทอร์เน็ต") from exc
        try:
            data = r.json()
        except ValueError:
            raise PluginError(f"Telegram ตอบกลับผิดรูปแบบ (HTTP {r.status_code})") from None
        if data.get("ok"):
            return data.get("result")
        desc = str(data.get("description", ""))
        code = data.get("error_code", r.status_code)
        if code == 401 or code == 404:
            raise PermanentPluginError("Bot Token ไม่ถูกต้อง")
        if code == 403:
            raise PermanentPluginError("บอทส่งข้อความไม่ได้ — ผู้รับยังไม่ได้กด Start กับบอท หรือบล็อกบอทอยู่")
        if code == 400 and "chat not found" in desc.lower():
            raise PermanentPluginError("ไม่พบ Chat ID นี้ — ทักบอทก่อน แล้วกด \"หา Chat ID ให้\"")
        if code == 409:
            raise PluginError("มีโปรแกรมอื่นใช้บอทนี้รับข้อความอยู่ (เปิด Coffee POS ซ้อน 2 เครื่อง?)")
        if code == 429:
            raise PluginError("ส่งถี่เกินไป Telegram ให้รอสักครู่")
        raise PluginError(f"Telegram ผิดพลาด: {desc[:200]}")

    def send_text(self, text: str, chat_ids: list[int] | None = None) -> None:
        ids = chat_ids if chat_ids is not None else parse_chat_ids(self.setting("chat_ids"))
        if not ids:
            raise PermanentPluginError("ยังไม่ได้ใส่ Chat ID — กด \"หา Chat ID ให้\"")
        for cid in ids:
            self._call("sendMessage", {"chat_id": cid, "text": text, "disable_web_page_preview": True})

    # ------------------------------------------------------------ test / actions
    def test(self) -> str:
        me = self._call("getMe")
        ids = parse_chat_ids(self.setting("chat_ids"))
        if not ids:
            raise PermanentPluginError(f"Token ใช้ได้ (บอท @{me.get('username')}) แต่ยังไม่มี Chat ID — "
                                       "ทักบอทในแอป Telegram แล้วกด \"หา Chat ID ให้\"")
        from app.plugins.formatters import format_event

        self.send_text(format_event("test", {}, self.manager.cfg.shop.name), ids)
        return f"ส่งข้อความทดสอบจากบอท @{me.get('username')} ไปยัง {len(ids)} แชตแล้ว — ดูใน Telegram ได้เลย"

    def run_action(self, key: str) -> ActionResult:
        if key != "find_chat":
            return super().run_action(key)
        if self._poll_thread and self._poll_thread.is_alive():
            raise PluginError("ปิดใช้ปลั๊กอินก่อน แล้วค่อยกด \"หา Chat ID ให้\" (ตอนเปิดใช้ ระบบรับข้อความอยู่)")
        updates = self._call("getUpdates", {"timeout": 0, "allowed_updates": ["message", "my_chat_member"]})
        found: dict[int, str] = {}
        for u in updates or []:
            msg = u.get("message") or u.get("my_chat_member") or {}
            chat = msg.get("chat") or {}
            if "id" in chat:
                found[int(chat["id"])] = chat.get("title") or " ".join(
                    x for x in (chat.get("first_name"), chat.get("last_name")) if x) or chat.get("username") or ""
        if not found:
            raise PluginError("ยังไม่พบแชต — เปิดแอป Telegram ทักบอท (กด Start หรือพิมพ์อะไรก็ได้) แล้วกดใหม่")
        existing = parse_chat_ids(self.setting("chat_ids"))
        merged = existing + [cid for cid in found if cid not in existing]
        names = "\n".join(f"• {cid} {name}" for cid, name in found.items())
        return ActionResult(f"พบแชต:\n{names}\n\nกด \"บันทึก\" แล้ว \"ทดสอบ\"",
                            values={"chat_ids": ", ".join(str(c) for c in merged)})

    # ------------------------------------------------------------ รับคำสั่ง (long polling)
    def start(self) -> None:
        if not self.setting("commands"):
            return
        self._stop.clear()
        self._poll_thread = threading.Thread(target=self._poll_loop, name="telegram-poll", daemon=True)
        self._poll_thread.start()
        try:
            self._call("setMyCommands", {"commands": [{"command": c, "description": d}
                                                      for c, d in commands.BOT_COMMANDS]})
        except PluginError:
            pass

    def stop(self) -> None:
        self._stop.set()

    def _poll_loop(self) -> None:
        backoff = 5
        try:  # ข้ามข้อความเก่าที่ค้างตอนโปรแกรมปิดอยู่ (ไม่ตอบคำสั่งย้อนหลัง)
            last = self._call("getUpdates", {"offset": -1, "timeout": 0})
            if last:
                self._offset = int(last[-1]["update_id"]) + 1
        except PluginError:
            pass
        while not self._stop.is_set():
            try:
                updates = self._call("getUpdates", {"offset": self._offset, "timeout": 25,
                                                    "allowed_updates": ["message"]}, timeout=35)
                backoff = 5
                for u in updates or []:
                    self._offset = max(self._offset, int(u["update_id"]) + 1)
                    self._handle_update(u)
            except PermanentPluginError as exc:
                log.warning("telegram polling stopped: %s", exc.message)
                return
            except Exception as exc:
                log.info("telegram polling error: %s", exc)
                self._stop.wait(backoff)
                backoff = min(backoff * 2, 120)

    def _handle_update(self, update: dict[str, Any]) -> None:
        msg = update.get("message") or {}
        text = msg.get("text") or ""
        chat_id = (msg.get("chat") or {}).get("id")
        if not text.startswith("/") or chat_id is None:
            return
        if int(chat_id) not in parse_chat_ids(self.setting("chat_ids")):
            self._safe_send(int(chat_id), f"แชตนี้ยังไม่ได้รับอนุญาต\nChat ID: {chat_id}\n"
                                          "(เจ้าของร้านเพิ่ม ID นี้ได้ที่โปรแกรม → ปลั๊กอิน → Telegram)")
            return
        if text.split()[0].split("@")[0].lower() in ("/ถาม", "/ask", "/ai"):
            self._safe_send(int(chat_id), "🤖 กำลังถาม AI…")
        reply = commands.handle(text, self.manager)
        if reply:
            for chunk in split_text(reply, self.max_len):
                self._safe_send(int(chat_id), chunk)

    def _safe_send(self, chat_id: int, text: str) -> None:
        try:
            self.send_text(text, [chat_id])
        except PluginError as exc:
            log.info("telegram reply failed: %s", exc.message)
            time.sleep(1)
