"""หน้าต่างชำระเงิน: เลือกวิธีจ่าย, ส่วนลด, รับเงิน, คำนวณเงินทอน, QR พร้อมเพย์

คีย์ลัด: F1 เงินสด, F2 QR พร้อมเพย์, F3 บัตร, พิมพ์ตัวเลขได้เลย, Enter ยืนยัน, Esc ยกเลิก
ทุกครั้งที่ข้อมูลเปลี่ยน จะส่ง event ไปจอลูกค้า (ผ่าน on_update)
"""
from __future__ import annotations

import tkinter as tk
from collections.abc import Callable
from decimal import Decimal
from typing import Any

import ttkbootstrap as tb
from PIL import ImageTk

from app import constants as C
from app.config import ShopConfig
from app.errors import AppError
from app.models.payment import Payment, make_payment, quick_cash_amounts
from app.services import promptpay
from app.ui.common import ModalDialog
from app.ui.theme import FONTS, big
from app.ui.widgets.keypad import Keypad
from app.utils.formatting import D, money, parse_money

QR_SIZE = 300


class PaymentDialog(ModalDialog):
    def __init__(self, parent: tk.Misc, total: Decimal, shop: ShopConfig | None = None,
                 on_update: Callable[[dict[str, Any]], None] | None = None) -> None:
        super().__init__(parent, "ชำระเงิน", padding=C.PAD_L)
        self.total = D(total)
        self.shop = shop or ShopConfig()
        self.on_update = on_update
        self.method = tk.StringVar(value="cash")
        self.discount = tk.StringVar(value="")
        self.received = tk.StringVar(value="")
        self._qr_cache: dict[Decimal, tuple[str, ImageTk.PhotoImage]] = {}
        self.qr_payload: str | None = None

        left = tb.Frame(self.body)
        left.grid(row=0, column=0, sticky="nsew", padx=(0, C.PAD_L))
        right = tb.Frame(self.body)
        right.grid(row=0, column=1, sticky="nsew")

        tb.Label(left, text="ยอดรวม", font=FONTS.body).pack(anchor="w")
        tb.Label(left, text=money(self.total), font=FONTS.large).pack(anchor="w")

        drow = tb.Frame(left)
        drow.pack(fill="x", pady=(C.PAD_S, 0))
        tb.Label(drow, text="ส่วนลด (บาท)", font=FONTS.body).pack(side="left")
        self.e_discount = tb.Entry(drow, textvariable=self.discount, font=FONTS.body, width=10, justify="right")
        self.e_discount.pack(side="right")

        tb.Label(left, text="ยอดที่ต้องชำระ", font=FONTS.body).pack(anchor="w", pady=(C.PAD_M, 0))
        self.grand_label = tb.Label(left, text="", font=FONTS.huge, bootstyle="success")
        self.grand_label.pack(anchor="w")

        mrow = tb.Frame(left)
        mrow.pack(fill="x", pady=C.PAD_M)
        for i, (code, label) in enumerate(C.PAYMENT_METHODS.items(), start=1):
            tb.Radiobutton(mrow, text=f"{label}\nF{i}", value=code, variable=self.method,
                           bootstyle="primary-outline-toolbutton",
                           command=self._method_changed).pack(side="left", fill="x", expand=True, padx=2, ipady=6)

        self.cash_frame = tb.Frame(left)
        self.cash_frame.pack(fill="x")
        tb.Label(self.cash_frame, text="รับเงิน (ว่าง = รับพอดี)", font=FONTS.body).pack(anchor="w")
        self.e_received = tb.Entry(self.cash_frame, textvariable=self.received, font=FONTS.huge, width=10,
                                   justify="right")
        self.e_received.pack(fill="x")
        self.quick = tb.Frame(self.cash_frame)
        self.quick.pack(fill="x", pady=(C.PAD_S, 0))

        tb.Label(left, text="เงินทอน", font=FONTS.body).pack(anchor="w", pady=(C.PAD_M, 0))
        self.change_label = tb.Label(left, text="", font=FONTS.huge, bootstyle="warning")
        self.change_label.pack(anchor="w")
        self.err = tb.Label(left, text="", bootstyle="danger", font=FONTS.body, wraplength=320, justify="left")
        self.err.pack(anchor="w")

        # ฝั่งขวา: แป้นตัวเลข (เงินสด) หรือ QR (พร้อมเพย์)
        self.pad_area = tb.Frame(right)
        self.keypad = Keypad(self.pad_area, self.received, self._recalc)
        self.keypad.pack(fill="both", expand=True)
        self.qr_area = tb.Frame(right)
        self.qr_label = tb.Label(self.qr_area, anchor="center")
        self.qr_label.pack(pady=(0, C.PAD_S))
        self.qr_caption = tb.Label(self.qr_area, text="", font=FONTS.body, justify="center", anchor="center")
        self.qr_caption.pack()
        tb.Label(self.qr_area, text="ให้ลูกค้าสแกน แล้วตรวจสลิป/แจ้งเตือนเงินเข้า\nก่อนกด \"ได้รับเงินแล้ว\"",
                 font=FONTS.small, foreground=C.COLOR_MUTED, justify="center").pack(pady=(C.PAD_S, 0))
        self.pad_area.pack(fill="both", expand=True)

        bar = tb.Frame(right)
        bar.pack(side="bottom", fill="x", pady=(C.PAD_M, 0))
        self.btn_ok = tb.Button(bar, text="✔ ยืนยันชำระเงิน (Enter)", style=big("warning"), command=self.confirm)
        self.btn_ok.pack(fill="x")
        tb.Button(bar, text="ยกเลิก (Esc)", bootstyle="light", command=self.cancel).pack(fill="x", pady=(C.PAD_S, 0))

        self.discount.trace_add("write", lambda *_: self._recalc())
        self.received.trace_add("write", lambda *_: self._recalc())
        for i, code in enumerate(C.PAYMENT_METHODS, start=1):
            self.bind(f"<F{i}>", lambda e, c=code: (self.method.set(c), self._method_changed()))
        self.bind("<Return>", lambda e: self.confirm())
        self.bind("<KP_Enter>", lambda e: self.confirm())
        self._recalc()
        self.after(60, self.e_received.focus_set)

    # ------------------------------------------------------------
    def _grand(self) -> Decimal:
        try:
            disc = parse_money(self.discount.get(), "ส่วนลด")
        except AppError:
            disc = Decimal(0)
        return D(self.total - min(disc, self.total))

    def _build_quick(self) -> None:
        for w in self.quick.winfo_children():
            w.destroy()
        for amt in quick_cash_amounts(self._grand()):
            label = "พอดี" if amt == self._grand() else f"{amt:,.0f}"
            tb.Button(self.quick, text=label, bootstyle="info-outline", takefocus=False,
                      command=lambda a=amt: self.received.set(f"{a:.2f}" if a % 1 else f"{a:.0f}")).pack(
                side="left", fill="x", expand=True, padx=2)

    def _method_changed(self) -> None:
        method = self.method.get()
        if method == "cash":
            self.qr_area.pack_forget()
            self.pad_area.pack(fill="both", expand=True)
            self.e_received.configure(state="normal")
            self.btn_ok.configure(text="✔ ยืนยันชำระเงิน (Enter)")
            self.e_received.focus_set()
        else:
            self.received.set("")
            self.e_received.configure(state="disabled")
            self.pad_area.pack_forget()
            if method == "qr":
                self.qr_area.pack(fill="both", expand=True)
                self.btn_ok.configure(text="✔ ได้รับเงินแล้ว (Enter)")
            else:
                self.pad_area.pack(fill="both", expand=True)
                self.btn_ok.configure(text="✔ รูดบัตรสำเร็จ (Enter)")
            self.btn_ok.focus_set()
        self._recalc()

    def _render_qr(self, grand: Decimal) -> None:
        self.qr_payload = None
        if not self.shop.promptpay_id:
            self.qr_label.configure(image="", text="⚠️ ยังไม่ได้ตั้งเลขพร้อมเพย์\nตั้งค่า → ข้อมูลร้าน",
                                    font=FONTS.large)
            self.qr_caption.configure(text="")
            return
        if grand <= 0:
            self.qr_label.configure(image="", text="ยอดเป็น 0 ไม่ต้องสแกน", font=FONTS.large)
            self.qr_caption.configure(text="")
            return
        try:
            if grand not in self._qr_cache:
                data = promptpay.payload(self.shop.promptpay_id, grand)
                self._qr_cache[grand] = (data, ImageTk.PhotoImage(promptpay.qr_image(data, QR_SIZE)))
            data, photo = self._qr_cache[grand]
        except AppError as exc:
            self.qr_label.configure(image="", text=f"⚠️ {exc.message}", font=FONTS.body)
            return
        self.qr_payload = data
        self.qr_label.configure(image=photo, text="")
        name = self.shop.promptpay_name or self.shop.name
        self.qr_caption.configure(text=f"พร้อมเพย์ {promptpay.mask_id(self.shop.promptpay_id)}\n{name}\n"
                                       f"ยอด {money(grand)}")

    def _recalc(self) -> None:
        grand = self._grand()
        self.grand_label.configure(text=money(grand))
        self._build_quick()
        self.err.configure(text="")
        method = self.method.get()
        rec: Decimal | None = None
        change: Decimal | None = None
        if method == "qr":
            self._render_qr(grand)
        if method != "cash":
            self.change_label.configure(text=money(0))
        else:
            try:
                rec = parse_money(self.received.get(), "รับเงิน") if self.received.get() else None
            except AppError as exc:
                self.err.configure(text=exc.message)
            if rec is None:
                self.change_label.configure(text="—")
            elif rec < grand:
                self.change_label.configure(text=f"ขาด {money(grand - rec)}")
            else:
                change = D(rec - grand)
                self.change_label.configure(text=money(change))
        self._publish(grand, rec, change)

    def _publish(self, grand: Decimal, received: Decimal | None, change: Decimal | None) -> None:
        if not self.on_update:
            return
        try:
            self.on_update({
                "method": self.method.get(), "total": self.total, "discount": D(self.total - grand),
                "grand": grand, "received": received, "change": change,
                "qr_payload": self.qr_payload if self.method.get() == "qr" else None,
                "account": self.shop.promptpay_name or self.shop.name,
                "promptpay": promptpay.mask_id(self.shop.promptpay_id) if self.shop.promptpay_id else "",
            })
        except Exception:  # จอลูกค้าพัง ห้ามทำให้รับเงินไม่ได้
            pass

    def confirm(self) -> None:
        try:
            disc = parse_money(self.discount.get(), "ส่วนลด")
            method = self.method.get()
            rec = None
            if method == "cash":
                rec = parse_money(self.received.get(), "รับเงิน") if self.received.get().strip() else None
            payment: Payment = make_payment(method, self.total, disc, rec)
        except AppError as exc:
            self.err.configure(text=exc.message)
            return
        self.ok(payment)


def ask_payment(parent: tk.Misc, total: Decimal, shop: ShopConfig | None = None,
                on_update: Callable[[dict[str, Any]], None] | None = None) -> Payment | None:
    return PaymentDialog(parent, total, shop, on_update).show()
