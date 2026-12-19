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


# ---------------------------------------------------------------- แป้นพิมพ์ภาษาไทย
# ปืนแบบ HID "กดแป้น" ตามตำแหน่ง ถ้า Windows ค้างแป้นไทย (เกษมณี) เลข 8850000000011 จะออกมาเป็น คคถจจจจจจจจๅๅ
# ตารางนี้อ่านจาก Windows จริง (ToUnicodeEx กับผัง 0x041E): ตัวที่ได้บนแป้นไทย → ตัวบนแป้นอังกฤษตำแหน่งเดียวกัน
_US_TO_THAI = {
    "0": "จ", "1": "ๅ", "2": "/", "3": "-", "4": "ภ", "5": "ถ", "6": "ุ", "7": "ึ", "8": "ค", "9": "ต",
    "a": "ฟ", "b": "ิ", "c": "แ", "d": "ก", "e": "ำ", "f": "ด", "g": "เ", "h": "้", "i": "ร", "j": "่",
    "k": "า", "l": "ส", "m": "ท", "n": "ื", "o": "น", "p": "ย", "q": "ๆ", "r": "พ", "s": "ห", "t": "ะ",
    "u": "ี", "v": "อ", "w": "ไ", "x": "ป", "y": "ั", "z": "ผ",
    "A": "ฤ", "B": "ฺ", "C": "ฉ", "D": "ฏ", "E": "ฎ", "F": "โ", "G": "ฌ", "H": "็", "I": "ณ", "J": "๋",
    "K": "ษ", "L": "ศ", "M": "?", "N": "์", "O": "ฯ", "P": "ญ", "Q": "๐", "R": "ฑ", "S": "ฆ", "T": "ธ",
    "U": "๊", "V": "ฮ", "W": '"', "X": ")", "Y": "ํ", "Z": "(",
    "-": "ข", ".": "ใ", "/": "ฝ",
}
_THAI_TO_US = {th: us for us, th in _US_TO_THAI.items()}


def from_thai_layout(code: str) -> str | None:
    """แปลงบาร์โค้ดที่ปืนยิงมาตอนแป้นเป็นภาษาไทย กลับเป็นตัวจริง — คืน None ถ้าไม่ใช่กรณีนี้

    ใช้เป็นทางสำรองหลังหาด้วยค่าเดิมไม่เจอเท่านั้น (ไม่กระทบการค้นชื่อเมนูภาษาไทย)
    """
    if not code:
        return None
    has_thai = any("\u0e00" <= c <= "\u0e7f" for c in code)
    only_23 = all(c in "/-" for c in code)          # บาร์โค้ดที่มีแต่เลข 2 กับ 3 ไม่มีอักษรไทยเลย
    if not (has_thai or only_23) or any(c not in _THAI_TO_US for c in code):
        return None
    return "".join(_THAI_TO_US[c] for c in code)
