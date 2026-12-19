"""ช่องทางส่งข้อมูลจากหน้าขาย → จอลูกค้า (observer แบบง่าย ไม่ผูก UI)

events:
  "idle"    : ไม่มีลูกค้า/บิลว่าง
  "cart"    : items=[{name, qty, price, subtotal}], total, count
  "payment" : method, total, discount, grand, received, change, qr_payload, account, promptpay
  "paid"    : method, grand, change, order_no

อนาคต: เพิ่ม subscriber ที่ส่ง event ผ่าน Wi-Fi (WebSocket) ไปแท็บเล็ตได้ โดยไม่แก้หน้าขาย
"""
from __future__ import annotations

import logging
from collections.abc import Callable
from typing import Any

log = logging.getLogger(__name__)

Listener = Callable[[str, dict[str, Any]], None]


class DisplayBus:
    def __init__(self) -> None:
        self._listeners: list[Listener] = []
        self.last: tuple[str, dict[str, Any]] = ("idle", {})

    def subscribe(self, fn: Listener) -> Callable[[], None]:
        self._listeners.append(fn)

        def unsubscribe() -> None:
            if fn in self._listeners:
                self._listeners.remove(fn)

        return unsubscribe

    def publish(self, event: str, **data: Any) -> None:
        self.last = (event, data)
        for fn in list(self._listeners):
            try:
                fn(event, data)
            except Exception:  # จอลูกค้าพัง ห้ามทำให้หน้าขายพัง
                log.warning("display listener failed on %s", event, exc_info=True)


bus = DisplayBus()
