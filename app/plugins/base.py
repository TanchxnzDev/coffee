"""คลาสแม่ของปลั๊กอิน + นิยามช่องตั้งค่า

ปลั๊กอินแต่ละตัว:
  - ประกาศช่องตั้งค่า (fields) → หน้าจัดการปลั๊กอินสร้างฟอร์มให้เอง
  - test()        ตรวจคีย์/การเชื่อมต่อ คืนข้อความสำเร็จ หรือ raise PluginError (ข้อความไทย)
  - build_jobs()  แปลง event เป็นงานที่จะเข้าคิวรอส่ง
  - handle()      ทำงานจากคิว (ส่งข้อความ/อัปโหลด) — raise เพื่อให้คิวลองใหม่
  - start()/stop() งานเบื้องหลังต่อเนื่อง เช่น รอรับคำสั่ง Telegram

ปลั๊กอินห้าม import tkinter — UI อยู่ที่ ui/plugin_screen.py
"""
from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from app.services.events import EVENT_LABELS

if TYPE_CHECKING:
    from app.plugins.manager import PluginManager

log = logging.getLogger(__name__)


class PluginError(Exception):
    """error ที่มีข้อความภาษาไทยพร้อมแสดงผู้ใช้ — คิวจะลองส่งใหม่"""

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


class PermanentPluginError(PluginError):
    """ลองใหม่ก็ไม่หาย (เช่น คีย์ผิด, ข้อมูลผิดรูปแบบ) → งานในคิวเป็น dead ทันที"""


@dataclass
class SettingField:
    key: str
    label: str
    kind: str = "text"            # text | secret | bool | int | choice | events | textarea
    default: Any = ""
    help: str = ""
    choices: list[tuple[str, str]] = field(default_factory=list)  # [(value, label)]
    required: bool = False
    credential: bool = False      # เปลี่ยนค่าแล้วต้องกดทดสอบใหม่ก่อนเปิดใช้


@dataclass
class ActionResult:
    message: str
    values: dict[str, Any] = field(default_factory=dict)          # ค่าที่จะเติมในฟอร์ม
    choices: dict[str, list[tuple[str, str]]] = field(default_factory=dict)  # ตัวเลือกใหม่ของ choice field


def event_field(supported: list[str], default: list[str]) -> SettingField:
    return SettingField("events", "แจ้งเตือนเรื่อง", "events", default=default,
                        choices=[(e, EVENT_LABELS[e]) for e in supported])


class Plugin:
    id: str = ""
    name: str = ""
    category: str = ""            # channel | ai | storage
    icon: str = "🔌"
    description: str = ""
    guide: str = ""               # คู่มือขอคีย์ทีละขั้น (ภาษาไทย)
    fields: list[SettingField] = []
    actions: list[tuple[str, str]] = []   # ปุ่มเพิ่มเติม [(key, label)] เช่น ("find_chat", "หา Chat ID ให้")

    def __init__(self, manager: "PluginManager") -> None:
        self.manager = manager

    # ------------------------------------------------------------ settings
    def setting(self, key: str) -> Any:
        f = next((x for x in self.fields if x.key == key), None)
        if f and f.kind == "secret":
            return self.manager.get_secret(self.id, key)
        value = self.manager.settings(self.id).get(key)
        if value is None and f is not None:
            return f.default
        return value

    def require(self, key: str) -> Any:
        value = self.setting(key)
        if value in (None, "", []):
            label = next((f.label for f in self.fields if f.key == key), key)
            raise PermanentPluginError(f"ยังไม่ได้กรอก \"{label}\"")
        return value

    @property
    def enabled_events(self) -> list[str]:
        value = self.setting("events")
        return list(value) if isinstance(value, list) else []

    # ------------------------------------------------------------ lifecycle
    def test(self) -> str:
        raise NotImplementedError

    def run_action(self, key: str) -> ActionResult:
        raise PluginError("ปลั๊กอินนี้ไม่มีคำสั่งนี้")

    def wants(self, event: str) -> bool:
        return event in self.enabled_events

    def build_jobs(self, event: str, payload: dict[str, Any]) -> list[dict[str, Any]]:
        return [payload]

    def handle(self, event: str, job: dict[str, Any]) -> None:
        raise NotImplementedError

    def start(self) -> None:
        """เรียกเมื่อเปิดใช้ / เปิดโปรแกรม"""

    def stop(self) -> None:
        """เรียกเมื่อปิดใช้ / ปิดโปรแกรม"""


def to_json(data: Any) -> str:
    return json.dumps(data, ensure_ascii=False, default=str)


def mask(secret: str) -> str:
    if not secret:
        return ""
    return "••••" + secret[-4:] if len(secret) > 8 else "••••"
