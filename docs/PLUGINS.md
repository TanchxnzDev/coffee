# คู่มือนักพัฒนา: ระบบปลั๊กอิน

> สำหรับเราเอง (ทีมพัฒนา) — ลูกค้าไม่ต้องอ่าน ลูกค้าใช้แท็บ "คู่มือ" ในหน้าปลั๊กอิน

## ภาพรวม

```
ตัวหลัก (models/, utils/backup, main) ──hub.emit(event)──▶ PluginManager.on_event
                                                            │ plugin.wants(event)?
                                                            │ plugin.build_jobs(event, payload)
                                                            ▼
                                                  plugin_outbox (DB)  ◀── DB หลุด → เก็บในหน่วยความจำก่อน
                                                            │ worker thread (ลองใหม่ 1/5/15/60 นาที, สูงสุด 10 ครั้ง)
                                                            ▼
                                                  plugin.handle(event, job)  → ส่งออกนอกเครื่อง
```

- `app/services/events.py` — `hub.emit("order.completed", ...)` ตัวหลักไม่รู้จักปลั๊กอิน
- `app/plugins/manager.py` — โหลด/ตั้งค่า/คีย์ (keyring)/เปิด-ปิด/แปลง event เป็นงาน
- `app/plugins/outbox.py` — คิวรอส่ง
- `app/plugins/base.py` — `Plugin`, `SettingField`, `PluginError` (ลองใหม่), `PermanentPluginError` (เลิกส่ง)
- `app/ui/plugin_screen.py` — สร้างฟอร์มจาก `fields` อัตโนมัติ

## เพิ่มปลั๊กอินใหม่ (ตัวอย่าง: Discord)

1. สร้าง `app/plugins/channels/discord.py`

```python
from app.plugins.base import PermanentPluginError, PluginError, SettingField, event_field
from app.plugins.channels.base import CHANNEL_EVENTS, DEFAULT_EVENTS, ChannelPlugin


class DiscordPlugin(ChannelPlugin):
    id = "discord"                      # ห้ามเปลี่ยนหลังปล่อยใช้ (เป็น key ใน DB/keyring)
    name = "Discord"
    icon = "🎮"
    description = "แจ้งเตือนเข้า Discord ผ่าน Webhook ของคุณเอง"
    fields = [
        SettingField("webhook", "Webhook URL", "secret", required=True, credential=True),
        event_field(CHANNEL_EVENTS, DEFAULT_EVENTS),
    ]
    guide = "1. Discord → Server Settings → Integrations → Webhooks → New Webhook → Copy URL\n2. วางที่นี่ → ทดสอบ"

    def send_text(self, text: str) -> None:
        import httpx
        r = httpx.post(self.require("webhook"), json={"content": text[:1900]}, timeout=15)
        if r.status_code in (401, 404):
            raise PermanentPluginError("Webhook URL ไม่ถูกต้อง")
        if r.status_code >= 300:
            raise PluginError(f"Discord ผิดพลาด (HTTP {r.status_code})")

    def test(self) -> str:
        self.send_text("✅ ทดสอบจาก Coffee POS")
        return "ส่งข้อความทดสอบแล้ว — ดูใน Discord"
```

2. เพิ่มบรรทัดใน `app/plugins/registry.py`: `"app.plugins.channels.discord:DiscordPlugin"`
3. เขียน test โดยจำลองการตอบกลับ (ดู `tests/test_plugins.py`) — **ห้ามใช้คีย์จริงใน test**
4. build exe แล้วรัน `coffee-pos.exe --selfcheck` (เพิ่มชื่อโมดูลใน `selfcheck()` ใน `main.py`)

## กติกา

| ข้อ | เหตุผล |
|---|---|
| ข้อความ error เป็นภาษาไทยที่เจ้าของร้านเข้าใจ | ปุ่ม "ทดสอบ" และประวัติการส่งแสดงตรง ๆ |
| คีย์ใช้ `kind="secret"` เสมอ | เก็บใน Windows Credential Manager ไม่ลง DB/backup |
| ข้อมูลเชื่อมต่อใส่ `credential=True` | เปลี่ยนแล้วระบบบังคับทดสอบใหม่ก่อนเปิดใช้ |
| ทุกการต่อเน็ตมี timeout | worker ห้ามค้าง |
| ลองใหม่ก็ไม่หาย → `PermanentPluginError` | งานเป็น dead ไม่ลองซ้ำ 10 รอบ |
| import SDK หนัก ๆ ในฟังก์ชัน | โปรแกรมเปิดเร็ว (และเพิ่มชื่อใน hiddenimports ของ spec) |
| ปลั๊กอินห้าม import tkinter | UI อยู่ที่ plugin_screen เท่านั้น |
| AI เรียกได้เฉพาะ `ai_tools.py` (อ่านอย่างเดียว) | กันข้อมูลถูกแก้/รั่ว |

## Event ที่มี

ดู `app/services/events.py` — `order.completed`, `order.voided`, `stock.changed` → `stock.low` (manager สร้าง, วันละครั้งต่อสินค้า),
`stock.count_completed`, `day.closed` (manager เติม `summary`), `backup.completed`, `backup.failed`, `system.db_down`

## AI provider ใหม่

สืบทอด `AIPlugin` (`app/plugins/ai/base.py`) แล้วเขียน `list_models()` + `_chat(system, question, tools)`
(`tools` เป็นรูปแบบกลาง: name / description / JSON schema → แปลงเป็นรูปแบบของเจ้านั้น แล้วเรียก `self.run_tool()`)
ถ้าเจ้าใหม่รองรับรูปแบบ OpenAI Chat Completions ให้สืบทอด `_OpenAICompatPlugin` แล้วตั้ง `base_url` พอ

## หมายเหตุการแพ็ค exe

- Google auth ใช้ `cryptography` ซึ่งลิงก์กับ `python3t.dll` — PyInstaller ไม่หยิบให้ spec คัดลอกเองหลัง build
  (ถ้า `--selfcheck` ขึ้น `DLL load failed while importing _rust` = ไฟล์นี้หาย)
- ไฟล์ discovery ของ Google API แพ็คมาแค่ `drive.v3.json` และ `sheets.v4.json`
