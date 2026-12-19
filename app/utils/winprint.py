"""พิมพ์ใบเสร็จผ่านไดรเวอร์เครื่องพิมพ์ Windows (GDI) โดยตรง — ไม่ต้องลงโปรแกรมเพิ่ม

ใช้ได้กับเครื่องพิมพ์ใบเสร็จ thermal ทุกยี่ห้อที่มีไดรเวอร์ Windows (58/80mm)
ตัวอักษรวาดด้วย GDI ของ Windows → สระ/วรรณยุกต์ไทยวางถูก (เหมือนในโปรแกรม)
"""
from __future__ import annotations

import ctypes
import logging
from ctypes import wintypes
from typing import Any

from app.errors import AppError
from app.utils.receipt_layout import FONT_FAMILY, Font, Op

log = logging.getLogger(__name__)

HORZRES, VERTRES, LOGPIXELSX, LOGPIXELSY = 8, 10, 88, 90
PHYSICALWIDTH, PHYSICALOFFSETX = 110, 112
TRANSPARENT, FW_NORMAL, FW_BOLD, DEFAULT_CHARSET = 1, 400, 700, 1
PS_SOLID, NULL_BRUSH, SRCCOPY, DIB_RGB_COLORS = 0, 5, 0x00CC0020, 0


class DOCINFOW(ctypes.Structure):
    _fields_ = [("cbSize", ctypes.c_int), ("lpszDocName", wintypes.LPCWSTR), ("lpszOutput", wintypes.LPCWSTR),
                ("lpszDatatype", wintypes.LPCWSTR), ("fwType", wintypes.DWORD)]


class BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [("biSize", wintypes.DWORD), ("biWidth", wintypes.LONG), ("biHeight", wintypes.LONG),
                ("biPlanes", wintypes.WORD), ("biBitCount", wintypes.WORD), ("biCompression", wintypes.DWORD),
                ("biSizeImage", wintypes.DWORD), ("biXPelsPerMeter", wintypes.LONG),
                ("biYPelsPerMeter", wintypes.LONG), ("biClrUsed", wintypes.DWORD), ("biClrImportant", wintypes.DWORD)]


def _api() -> tuple[Any, Any]:
    gdi = ctypes.WinDLL("gdi32", use_last_error=True)
    gdi.CreateDCW.restype = wintypes.HDC
    gdi.CreateDCW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.LPCWSTR, ctypes.c_void_p]
    gdi.CreateFontW.restype = wintypes.HFONT
    gdi.CreateFontW.argtypes = [ctypes.c_int] * 5 + [wintypes.DWORD] * 8 + [wintypes.LPCWSTR]
    gdi.SelectObject.restype = wintypes.HGDIOBJ
    gdi.SelectObject.argtypes = [wintypes.HDC, wintypes.HGDIOBJ]
    gdi.DeleteObject.argtypes = [wintypes.HGDIOBJ]
    gdi.DeleteDC.argtypes = [wintypes.HDC]
    gdi.GetDeviceCaps.argtypes = [wintypes.HDC, ctypes.c_int]
    gdi.GetTextExtentPoint32W.argtypes = [wintypes.HDC, wintypes.LPCWSTR, ctypes.c_int, ctypes.POINTER(wintypes.SIZE)]
    gdi.TextOutW.argtypes = [wintypes.HDC, ctypes.c_int, ctypes.c_int, wintypes.LPCWSTR, ctypes.c_int]
    gdi.SetBkMode.argtypes = [wintypes.HDC, ctypes.c_int]
    gdi.StartDocW.argtypes = [wintypes.HDC, ctypes.POINTER(DOCINFOW)]
    gdi.StartPage.argtypes = gdi.EndPage.argtypes = gdi.EndDoc.argtypes = gdi.AbortDoc.argtypes = [wintypes.HDC]
    gdi.CreatePen.restype = wintypes.HPEN
    gdi.CreatePen.argtypes = [ctypes.c_int, ctypes.c_int, wintypes.COLORREF]
    gdi.GetStockObject.restype = wintypes.HGDIOBJ
    gdi.MoveToEx.argtypes = [wintypes.HDC, ctypes.c_int, ctypes.c_int, ctypes.c_void_p]
    gdi.LineTo.argtypes = [wintypes.HDC, ctypes.c_int, ctypes.c_int]
    gdi.Rectangle.argtypes = [wintypes.HDC] + [ctypes.c_int] * 4
    gdi.StretchDIBits.argtypes = [wintypes.HDC] + [ctypes.c_int] * 8 + [ctypes.c_void_p, ctypes.c_void_p,
                                                                       wintypes.UINT, wintypes.DWORD]
    spool = ctypes.WinDLL("winspool.drv", use_last_error=True)
    spool.GetDefaultPrinterW.argtypes = [wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD)]
    return gdi, spool


