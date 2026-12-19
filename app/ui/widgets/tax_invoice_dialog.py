"""ออกใบกำกับภาษีเต็มรูปจากบิลที่ชำระแล้ว + เปิด PDF"""
from __future__ import annotations

import os
import tkinter as tk
from typing import Any

import ttkbootstrap as tb

from app import constants as C
from app.config import AppConfig
from app.models import order as order_model
from app.models import shop_info, tax_invoice
from app.models.tax_invoice import Buyer, TaxInvoice
from app.ui.common import ModalDialog, guard, make_tree, run_async, show_error
from app.ui.theme import FONTS
from app.utils.formatting import money

FIELDS = [("name", "ชื่อผู้ซื้อ / บริษัท *"), ("branch", "สำนักงานใหญ่ / สาขา"), ("tax_id", "เลขประจำตัวผู้เสียภาษี"),
          ("address", "ที่อยู่"), ("contact", "ชื่อผู้ติดต่อ"), ("phone", "เบอร์โทร"), ("email", "อีเมล"),
          ("reference", "อ้างอิง (เช่น เลข PO)"), ("note", "หมายเหตุ")]


class TaxInvoiceDialog(ModalDialog):
    def __init__(self, parent: tk.Misc, order: Any, cfg: AppConfig, user_id: int | None) -> None:
        super().__init__(parent, f"ออกใบกำกับภาษีเต็มรูป — บิล {order.order_no}", padding=C.PAD_L)
        self.order, self.cfg, self.user_id = order, cfg, user_id
        tb.Label(self.body, text=f"บิล {order.order_no} • ยอด {money(order.grand_total)} "
                                 f"• ใบกำกับจะลงวันที่ขาย", font=FONTS.body).pack(anchor="w")

        # ค้นหาลูกค้าเดิม
        sf = tb.Labelframe(self.body, text="ลูกค้าเดิม (ค้นจากชื่อ / เลขภาษี / เบอร์โทร)", padding=C.PAD_S)
        sf.pack(fill="x", pady=(C.PAD_S, 0))
        self.q = tk.StringVar()
        e = tb.Entry(sf, textvariable=self.q)
        e.pack(fill="x")
        self.ctree, frame = make_tree(sf, [("name", "ชื่อ", 260, "w"), ("tax", "เลขภาษี", 140, "w"),
                                           ("branch", "สาขา", 110, "w")], height=3)
        frame.pack(fill="x", pady=(4, 0))
        self.customers: dict[str, dict[str, Any]] = {}
        self.q.trace_add("write", lambda *_: self._search())
        self.ctree.bind("<<TreeviewSelect>>", lambda e: self._pick())

        form = tb.Frame(self.body)
        form.pack(fill="x", pady=(C.PAD_S, 0))
        form.columnconfigure(1, weight=1)
        self.v: dict[str, tk.StringVar] = {}
        for r, (key, label) in enumerate(FIELDS):
            tb.Label(form, text=label).grid(row=r, column=0, sticky="w", pady=2, padx=(0, C.PAD_S))
            var = tk.StringVar(value=tax_invoice.HEAD_OFFICE if key == "branch" else "")
            self.v[key] = var
            if key == "branch":
                w: tk.Widget = tb.Combobox(form, textvariable=var, values=[tax_invoice.HEAD_OFFICE, "สาขาที่ 00001"])
            else:
                w = tb.Entry(form, textvariable=var, width=52)
            w.grid(row=r, column=1, sticky="ew", pady=2)
        self.remember = tk.BooleanVar(value=True)
        tb.Checkbutton(self.body, text="จำข้อมูลลูกค้านี้ไว้ใช้ครั้งหน้า", variable=self.remember,
                       bootstyle="round-toggle").pack(anchor="w", pady=(C.PAD_S, 0))
        bar = tb.Frame(self.body)
        bar.pack(fill="x", pady=(C.PAD_M, 0))
        tb.Button(bar, text="ยกเลิก (Esc)", bootstyle="light", command=self.cancel).pack(side="right")
        tb.Button(bar, text="🧾 ออกใบกำกับภาษี (Ctrl+Enter)", bootstyle="success", command=self.submit).pack(
            side="right", padx=C.PAD_S)
        self.bind("<Control-Return>", lambda e: self.submit())
        self._search()
        self.after(50, e.focus_set)

    def _search(self) -> None:
        rows = guard(self, tax_invoice.search_customers, self.q.get()) or []
        self.customers = {str(c["id"]): c for c in rows}
        self.ctree.delete(*self.ctree.get_children())
        for c in rows:
            self.ctree.insert("", "end", iid=str(c["id"]), values=(c["name"], c["tax_id"] or "-", c["branch"]))

    def _pick(self) -> None:
        sel = self.ctree.selection()
        if not sel:
            return
        b = tax_invoice.buyer_from_customer(self.customers[sel[0]])
        for k in ("name", "branch", "tax_id", "address", "contact", "phone", "email"):
            self.v[k].set(getattr(b, k))

    def submit(self) -> None:
        g = {k: v.get() for k, v in self.v.items()}
        buyer = Buyer(g["name"], g["branch"], g["tax_id"], g["address"], g["contact"], g["phone"], g["email"])
        inv = guard(self, tax_invoice.issue, self.order.id, buyer, self.user_id, self.cfg.shop,
                    g["reference"], g["note"], bool(self.remember.get()))
        if inv is not None:
            self.ok(inv)


def open_pdf(parent: tk.Misc, inv: TaxInvoice, reprint: bool = False, on_done: Any = None) -> None:
    """สร้าง PDF ในพื้นหลังแล้วเปิดด้วยโปรแกรมอ่าน PDF ของเครื่อง"""
    from app.utils import tax_invoice_pdf

    def work() -> str:
        items = order_model.get_order(inv.order_id).items
        return str(tax_invoice_pdf.make_pdf(inv, items, shop_info.logo_png(), reprint=reprint))

    def done(path: str) -> None:
        try:
            os.startfile(path)  # type: ignore[attr-defined]
        except OSError as exc:
            show_error(parent, f"สร้าง PDF แล้วแต่เปิดไม่ได้: {path}\n{exc}")
        if on_done:
            on_done(path)

    run_async(work, done, lambda exc: show_error(parent, exc))


def issue_flow(parent: tk.Misc, order_id: int, cfg: AppConfig, user_id: int | None) -> TaxInvoice | None:
    """ใช้ร่วมกันจากหน้าขาย (หลังชำระเงิน) และหน้ารายงาน"""
    if not shop_info.vat_registered(cfg.shop):
        show_error(parent, "ร้านยังไม่ได้ตั้งค่าการจด VAT\nตั้งที่ ตั้งค่า → ข้อมูลร้าน: เปิด VAT และใส่เลขผู้เสียภาษี 13 หลัก")
        return None
    order = guard(parent, order_model.get_order, order_id)
    if order is None:
        return None
    existing = guard(parent, tax_invoice.active_for_order, order_id)
    if existing:
        from app.ui.common import ask_yes_no

        if ask_yes_no(parent, f"บิลนี้ออกใบกำกับภาษีแล้ว เลขที่ {existing.invoice_no}\n"
                              f"ผู้ซื้อ: {existing.buyer.name}\n\nเปิดสำเนา PDF?", yes="เปิดสำเนา", no="ปิด"):
            open_pdf(parent, existing, reprint=True)
        return existing
    inv = TaxInvoiceDialog(parent, order, cfg, user_id).show()
    if inv:
        open_pdf(parent, inv)
    return inv
