"""แป้นตัวเลขบนจอ (สำหรับจอสัมผัส / ใช้เมาส์) ผูกกับ StringVar"""
from __future__ import annotations

import tkinter as tk
from collections.abc import Callable

import ttkbootstrap as tb

from app.ui.theme import big


class Keypad(tb.Frame):
    KEYS = [["7", "8", "9"], ["4", "5", "6"], ["1", "2", "3"], ["00", "0", "."]]

    def __init__(self, master: tk.Misc, var: tk.StringVar, on_change: Callable[[], None] | None = None) -> None:
        super().__init__(master)
        self.var = var
        self.on_change = on_change
        for r, row in enumerate(self.KEYS):
            for c, key in enumerate(row):
                tb.Button(self, text=key, style=big("light"), takefocus=False, width=4,
                          command=lambda k=key: self.press(k)).grid(row=r, column=c, sticky="nsew", padx=2, pady=2)
        tb.Button(self, text="⌫", style=big("dark"), takefocus=False, width=4,
                  command=self.backspace).grid(row=0, column=3, rowspan=2, sticky="nsew", padx=2, pady=2)
        tb.Button(self, text="C", style=big("danger"), takefocus=False, width=4,
                  command=self.clear).grid(row=2, column=3, rowspan=2, sticky="nsew", padx=2, pady=2)
        for i in range(4):
            self.columnconfigure(i, weight=1)
            self.rowconfigure(i, weight=1)

    def _changed(self) -> None:
        if self.on_change:
            self.on_change()

    def press(self, key: str) -> None:
        cur = self.var.get()
        if key == "." and "." in cur:
            return
        self.var.set(cur + key)
        self._changed()

    def backspace(self) -> None:
        self.var.set(self.var.get()[:-1])
        self._changed()

    def clear(self) -> None:
        self.var.set("")
        self._changed()