def default_printer() -> str:
    _, spool = _api()
    size = wintypes.DWORD(0)
    spool.GetDefaultPrinterW(None, ctypes.byref(size))
    if not size.value:
        return ""
    buf = ctypes.create_unicode_buffer(size.value)
    return buf.value if spool.GetDefaultPrinterW(buf, ctypes.byref(size)) else ""


class _Dc:
    """DC ของเครื่องพิมพ์ + ฟอนต์ (เป็น Measurer ให้ layout ใช้วัดขนาดจริงของเครื่องนั้น)"""

    def __init__(self, printer: str) -> None:
        self.gdi, _ = _api()
        self.hdc = self.gdi.CreateDCW(None, printer, None, None)
        if not self.hdc:
            raise AppError(f"เปิดเครื่องพิมพ์ \"{printer}\" ไม่ได้ — ตรวจว่าเครื่องเปิดอยู่และติดตั้งไดรเวอร์แล้ว")
        self.dpi = self.gdi.GetDeviceCaps(self.hdc, LOGPIXELSY) or 203
        self.page_w = self.gdi.GetDeviceCaps(self.hdc, HORZRES)
        self.page_h = self.gdi.GetDeviceCaps(self.hdc, VERTRES)
        self._fonts: dict[Font, int] = {}

    def font(self, f: Font) -> int:
        h = self._fonts.get(f)
        if not h:
            px = -int(round(f.pt * self.dpi / 72))
            h = self.gdi.CreateFontW(px, 0, 0, 0, FW_BOLD if f.bold else FW_NORMAL, 0, 0, 0, DEFAULT_CHARSET,
                                     0, 0, 0, 0, FONT_FAMILY)
            self._fonts[f] = h
        self.gdi.SelectObject(self.hdc, h)
        return h

    def width(self, text: str, f: Font) -> int:
        if not text:
            return 0
        self.font(f)
        sz = wintypes.SIZE()
        self.gdi.GetTextExtentPoint32W(self.hdc, text, len(text), ctypes.byref(sz))
        return sz.cx

    def height(self, f: Font) -> int:
        self.font(f)
        sz = wintypes.SIZE()
        self.gdi.GetTextExtentPoint32W(self.hdc, "ก่ป้ญ", 5, ctypes.byref(sz))
        return int(sz.cy * 1.15)

    def close(self) -> None:
        for h in self._fonts.values():
            self.gdi.DeleteObject(h)
        self.gdi.DeleteDC(self.hdc)


def _draw_image(gdi: Any, hdc: int, op: Op) -> None:
    img = op.image.convert("RGB").resize((op.x2, op.y2))
    w, h = img.size
    stride = (w * 3 + 3) & ~3
    raw = img.tobytes("raw", "BGR", stride, -1)       # DIB = แถวล่างขึ้นก่อน
    bih = BITMAPINFOHEADER(ctypes.sizeof(BITMAPINFOHEADER), w, h, 1, 24, 0, 0, 0, 0, 0, 0)
    gdi.StretchDIBits(hdc, op.x, op.y, w, h, 0, 0, w, h, raw, ctypes.byref(bih), DIB_RGB_COLORS, SRCCOPY)


