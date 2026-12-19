"""หน้าต่างตั้งค่าการเชื่อมต่อฐานข้อมูล (เปิดเองอัตโนมัติถ้าต่อ DB ไม่ได้ตอนเปิดแอป)"""
from __future__ import annotations

import tkinter as tk
from typing import Any

import mysql.connector
import ttkbootstrap as tb

from app import constants as C
from app.config import AppConfig
from app.ui.common import ModalDialog, show_error, show_success
from app.ui.theme import FONTS


class DbSettingsDialog(ModalDialog):
    def __init__(self, parent: tk.Misc, cfg: AppConfig, message: str = "") -> None:
        super().__init__(parent, "ตั้งค่าฐานข้อมูล", padding=C.PAD_L)
        self.cfg = cfg
        d = cfg.database
        if message:
            tb.Label(self.body, text=message, bootstyle="danger", font=FONTS.body, wraplength=420,
                     justify="left").grid(row=0, column=0, columnspan=2, sticky="w", pady=(0, C.PAD_M))
        self.vars: dict[str, tk.StringVar] = {
            "host": tk.StringVar(value=d.host), "port": tk.StringVar(value=str(d.port)),
            "name": tk.StringVar(value=d.name), "user": tk.StringVar(value=d.user),
            "password": tk.StringVar(value=cfg.get_db_password()),
        }
        labels = [("host", "เครื่อง (Host)"), ("port", "พอร์ต"), ("name", "ชื่อฐานข้อมูล"),
                  ("user", "ผู้ใช้"), ("password", "รหัสผ่าน")]
        first: tb.Entry | None = None
        for i, (key, label) in enumerate(labels, start=1):
            tb.Label(self.body, text=label).grid(row=i, column=0, sticky="w", pady=4, padx=(0, C.PAD_M))
            e = tb.Entry(self.body, textvariable=self.vars[key], width=30, show="•" if key == "password" else "")
            e.grid(row=i, column=1, sticky="ew", pady=4)
            first = first or e
        tb.Label(self.body, text="XAMPP ค่าเริ่มต้น: 127.0.0.1 / 3306 / root / (ไม่มีรหัสผ่าน)\n"
                                 "รหัสผ่านเก็บใน Windows Credential Manager",
                 font=FONTS.small, foreground=C.COLOR_MUTED).grid(row=7, column=0, columnspan=2, sticky="w",
                                                                  pady=(C.PAD_S, 0))
        bar = tb.Frame(self.body)
        bar.grid(row=8, column=0, columnspan=2, sticky="ew", pady=(C.PAD_M, 0))
        tb.Button(bar, text="ยกเลิก", bootstyle="light", command=self.cancel).pack(side="right")
        tb.Button(bar, text="บันทึกและเชื่อมต่อ", bootstyle="success", command=self.save).pack(side="right",
                                                                                               padx=C.PAD_S)
        tb.Button(bar, text="ทดสอบการเชื่อมต่อ", bootstyle="info-outline", command=self.test).pack(side="left")
        self.bind("<Return>", lambda e: self.save())
        if first:
            self.after(50, first.focus_set)

    def _values(self) -> dict[str, Any]:
        v = {k: var.get().strip() for k, var in self.vars.items()}
        v["password"] = self.vars["password"].get()
        try:
            v["port"] = int(v["port"])
        except ValueError:
            raise ValueError("พอร์ตต้องเป็นตัวเลข") from None
        return v

    def _try_connect(self, v: dict[str, Any]) -> None:
        conn = mysql.connector.connect(host=v["host"], port=v["port"], user=v["user"], password=v["password"],
                                       connection_timeout=5)
        conn.close()

    def test(self) -> None:
        try:
            self._try_connect(self._values())
            show_success(self, "เชื่อมต่อฐานข้อมูลได้")
        except Exception as exc:
            show_error(self, f"เชื่อมต่อไม่ได้\n{exc}")

    def save(self) -> None:
        try:
            v = self._values()
            self._try_connect(v)
        except Exception as exc:
            show_error(self, f"เชื่อมต่อไม่ได้\n{exc}")
            return
        d = self.cfg.database
        d.host, d.port, d.name, d.user = v["host"], v["port"], v["name"], v["user"]
        self.cfg.save()
        self.cfg.set_db_password(v["password"])
        self.ok(True)
