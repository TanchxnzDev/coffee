"""เสียง feedback (winsound — มีใน Windows ไม่ต้องติดตั้งเพิ่ม)

- scan_ok    : beep สูงสั้น (สแกน/เพิ่มสำเร็จ)
- scan_error : beep ต่ำยาว (ไม่พบสินค้า / ผิดพลาด)
- scan_dup   : beep 2 ครั้ง (สินค้าซ้ำในบิล → เพิ่มจำนวน)
- payment_ok : เสียงชำระเงินสำเร็จ

winsound ปรับ volume ไม่ได้ จึงสร้างไฟล์ wav ที่ลดความดังตามที่ตั้งไว้ เก็บใน cache แล้วเล่นแบบ async
ถ้าไม่มีไฟล์ใน assets/sounds จะสร้างเสียงให้อัตโนมัติ
"""
from __future__ import annotations

import array
import logging
import math
import sys
import wave
from pathlib import Path

from app import constants as C

log = logging.getLogger(__name__)

RATE = 22050

# (ความถี่ Hz, ระยะเวลา ms) — ความถี่ 0 = เงียบ
PATTERNS: dict[str, list[tuple[int, int]]] = {
    "scan_ok": [(1800, 90)],
    "scan_error": [(320, 600)],
    "scan_dup": [(1500, 80), (0, 70), (1500, 80)],
    "payment_ok": [(1046, 110), (1318, 110), (1568, 220)],
}


def synth(pattern: list[tuple[int, int]], volume: float = 1.0) -> array.array:
    samples = array.array("h")
    amp = int(12000 * max(0.0, min(volume, 1.0)))
    for freq, ms in pattern:
        n = int(RATE * ms / 1000)
        fade = min(200, n // 4)
        for i in range(n):
            if freq == 0:
                samples.append(0)
                continue
            env = min(1.0, i / fade if fade else 1.0, (n - i) / fade if fade else 1.0)
            samples.append(int(amp * env * math.sin(2 * math.pi * freq * i / RATE)))
    return samples


def write_wav(path: Path, samples: array.array) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes(samples.tobytes())


def generate_assets(target: Path = C.SOUNDS_DIR) -> None:
    for name, pattern in PATTERNS.items():
        write_wav(target / f"{name}.wav", synth(pattern))


def _read_wav(path: Path) -> array.array:
    with wave.open(str(path), "rb") as w:
        if w.getsampwidth() != 2:
            raise ValueError("รองรับเฉพาะ wav 16-bit")
        data = array.array("h", w.readframes(w.getnframes()))
    return data


class SoundPlayer:
    def __init__(self, enabled: bool = True, volume: int = 80) -> None:
        self.enabled = enabled
        self.volume = volume
        self._cache: dict[str, Path] = {}

    def configure(self, enabled: bool, volume: int) -> None:
        if volume != self.volume:
            self._cache.clear()
        self.enabled, self.volume = enabled, volume

    def _file_for(self, name: str) -> Path:
        key = f"{name}_{self.volume}"
        if key in self._cache:
            return self._cache[key]
        out = C.CACHE_DIR / "sounds" / f"{key}.wav"
        if not out.exists():
            src = C.SOUNDS_DIR / f"{name}.wav"
            factor = self.volume / 100
            if src.exists():
                base = _read_wav(src)
                samples = array.array("h", (int(s * factor) for s in base))
            else:
                samples = synth(PATTERNS[name], factor)
            write_wav(out, samples)
        self._cache[key] = out
        return out

    def play(self, name: str) -> None:
        if not self.enabled or self.volume <= 0 or sys.platform != "win32":
            return
        try:
            import winsound

            winsound.PlaySound(str(self._file_for(name)), winsound.SND_FILENAME | winsound.SND_ASYNC)
        except Exception:  # เสียงไม่ออก ไม่ควรทำให้ขายของไม่ได้
            log.warning("play sound %s failed", name, exc_info=True)

    def ok(self) -> None:
        self.play("scan_ok")

    def error(self) -> None:
        self.play("scan_error")

    def duplicate(self) -> None:
        self.play("scan_dup")

    def paid(self) -> None:
        self.play("payment_ok")


player = SoundPlayer()