def _draw(dc: _Dc, ops: list[Op], dy: int, x0: int) -> None:
    gdi, hdc = dc.gdi, dc.hdc
    gdi.SetBkMode(hdc, TRANSPARENT)
    thin = gdi.CreatePen(PS_SOLID, max(1, dc.dpi // 150), 0)
    thick = gdi.CreatePen(PS_SOLID, max(2, dc.dpi // 50), 0)
    old = gdi.SelectObject(hdc, thin)
    gdi.SelectObject(hdc, gdi.GetStockObject(NULL_BRUSH))
    dash = max(4, dc.dpi // 25)
    try:
        for op in ops:
            y = op.y - dy
            if op.kind == "text":
                dc.font(op.font)
                gdi.TextOutW(hdc, x0 + op.x, y, op.text, len(op.text))
            elif op.kind == "dash":
                gdi.SelectObject(hdc, thin)
                for x in range(op.x, op.x2, dash * 2):
                    gdi.MoveToEx(hdc, x0 + x, y, None)
                    gdi.LineTo(hdc, x0 + min(x + dash, op.x2), y)
            elif op.kind == "line":
                gdi.SelectObject(hdc, thick)
                gdi.MoveToEx(hdc, x0 + op.x, y, None)
                gdi.LineTo(hdc, x0 + op.x2, y)
            elif op.kind == "rect":
                gdi.SelectObject(hdc, thin)
                gdi.Rectangle(hdc, x0 + op.x, y, x0 + op.x2, op.y2 - dy)
            elif op.kind == "image":
                _draw_image(gdi, hdc, Op(op.kind, x0 + op.x, y, op.x2, op.y2, image=op.image))
    finally:
        gdi.SelectObject(hdc, old)
        gdi.DeleteObject(thin)
        gdi.DeleteObject(thick)


def print_receipt(blocks: list[Any], doc_name: str, printer: str = "", paper_mm: int = 80,
                  output_file: str | None = None) -> None:
    """วางใบเสร็จตามขนาดเครื่องพิมพ์จริงแล้วสั่งพิมพ์ — output_file ใช้กับ 'Microsoft Print to PDF' (ทดสอบ)"""
    from app.utils.receipt_layout import layout

    printer = printer or default_printer()
    if not printer:
        raise AppError("ยังไม่มีเครื่องพิมพ์หลัก (Default printer) — ตั้งใน Windows Settings → Printers")
    dc = _Dc(printer)
    try:
        printable = int((72 if paper_mm >= 80 else 48) / 25.4 * dc.dpi)   # 80mm พิมพ์ได้ ~72mm, 58mm ~48mm
        full = min(dc.page_w, printable) if dc.page_w > 0 else printable
        margin = int(1.5 / 25.4 * dc.dpi)            # กันขอบซ้าย/ขวาโดนตัด (หัวพิมพ์บางรุ่นเริ่มไม่ตรงขอบ)
        width = full - margin * 2
        ops, total_h = layout(blocks, width, dc.dpi, dc)
        doc = DOCINFOW(ctypes.sizeof(DOCINFOW), doc_name, output_file, None, 0)
        if dc.gdi.StartDocW(dc.hdc, ctypes.byref(doc)) <= 0:
            raise AppError(f"สั่งพิมพ์ไม่สำเร็จ (เครื่องพิมพ์ \"{printer}\") — ตรวจว่าเครื่องเปิดอยู่ มีกระดาษ")
        try:
            page_h = dc.page_h if dc.page_h > 0 else total_h
            top = 0
            while True:
                dc.gdi.StartPage(dc.hdc)
                page_ops = [o for o in ops if top <= o.y < top + page_h]
                _draw(dc, page_ops, top, margin)
                dc.gdi.EndPage(dc.hdc)
                top += page_h
                if top >= total_h:
                    break
                # บรรทัดที่คร่อมหน้า: ย้ายจุดเริ่มหน้าถัดไปมาที่บรรทัดนั้น
                nxt = [o.y for o in ops if o.y >= top]
                top = min(nxt) if nxt else top
            dc.gdi.EndDoc(dc.hdc)
        except Exception:
            dc.gdi.AbortDoc(dc.hdc)
            raise
    finally:
        dc.close()
