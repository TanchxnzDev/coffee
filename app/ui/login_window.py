"""หน้าเข้าสู่ระบบ + บังคับเปลี่ยนรหัสผ่าน (รหัสเริ่มต้น / รหัสที่ผู้ดูแลตั้งให้ / รหัสเดาง่าย)

ตรวจรหัสผ่านใน thread เบื้องหลัง (PBKDF2 600,000 รอบ ใช้ ~0.5 วินาที) หน้าจอไม่ค้าง
"""
from __future__ import annotations

import tkinter as tk
from collections.abc import Callable

import ttkbootstrap as tb

from app import constants as C
from app.config import AppConfig
from app.models import user as user_model
from app.models.user import User
from app.models import setting
from app.ui.common import ModalDialog, run_async, try_run
from app.ui.theme import FONTS, big


class LoginFrame(tb.Frame):
    def __init__(self, master: tk.Misc, cfg: AppConfig, on_login: Callable[[User, bool], None],
                 first_run: bool = False) -> None:
        super().__init__(master)
        self.on_login = on_login
        box = tb.Frame(self, padding=C.PAD_L)
        box.place(relx=0.5, rely=0.45, anchor="center")

        tb.Label(box, text="☕", font=(FONTS.family, 48)).pack()
        tb.Label(box, text=cfg.shop.name, font=FONTS.title).pack(pady=(0, C.PAD_S))
        tb.Label(box, text="เข้าสู่ระบบ", font=FONTS.body, foreground=C.COLOR_MUTED).pack(pady=(0, C.PAD_M))

        self.username = tk.StringVar()
        self.password = tk.StringVar()
        tb.Label(box, text="ชื่อผู้ใช้").pack(anchor="w")
        self.e_user = tb.Entry(box, textvariable=self.username, font=FONTS.large, width=22)
        self.e_user.pack(fill="x", pady=(0, C.PAD_S))
        tb.Label(box, text="รหัสผ่าน").pack(anchor="w")
        self.e_pass = tb.Entry(box, textvariable=self.password, font=FONTS.large, width=22, show="•")
        self.e_pass.pack(fill="x", pady=(0, C.PAD_S))
        self.err = tb.Label(box, text="", bootstyle="danger", font=FONTS.body)
        self.err.pack(anchor="w")
        tb.Button(box, text="เข้าสู่ระบบ (Enter)", style=big("success"), command=self.submit).pack(
            fill="x", pady=(C.PAD_S, 0))
        tb.Button(box, text="ออกจากโปรแกรม", bootstyle="dark-link",
                  command=self.winfo_toplevel().destroy).pack(pady=(C.PAD_S, 0))
        if first_run:
            tb.Label(box, text=f"ใช้ครั้งแรก: ผู้ใช้ {user_model.DEFAULT_ADMIN_USER} / รหัส "
                               f"{user_model.DEFAULT_ADMIN_PASSWORD} (ระบบจะให้ตั้งรหัสใหม่ทันที)",
                     font=FONTS.small, bootstyle="info").pack(pady=(C.PAD_M, 0))

        self.e_user.bind("<Return>", lambda e: self.e_pass.focus_set())
        self.e_pass.bind("<Return>", lambda e: self.submit())
        self.after(100, self.e_user.focus_set)

    def submit(self) -> None:
        name, pw = self.username.get().strip(), self.password.get()
        if not name or not pw:
            self.err.configure(text="กรอกชื่อผู้ใช้และรหัสผ่าน")
            return
        if getattr(self, "_busy", False):
            return
        self._busy = True
        self.err.configure(text="⏳ กำลังตรวจสอบ...", bootstyle="info")

        def done(u: User | None) -> None:
            self._busy = False
            if not self.winfo_exists():
                return
            if u is None:
                self.err.configure(text="ชื่อผู้ใช้หรือรหัสผ่านไม่ถูกต้อง", bootstyle="danger")
                setting.audit(None, "login_failed", {"username": name})
                self.password.set("")
                self.e_pass.focus_set()
                return
            self.err.configure(text="")
            if u.must_change_password and not ChangePasswordDialog(self, u, forced=True).show():
                self.password.set("")
                self.e_pass.focus_set()
                return
            self.on_login(u, False)

        def fail(exc: BaseException) -> None:
            self._busy = False
            from app.errors import friendly_message
            self.err.configure(text=friendly_message(exc), bootstyle="danger")

        run_async(lambda: user_model.authenticate(name, pw), done, fail)


class ChangePasswordDialog(ModalDialog):
    """ตั้งรหัสผ่านใหม่ของตัวเอง — forced=True: ต้องเปลี่ยนก่อนเข้าใช้งาน (ยกเลิก = กลับหน้า login)"""

    def __init__(self, parent: tk.Misc, user: User, forced: bool = False) -> None:
        super().__init__(parent, "ตั้งรหัสผ่านใหม่", padding=C.PAD_L)
        self.user = user
        tb.Label(self.body, text="🔑 ตั้งรหัสผ่านใหม่", font=FONTS.title).pack(anchor="w")
        if forced:
            tb.Label(self.body, text=f"บัญชี {user.username} ใช้รหัสผ่านเริ่มต้น / รหัสที่ผู้ดูแลตั้งให้ / รหัสที่เดาง่าย\n"
                                     "ซึ่งคนอื่นอาจรู้ — ต้องตั้งรหัสใหม่ก่อนเข้าใช้งาน เพื่อป้องกันคนอื่นเข้าระบบแทนคุณ",
                     font=FONTS.body, foreground=C.COLOR_MUTED, justify="left").pack(anchor="w", pady=(0, C.PAD_M))
        self.v1, self.v2 = tk.StringVar(), tk.StringVar()
        tb.Label(self.body, text=f"รหัสผ่านใหม่ (อย่างน้อย {user_model.MIN_PASSWORD_LENGTH} ตัว)").pack(anchor="w")
        e1 = tb.Entry(self.body, textvariable=self.v1, show="•", font=FONTS.large, width=24)
        e1.pack(fill="x")
        tb.Label(self.body, text="พิมพ์รหัสผ่านใหม่อีกครั้ง").pack(anchor="w", pady=(C.PAD_S, 0))
        e2 = tb.Entry(self.body, textvariable=self.v2, show="•", font=FONTS.large, width=24)
        e2.pack(fill="x")
        self.err = tb.Label(self.body, text="", bootstyle="danger", wraplength=420, justify="left")
        self.err.pack(anchor="w")
        bar = tb.Frame(self.body)
        bar.pack(fill="x", pady=(C.PAD_M, 0))
        tb.Button(bar, text="กลับหน้าเข้าสู่ระบบ" if forced else "ยกเลิก", bootstyle="light",
                  command=self.cancel).pack(side="right")
        tb.Button(bar, text="บันทึกรหัสใหม่ (Enter)", bootstyle="success", command=self.submit).pack(
            side="right", padx=C.PAD_S)
        e1.bind("<Return>", lambda e: e2.focus_set())
        e2.bind("<Return>", lambda e: self.submit())
        self.after(50, e1.focus_set)

    def submit(self) -> None:
        if self.v1.get() != self.v2.get():
            self.err.configure(text="รหัสผ่านทั้งสองช่องไม่ตรงกัน")
            return
        try:
            user_model.validate_new_password(self.v1.get(), self.user.username)
        except Exception as exc:
            from app.errors import friendly_message
            self.err.configure(text=friendly_message(exc))
            return
        if not try_run(self, user_model.change_own_password, self.user, self.v1.get()):
            return
        setting.audit(self.user.id, "password_changed", {"user": self.user.username})
        self.ok(True)
