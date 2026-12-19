"""ศูนย์กลาง event ของทั้งแอป — ตัวหลักแค่ "ประกาศ" ว่าเกิดอะไรขึ้น ไม่ต้องรู้จักปลั๊กอิน

events ที่ประกาศ (payload เป็น dict ที่แปลงเป็น JSON ได้):
  order.completed        order_id, order_no, grand_total, method, user_id
  order.voided           order_id, order_no, grand_total, reason, user_id
  stock.changed          product_ids                          (รับเข้า/เบิก/ปรับ/ขาย — ใช้ตรวจสินค้าใกล้หมด)
  stock.count_completed  count_no, adjusted, unchanged, skipped, value
  day.closed             (ระบบเติมสรุปยอดให้ใน PluginManager)
  backup.completed       path, reason
  backup.failed          error, reason
  system.db_down         minutes

ผู้ฟังพัง ห้ามทำให้ผู้ประกาศพัง (เช่น บันทึกบิลแล้ว ปลั๊กอินพัง → บิลยังบันทึกปกติ)
"""
from __future__ import annotations

import logging
from collections.abc import Callable
from typing import Any

log = logging.getLogger(__name__)

Listener = Callable[[str, dict[str, Any]], None]

EVENT_LABELS: dict[str, str] = {
    "order.completed": "ทุกบิลที่ชำระเงิน",
    "order.voided": "ยกเลิกบิล (void)",
    "stock.low": "สินค้าใกล้หมด",
    "stock.count_completed": "ยืนยันใบตรวจนับ",
    "day.closed": "สรุปยอดตอนปิดร้าน",
    "backup.completed": "สำรองข้อมูลสำเร็จ",
    "backup.failed": "สำรองข้อมูลไม่สำเร็จ",
    "system.db_down": "ฐานข้อมูลหลุดนาน",
}


class EventHub:
    def __init__(self) -> None:
        self._listeners: list[Listener] = []

    def subscribe(self, fn: Listener) -> Callable[[], None]:
        self._listeners.append(fn)
        return lambda: self._listeners.remove(fn) if fn in self._listeners else None

    def emit(self, event: str, **payload: Any) -> None:
        for fn in list(self._listeners):
            try:
                fn(event, payload)
            except Exception:
                log.warning("event listener failed on %s", event, exc_info=True)


hub = EventHub()
