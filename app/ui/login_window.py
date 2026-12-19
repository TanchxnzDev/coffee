"""หน้าเข้าสู่ระบบ"""
from __future__ import annotations

import tkinter as tk
from collections.abc import Callable

import ttkbootstrap as tb

from app import constants as C
from app.config import AppConfig
from app.models import user as user_model
from app.models.user import User
from app.ui.common import guard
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
                               f"{user_model.DEFAULT_ADMIN_PASSWORD} (เปลี่ยนรหัสได้ที่หน้าตั้งค่า)",
                     font=FONTS.small, bootstyle="info").pack(pady=(C.PAD_M, 0))

        self.e_user.bind("<Return>", lambda e: self.e_pass.focus_set())
        self.e_pass.bind("<Return>", lambda e: self.submit())
        self.after(100, self.e_user.focus_set)

    def submit(self) -> None:
        name, pw = self.username.get().strip(), self.password.get()
        if not name or not pw:
            self.err.configure(text="กรอกชื่อผู้ใช้และรหัสผ่าน")
            return
        u = guard(self, user_model.authenticate, name, pw)
        if u is None:
            self.err.configure(text="ชื่อผู้ใช้หรือรหัสผ่านไม่ถูกต้อง")
            self.password.set("")
            self.e_pass.focus_set()
            return
        is_default_pw = name == user_model.DEFAULT_ADMIN_USER and pw == user_model.DEFAULT_ADMIN_PASSWORD
        self.on_login(u, is_default_pw)
