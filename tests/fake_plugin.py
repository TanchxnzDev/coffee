"""ปลั๊กอินปลอมสำหรับ test: เก็บข้อความที่ "ส่ง" ไว้ในหน่วยความจำ สั่งให้ล้มเหลวได้"""
from __future__ import annotations

from typing import Any

from app.plugins.base import PermanentPluginError, PluginError, SettingField, event_field
from app.plugins.channels.base import CHANNEL_EVENTS, DEFAULT_EVENTS, ChannelPlugin


class FakeChannel(ChannelPlugin):
    id = "fake"
    name = "Fake"
    fields = [SettingField("token", "Token", "secret", required=True, credential=True),
              event_field(CHANNEL_EVENTS, DEFAULT_EVENTS)]
    sent: list[str] = []
    fail_mode: str = ""   # "" | "temp" | "perm"

    def send_text(self, text: str) -> None:
        if self.fail_mode == "temp":
            raise PluginError("เน็ตหลุด")
        if self.fail_mode == "perm":
            raise PermanentPluginError("คีย์ผิด")
        FakeChannel.sent.append(text)

    def test(self) -> str:
        self.require("token")
        return "ok"

    def handle(self, event: str, job: dict[str, Any]) -> None:
        super().handle(event, job)
