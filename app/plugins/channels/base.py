"""ส่วนกลางของช่องทางแชต (Telegram, LINE, ...): แปลง event เป็นข้อความ + แนบสรุปจาก AI"""
from __future__ import annotations

import logging
from typing import Any

from app.plugins import formatters
from app.plugins.base import Plugin, PluginError

log = logging.getLogger(__name__)

CHANNEL_EVENTS = ["day.closed", "order.voided", "stock.low", "stock.count_completed", "backup.failed",
                  "backup.completed", "system.db_down", "order.completed"]
DEFAULT_EVENTS = ["day.closed", "order.voided", "stock.low", "stock.count_completed", "backup.failed",
                  "system.db_down"]


class ChannelPlugin(Plugin):
    category = "channel"
    max_len = 4000

    def send_text(self, text: str) -> None:
        raise NotImplementedError

    def build_jobs(self, event: str, payload: dict[str, Any]) -> list[dict[str, Any]]:
        if event == "day.closed":
            ai = self.manager.active_ai()
            use_ai = bool(ai and ai.setting("summarize_day"))
            return [{"summary": payload["summary"], "ai": use_ai}]
        return [{"text": formatters.format_event(event, payload, self.manager.cfg.shop.name)}]

    def compose(self, event: str, job: dict[str, Any]) -> str:
        if job.get("text"):
            return str(job["text"])
        ai_text = ""
        if event == "day.closed" and job.get("ai"):
            ai = self.manager.active_ai()
            if ai is not None:
                try:
                    ai_text = ai.summarize_day(job["summary"])  # type: ignore[attr-defined]
                except PluginError as exc:
                    ai_text = f"(สรุปด้วย AI ไม่สำเร็จ: {exc.message})"
                except Exception:
                    log.exception("AI day summary failed")
                    ai_text = "(สรุปด้วย AI ไม่สำเร็จ)"
        return formatters.format_event(event, {"summary": job["summary"], "ai_text": ai_text},
                                       self.manager.cfg.shop.name)

    def handle(self, event: str, job: dict[str, Any]) -> None:
        text = self.compose(event, job)
        for chunk in split_text(text, self.max_len):
            self.send_text(chunk)


def split_text(text: str, limit: int) -> list[str]:
    if len(text) <= limit:
        return [text]
    parts, cur = [], ""
    for line in text.splitlines(keepends=True):
        if len(cur) + len(line) > limit and cur:
            parts.append(cur)
            cur = ""
        cur += line[:limit]
    if cur:
        parts.append(cur)
    return parts
