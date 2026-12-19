"""จอลูกค้า (Customer-facing display)

- มีจอที่ 2 → เปิดเต็มจอ ไม่มีขอบ บนจอนั้นอัตโนมัติ
- จอเดียว → เปิดเป็นหน้าต่างธรรมดา (ไว้ทดสอบ / ลากไปวางเองได้)
- รับ event จาก services.display_bus (หน้าขายเป็นคนส่ง) แล้วสลับหน้าจอ:
  รอลูกค้า → รายการที่สั่ง → ชำระเงิน (QR/เงินสด) → ขอบคุณ → กลับหน้ารอลูกค้า
"""
from __future__ import annotations

import logging
import tkinter as tk
from collections.abc import Callable
from datetime import datetime
from typing import Any

import ttkbootstrap as tb
from PIL import ImageTk

from app import constants as C
from app.config import AppConfig
from app.services import promptpay
from app.services.display_bus import bus
from app.ui.theme import FONTS
from app.utils.formatting import money
from app.utils.monitors import pick_customer_monitor

log = logging.getLogger(__name__)


class CustomerDisplay(tb.Toplevel):
    def __init__(self, master: tk.Misc, cfg: AppConfig, on_closed: Callable[[], None] | None = None) -> None:
        super().__init__(master=master)
        self.cfg = cfg
        self.on_closed = on_closed
        self._thanks_job: str | None = None
        self._pending: tuple[str, dict[str, Any]] | None = None
        self._qr_cache: tuple[str, ImageTk.PhotoImage] | None = None
        self.title(f"จอลูกค้า — {cfg.shop.name}")
        try:
            self.iconbitmap(str(C.ICON_PATH))
        except tk.TclError:
            pass

        mon = pick_customer_monitor(cfg.display.monitor)
        if mon is not None:
            self.where = mon.label
            self.overrideredirect(True)
            self.geometry(f"{mon.width}x{mon.height}+{mon.x}+{mon.y}")
            height = mon.height
        else:
            self.where = "หน้าต่าง (มีจอเดียว)"
            self.geometry("1100x720+120+60")
            self.minsize(800, 500)
            height = 720
        self.scale = max(0.6, height / 1080)
        self.qr_size = int(min(520, 560 * self.scale))
        self.protocol("WM_DELETE_WINDOW", self.close)

        self._build()
        self._unsubscribe = bus.subscribe(self._on_event)
        event, data = bus.last
        self._handle(event, data)
        self._tick()
        log.info("Customer display opened on %s", self.where)

    # ------------------------------------------------------------ fonts
    def f(self, size: int, bold: bool = True) -> tuple[str, int] | tuple[str, int, str]:
        s = max(10, int(size * self.scale))
        return (FONTS.family, s, "bold") if bold else (FONTS.family, s)

    # ------------------------------------------------------------ layout
    def _build(self) -> None:
        style = tb.Style()
        style.configure("Customer.Treeview", font=self.f(28, False), rowheight=int(68 * self.scale))
        style.configure("Customer.Treeview.Heading", font=self.f(20))

        header = tb.Frame(self, bootstyle="primary", padding=(int(24 * self.scale), int(12 * self.scale)))
        header.pack(fill="x")
        tb.Label(header, text=f"☕ {self.cfg.shop.name}", font=self.f(30), bootstyle="inverse-primary").pack(
            side="left")
        self.clock = tb.Label(header, text="", font=self.f(20, False), bootstyle="inverse-primary")
        self.clock.pack(side="right")

        self.stack = tb.Frame(self, padding=int(24 * self.scale))
        self.stack.pack(fill="both", expand=True)
        self.stack.rowconfigure(0, weight=1)
        self.stack.columnconfigure(0, weight=1)
        self.pages: dict[str, tb.Frame] = {}
        for name in ("idle", "cart", "payment", "thanks"):
            page = tb.Frame(self.stack)
            page.grid(row=0, column=0, sticky="nsew")
            self.pages[name] = page
        self._build_idle()
        self._build_cart()
        self._build_payment()
        self._build_thanks()

    def _build_idle(self) -> None:
        p = self.pages["idle"]
        box = tb.Frame(p)
        box.place(relx=0.5, rely=0.45, anchor="center")
        tb.Label(box, text="☕", font=(FONTS.family, int(120 * self.scale))).pack()
        tb.Label(box, text=self.cfg.display.welcome_text, font=self.f(56), bootstyle="primary").pack()
        tb.Label(box, text=self.cfg.shop.name, font=self.f(30, False)).pack(pady=(int(8 * self.scale), 0))

    def _items_tree(self, parent: tk.Misc) -> tb.Treeview:
        frame = tb.Frame(parent)
        frame.pack(fill="both", expand=True)
        tree = tb.Treeview(frame, columns=("name", "qty", "subtotal"), show="headings", style="Customer.Treeview",
                           selectmode="none")
        tree.heading("name", text="รายการ", anchor="w")
        tree.heading("qty", text="จำนวน", anchor="center")
        tree.heading("subtotal", text="ราคา", anchor="e")
        tree.column("name", anchor="w", stretch=True, width=int(520 * self.scale))
        tree.column("qty", anchor="center", stretch=False, width=int(130 * self.scale))
        tree.column("subtotal", anchor="e", stretch=False, width=int(200 * self.scale))
        tree.pack(fill="both", expand=True)
        return tree

    def _build_cart(self) -> None:
        p = self.pages["cart"]
        p.columnconfigure(0, weight=3)
        p.columnconfigure(1, weight=2)
        p.rowconfigure(0, weight=1)
        left = tb.Frame(p)
        left.grid(row=0, column=0, sticky="nsew", padx=(0, int(24 * self.scale)))
        tb.Label(left, text="รายการที่สั่ง", font=self.f(26)).pack(anchor="w", pady=(0, int(8 * self.scale)))
        self.cart_tree = self._items_tree(left)
        right = tb.Frame(p, bootstyle="light", padding=int(24 * self.scale))
        right.grid(row=0, column=1, sticky="nsew")
        tb.Label(right, text="ยอดรวม", font=self.f(30), bootstyle="inverse-light").pack(anchor="w")
        self.cart_total = tb.Label(right, text="", font=self.f(72), bootstyle="inverse-light", foreground="#2e9e5b")
        self.cart_total.pack(anchor="w")
        self.cart_count = tb.Label(right, text="", font=self.f(24, False), bootstyle="inverse-light")
        self.cart_count.pack(anchor="w", pady=(int(8 * self.scale), 0))

    def _build_payment(self) -> None:
        p = self.pages["payment"]
        p.columnconfigure(0, weight=1)
        p.columnconfigure(1, weight=1)
        p.rowconfigure(0, weight=1)
        left = tb.Frame(p, padding=int(16 * self.scale))
        left.grid(row=0, column=0, sticky="nsew")
        tb.Label(left, text="ยอดที่ต้องชำระ", font=self.f(32)).pack(anchor="w")
        self.pay_grand = tb.Label(left, text="", font=self.f(84), foreground="#2e9e5b")
        self.pay_grand.pack(anchor="w")
        self.pay_discount = tb.Label(left, text="", font=self.f(22, False), foreground=C.COLOR_MUTED)
        self.pay_discount.pack(anchor="w")
        self.pay_method = tb.Label(left, text="", font=self.f(30))
        self.pay_method.pack(anchor="w", pady=(int(24 * self.scale), 0))
        self.pay_cash = tb.Frame(left)
        self.pay_cash.pack(anchor="w", fill="x", pady=(int(16 * self.scale), 0))
        self.pay_received = tb.Label(self.pay_cash, text="", font=self.f(32, False))
        self.pay_received.pack(anchor="w")
        self.pay_change = tb.Label(self.pay_cash, text="", font=self.f(48), foreground="#e08e0b")
        self.pay_change.pack(anchor="w")

        self.pay_right = tb.Frame(p, bootstyle="light", padding=int(24 * self.scale))
        self.pay_right.grid(row=0, column=1, sticky="nsew")
        self.qr_title = tb.Label(self.pay_right, text="สแกนเพื่อชำระด้วยพร้อมเพย์", font=self.f(28),
                                 bootstyle="inverse-light")
        self.qr_title.pack(pady=(0, int(12 * self.scale)))
        self.qr_label = tb.Label(self.pay_right, bootstyle="inverse-light")
        self.qr_label.pack()
        self.qr_account = tb.Label(self.pay_right, text="", font=self.f(24, False), bootstyle="inverse-light",
                                   justify="center")
        self.qr_account.pack(pady=(int(12 * self.scale), 0))

    def _build_thanks(self) -> None:
        p = self.pages["thanks"]
        box = tb.Frame(p)
        box.place(relx=0.5, rely=0.45, anchor="center")
        tb.Label(box, text="🙏", font=(FONTS.family, int(110 * self.scale))).pack()
        tb.Label(box, text="ขอบคุณที่ใช้บริการ", font=self.f(60), bootstyle="success").pack()
        self.thanks_change = tb.Label(box, text="", font=self.f(44), foreground="#e08e0b")
        self.thanks_change.pack(pady=(int(16 * self.scale), 0))

    # ------------------------------------------------------------ events
    def _on_event(self, event: str, data: dict[str, Any]) -> None:
        if self.winfo_exists():
            self._handle(event, data)

    def _handle(self, event: str, data: dict[str, Any]) -> None:
        if self._thanks_job is not None:
            if event == "idle":           # หน้าขายเคลียร์บิลทันทีหลังจ่าย → รอให้ "ขอบคุณ" แสดงครบก่อน
                self._pending = (event, data)
                return
            self.after_cancel(self._thanks_job)
            self._thanks_job = None
        if event == "cart" and data.get("items"):
            self._show_cart(data)
        elif event == "payment":
            self._show_payment(data)
        elif event == "paid":
            self._show_thanks(data)
        else:
            self.pages["idle"].tkraise()

    def _show_cart(self, data: dict[str, Any]) -> None:
        tree = self.cart_tree
        tree.delete(*tree.get_children())
        for it in data["items"]:
            tree.insert("", "end", values=(it["name"], it["qty"], money(it["subtotal"], symbol=False)))
        kids = tree.get_children()
        if kids:
            tree.see(kids[-1])  # รายการล่าสุดต้องเห็นเสมอ
        self.cart_total.configure(text=money(data["total"]))
        self.cart_count.configure(text=f"{data.get('count', 0)} ชิ้น")
        self.pages["cart"].tkraise()

    def _show_payment(self, data: dict[str, Any]) -> None:
        self.pay_grand.configure(text=money(data["grand"]))
        disc = data.get("discount") or 0
        self.pay_discount.configure(text=f"ส่วนลด {money(disc)}" if disc else "")
        method = data.get("method", "cash")
        self.pay_method.configure(text=f"ชำระด้วย: {C.PAYMENT_METHODS.get(method, method)}")
        if method == "cash":
            rec, change = data.get("received"), data.get("change")
            self.pay_received.configure(text=f"รับเงิน {money(rec)}" if rec is not None else "")
            self.pay_change.configure(text=f"เงินทอน {money(change)}" if change is not None else "")
            self.pay_cash.pack(anchor="w", fill="x", pady=(int(16 * self.scale), 0))
        else:
            self.pay_cash.pack_forget()
        qr = data.get("qr_payload")
        if method == "qr" and qr:
            if self._qr_cache is None or self._qr_cache[0] != qr:
                self._qr_cache = (qr, ImageTk.PhotoImage(promptpay.qr_image(qr, self.qr_size)))
            self.qr_label.configure(image=self._qr_cache[1], text="")
            self.qr_account.configure(text=f"{data.get('account', '')}\nพร้อมเพย์ {data.get('promptpay', '')}")
            self.qr_title.configure(text="สแกนเพื่อชำระด้วยพร้อมเพย์")
            self.pay_right.grid()
        elif method == "qr":
            self.qr_label.configure(image="", text="กรุณารอพนักงานสักครู่", font=self.f(28))
            self.qr_account.configure(text="")
            self.pay_right.grid()
        else:
            self.pay_right.grid_remove()
        self.pages["payment"].tkraise()

    def _show_thanks(self, data: dict[str, Any]) -> None:
        change = data.get("change")
        self.thanks_change.configure(text=f"เงินทอน {money(change)}"
                                     if data.get("method") == "cash" and change else "")
        self.pages["thanks"].tkraise()
        self._pending = None
        self._thanks_job = self.after(max(1, self.cfg.display.thanks_seconds) * 1000, self._end_thanks)

    def _end_thanks(self) -> None:
        self._thanks_job = None
        event, data = self._pending or bus.last
        self._pending = None
        if event == "paid":
            event, data = "idle", {}
        self._handle(event, data)

    def _tick(self) -> None:
        if not self.winfo_exists():
            return
        now = datetime.now()
        self.clock.configure(text=now.strftime("%H:%M"))
        self.after(5000, self._tick)

    # ------------------------------------------------------------ close
    def close(self) -> None:
        try:
            self._unsubscribe()
        except Exception:
            pass
        if self.winfo_exists():
            self.destroy()
        if self.on_closed:
            self.on_closed()
