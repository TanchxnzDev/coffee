"""ตรวจจับการยิงบาร์โค้ดจากปืนสแกน (HID keyboard mode) แม้ focus ไม่อยู่ที่ช่องสแกน

ปืนสแกนจะ "พิมพ์" ตัวอักษรเร็วมาก (< 60ms/ตัว) แล้วตามด้วย Enter
คนพิมพ์เองช้ากว่านั้นมาก จึงแยกได้จากช่วงเวลาระหว่างตัวอักษร
"""
from __future__ import annotations

import time

from app import constants as C


class BarcodeBuffer:
    def __init__(self, max_interval_ms: int = C.BARCODE_MAX_INTERVAL_MS,
                 min_length: int = C.BARCODE_MIN_LENGTH) -> None:
        self.max_interval = max_interval_ms / 1000
        self.min_length = min_length
        self._chars: list[str] = []
        self._last = 0.0

    def feed(self, char: str, now: float | None = None) -> None:
        now = time.monotonic() if now is None else now
        if now - self._last > self.max_interval:
            self._chars.clear()
        self._chars.append(char)
        self._last = now

    def finish(self, now: float | None = None) -> str | None:
        """เรียกเมื่อกด Enter: คืนบาร์โค้ดถ้าเป็นการสแกน ไม่ใช่คืน None"""
        now = time.monotonic() if now is None else now
        code = "".join(self._chars)
        fast = now - self._last <= self.max_interval
        self._chars.clear()
        return code if fast and len(code) >= self.min_length else None
