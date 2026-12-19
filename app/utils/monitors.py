"""หาจอภาพที่ต่ออยู่ (Windows API ผ่าน ctypes) — ใช้วางจอลูกค้าบนจอที่ 2"""
from __future__ import annotations

import logging
import sys
from dataclasses import dataclass

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class Monitor:
    index: int
    x: int
    y: int
    width: int
    height: int
    primary: bool

    @property
    def label(self) -> str:
        return f"จอ {self.index + 1}{' (จอหลัก)' if self.primary else ''} {self.width}×{self.height}"


def list_monitors() -> list[Monitor]:
    if sys.platform != "win32":
        return []
    try:
        import ctypes
        from ctypes import wintypes

        user32 = ctypes.windll.user32  # DPI awareness ตั้งโดย ttkbootstrap (high_dpi=True) แล้ว

        class MONITORINFO(ctypes.Structure):
            _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", wintypes.RECT),
                        ("rcWork", wintypes.RECT), ("dwFlags", wintypes.DWORD)]

        found: list[tuple[int, int, int, int, bool]] = []
        proc_type = ctypes.WINFUNCTYPE(ctypes.c_int, wintypes.HMONITOR, wintypes.HDC,
                                       ctypes.POINTER(wintypes.RECT), wintypes.LPARAM)

        def callback(hmon, _hdc, _rect, _lparam):  # type: ignore[no-untyped-def]
            info = MONITORINFO()
            info.cbSize = ctypes.sizeof(MONITORINFO)
            if user32.GetMonitorInfoW(hmon, ctypes.byref(info)):
                r = info.rcMonitor
                found.append((r.left, r.top, r.right - r.left, r.bottom - r.top, bool(info.dwFlags & 1)))
            return 1

        user32.EnumDisplayMonitors(None, None, proc_type(callback), 0)
        found.sort(key=lambda m: (not m[4], m[0], m[1]))  # จอหลักก่อน แล้วเรียงซ้าย→ขวา
        return [Monitor(i, *m) for i, m in enumerate(found)]
    except Exception:
        log.warning("cannot enumerate monitors", exc_info=True)
        return []


def pick_customer_monitor(preferred: int = -1) -> Monitor | None:
    """เลือกจอสำหรับลูกค้า: ตามที่ตั้งไว้ หรือจอแรกที่ไม่ใช่จอหลัก ไม่มีจอที่ 2 = None"""
    mons = list_monitors()
    if 0 <= preferred < len(mons):
        return mons[preferred]
    return next((m for m in mons if not m.primary), None)
