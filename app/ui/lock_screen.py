"""ล็อกหน้าจอ: อัตโนมัติเมื่อไม่ได้ใช้งานครบ N นาที หรือกดเอง (Ctrl+L)

- ล็อกแล้วตะกร้า/บิลที่ค้างอยู่ไม่หาย จอลูกค้ายังแสดงตามเดิม
- ปลดล็อกด้วยรหัสผ่านของผู้ใช้ที่ล็อกไว้ หรือกด "เปลี่ยนผู้ใช้" (ออกจากระบบ)
- ระหว่างล็อก คีย์ลัดทั้งหมดถูกปิด (MainWindow.locked)
"""
from __future__ import annotations

import time
import tkinter as tk
from typing import TYPE_CHECKING

import ttkbootstrap as tb

from app import constants as C
from app.models import setting
from app.models import user as user_model
from app.ui.theme import FONTS, big

if TYPE_CHECKING:
    from app.ui.main_window import MainWindow

CHECK_EVERY_MS = 15_000


class IdleWatcher:
    """จับเวลาไม่ได้ใช้งาน (เมาส์/คีย์บอร์ด) ของหน้าต่างหลัก"""

    def __init__(self, win: "MainWindow") -> None:
        self.win = win
        self.last = time.monotonic()
        top = win.winfo_toplevel()
        self._ids = [(seq, top.bind_all(seq, self.touch, add="+")) for seq in ("<KeyPress>", "<ButtonPress>", "<Motion>")]
        win.after(CHECK_EVERY_MS, self._check)

    def touch(self, _event: object = None) -> None:
        self.last = time.monotonic()

    def _check(self) -> None:
        if not self.win.winfo_exists():
            return
        minutes = int(self.win.cfg.app.auto_lock_minutes or 0)
        top = self.win.winfo_toplevel()
        busy = top.grab_current() is not None   # มี dialog เปิดอยู่ (เช่น กำลังชำระเงิน) → ไม่ล็อกทับ
        if minutes > 0 and not self.win.locked and not busy and time.monotonic() - self.last >= minutes * 60:
            self.win.lock(auto=True)
        self.win.after(CHECK_EVERY_MS, self._check)

    def stop(self) -> None:
        top = self.win.winfo_toplevel()
        for seq, _fid in self._ids:
            try:
                top.unbind_all(seq)
            except tk.TclError:
                pass


class LockOverlay(tb.Frame):
    def __init__(self, win: "MainWindow", auto: bool) -> None:
        super().__init__(win, padding=C.PAD_L, bootstyle="dark")
        self.win = win
        self.place(relx=0, rely=0, relwidth=1, relheight=1)
        box = tb.Frame(self, padding=C.PAD_L)
        box.place(relx=0.5, rely=0.45, anchor="center")
        tb.Label(box, text="🔒", font=(FONTS.family, 56)).pack()
        tb.Label(box, text="ล็อกหน้าจอ", font=FONTS.title).pack()
        reason = "ไม่ได้ใช้งานนานเกินกำหนด" if auto else "ล็อกโดยผู้ใช้"
        tb.Label(box, text=f"{win.user.display_name} • {reason}", font=FONTS.body,
                 foreground=C.COLOR_MUTED).pack(pady=(0, C.PAD_M))
        tb.Label(box, text="รหัสผ่าน").pack(anchor="w")
        self.pw = tk.StringVar()
        self.entry = tb.Entry(box, textvariable=self.pw, show="•", font=FONTS.large, width=22)
        self.entry.pack(fill="x")
        self.err = tb.Label(box, text="", bootstyle="danger")
        self.err.pack(anchor="w")
        tb.Button(box, text="ปลดล็อก (Enter)", style=big("success"), command=self.unlock).pack(fill="x",
                                                                                              pady=(C.PAD_S, 0))
        tb.Button(box, text="เปลี่ยนผู้ใช้ (ออกจากระบบ)", bootstyle="dark-link",
                  command=self.switch_user).pack(pady=(C.PAD_S, 0))
        self.entry.bind("<Return>", lambda e: self.unlock())
        self.entry.bind("<KP_Enter>", lambda e: self.unlock())
        self.lift()
        self.after(50, self.entry.focus_set)

    def unlock(self) -> None:
        """ตรวจรหัสใน thread เบื้องหลัง (~0.5 วินาที) — ใช้ check_unlock() ตรง ๆ ได้ใน test"""
        from app.ui.common import run_async

        u = self.win.user
        pw = self.pw.get()
        self.err.configure(text="⏳ กำลังตรวจสอบ...")
        run_async(lambda: user_model.authenticate(u.username, pw) is not None, self._result,
                  lambda e: self.err.configure(text="ตรวจรหัสผ่านไม่ได้ (ฐานข้อมูลขาดการเชื่อมต่อ?)"))

    def check_unlock(self) -> None:
        self._result(user_model.authenticate(self.win.user.username, self.pw.get()) is not None)

    def _result(self, ok: bool) -> None:
        if not self.winfo_exists():
            return
        u = self.win.user
        if not ok:
            self.pw.set("")
            self.err.configure(text="รหัสผ่านไม่ถูกต้อง")
            setting.audit(u.id, "unlock_failed")
            return
        setting.audit(u.id, "unlock")
        self.win.unlock()

    def switch_user(self) -> None:
        self.win.unlock()
        self.win.logout()
