"""หน้ารายงาน: ยอดขาย วันนี้/7 วัน/เดือนนี้/กำหนดเอง, Top 10, กำไร, ช่องทางชำระ, รายการบิล (ยกเลิกบิล/พิมพ์ซ้ำ)"""
from __future__ import annotations

import os
import tkinter as tk
from datetime import date, datetime, timedelta
from pathlib import Path
from tkinter import filedialog
from typing import TYPE_CHECKING, Any

import ttkbootstrap as tb

from app import timeutil
from app import constants as C
from app.models import order as order_model
from app.models import report as report_model
from app.models import setting, tax_invoice
from app.ui.common import (BaseScreen, ModalDialog, ask_text, ask_yes_no, fill_tree, guard, make_tree,
                           run_async, show_error, show_success, show_warning, try_run)
from app.ui.theme import FONTS
from app.utils import excel_io, receipt
from app.utils.formatting import money, thai_date, thai_datetime

if TYPE_CHECKING:
    from app.ui.main_window import MainWindow


class ReportScreen(BaseScreen):
    title_text = "รายงานยอดขาย"
    admin_only = True

    def __init__(self, master: tk.Misc, app: "MainWindow") -> None:
        super().__init__(master, app)
        self.start = timeutil.business_today()
        self.end = timeutil.business_today()
        self.data: dict[str, Any] = {}

        bar = tb.Frame(self.content)
        bar.pack(fill="x", pady=(0, C.PAD_S))
        self.period = tk.StringVar(value="today")
        for code, label in (("today", "วันนี้"), ("week", "7 วันล่าสุด"), ("month", "เดือนนี้"),
                            ("custom", "กำหนดเอง")):
            tb.Radiobutton(bar, text=label, value=code, variable=self.period, bootstyle="primary-outline-toolbutton",
                           command=self.period_changed).pack(side="left", padx=2, ipadx=8, ipady=4)
        self.v_from = tk.StringVar()
        self.v_to = tk.StringVar()
        self.custom = tb.Frame(bar)
        tb.Label(self.custom, text="จาก").pack(side="left", padx=(C.PAD_M, 4))
        tb.Entry(self.custom, textvariable=self.v_from, width=11).pack(side="left")
        tb.Label(self.custom, text="ถึง").pack(side="left", padx=4)
        tb.Entry(self.custom, textvariable=self.v_to, width=11).pack(side="left")
        tb.Button(self.custom, text="ดู", bootstyle="primary", command=self.apply_custom).pack(side="left", padx=4)
        tb.Label(self.custom, text="(ปี ค.ศ. เช่น 2026-12-01)", font=FONTS.small,
                 foreground=C.COLOR_MUTED).pack(side="left")
        tb.Button(bar, text="⬆ Export Excel", bootstyle="success-outline", command=self.export).pack(side="right")
        self.btn_cutoff = tb.Button(bar, text="", bootstyle="dark-outline", command=self.set_cutoff)
        self.btn_cutoff.pack(side="right", padx=(0, C.PAD_S))
        tb.Button(bar, text="⟳", bootstyle="dark-outline", command=self.load).pack(side="right", padx=C.PAD_S)

        self.range_label = tb.Label(self.content, text="", font=FONTS.body, foreground=C.COLOR_MUTED)
        self.range_label.pack(anchor="w")

        kpi = tb.Frame(self.content)
        kpi.pack(fill="x", pady=C.PAD_S)
        self.kpis: dict[str, tb.Label] = {}
        for key, label, style in (("revenue", "ยอดขายสุทธิ", "success"), ("bills", "จำนวนบิล", "info"),
                                  ("avg_bill", "เฉลี่ยต่อบิล", "primary"), ("cost", "ต้นทุน", "dark"),
                                  ("profit", "กำไรขั้นต้น", "warning")):
            box = tb.Frame(kpi, padding=C.PAD_M, bootstyle=style)
            box.pack(side="left", fill="x", expand=True, padx=(0, C.PAD_S))
            tb.Label(box, text=label, font=FONTS.body, bootstyle=f"inverse-{style}").pack(anchor="w")
            v = tb.Label(box, text="-", font=FONTS.title, bootstyle=f"inverse-{style}")
            v.pack(anchor="w")
            self.kpis[key] = v

        nb = tb.Notebook(self.content)
        nb.pack(fill="both", expand=True, pady=(C.PAD_S, 0))
        self.top_tree, f = make_tree(nb, [("rank", "#", 40, "center"), ("name", "เมนู", 260, "w"),
                                          ("qty", "จำนวนขาย", 100, "e"), ("revenue", "ยอดขาย", 120, "e"),
                                          ("profit", "กำไร", 120, "e")])
        nb.add(f, text="🏆 เมนูขายดี Top 10")
        self.day_tree, f = make_tree(nb, [("day", "วันที่", 160, "w"), ("bills", "บิล", 80, "e"),
                                          ("revenue", "ยอดขาย", 130, "e"), ("cost", "ต้นทุน", 130, "e"),
                                          ("profit", "กำไร", 130, "e")])
        nb.add(f, text="📅 รายวัน")
        self.pay_tree, f = make_tree(nb, [("method", "ช่องทาง", 200, "w"), ("bills", "บิล", 80, "e"),
                                          ("revenue", "ยอดขาย", 130, "e")])
        nb.add(f, text="💳 ช่องทางชำระ")

        bills = tb.Frame(nb)
        self.bill_tree, f = make_tree(bills, [("no", "เลขบิล", 130, "w"), ("time", "เวลา", 170, "w"),
                                              ("user", "พนักงาน", 100, "w"), ("method", "ชำระ", 110, "w"),
                                              ("total", "ยอดสุทธิ", 110, "e"), ("status", "สถานะ", 100, "center")])
        f.pack(fill="both", expand=True)
        bb = tb.Frame(bills)
        bb.pack(fill="x", pady=(C.PAD_S, 0))
        tb.Button(bb, text="🔎 ดูรายละเอียด", bootstyle="info-outline", command=self.view_bill).pack(side="left")
        tb.Button(bb, text="🖨 พิมพ์ใบเสร็จซ้ำ", bootstyle="dark-outline", command=self.reprint).pack(
            side="left", padx=C.PAD_S)
        tb.Button(bb, text="🧾 ออกใบกำกับภาษี", bootstyle="dark-outline", command=self.issue_invoice).pack(
            side="left")
        tb.Button(bb, text="✖ ยกเลิกบิล (Void)", bootstyle="danger-outline", command=self.void).pack(side="right")
        self.bill_tree.bind("<Double-1>", lambda e: self.view_bill())
        nb.add(bills, text="🧾 รายการบิล")

        invs = tb.Frame(nb)
        self.inv_tree, f = make_tree(invs, [("no", "เลขที่", 130, "w"), ("date", "วันที่", 110, "w"),
                                            ("bill", "บิล", 120, "w"), ("buyer", "ผู้ซื้อ", 260, "w"),
                                            ("tax", "เลขภาษีผู้ซื้อ", 130, "w"), ("vat", "VAT", 90, "e"),
                                            ("total", "รวม", 100, "e"), ("status", "สถานะ", 90, "center")])
        f.pack(fill="both", expand=True)
        ib = tb.Frame(invs)
        ib.pack(fill="x", pady=(C.PAD_S, 0))
        tb.Button(ib, text="📄 เปิด PDF (สำเนา)", bootstyle="info-outline", command=self.open_invoice).pack(side="left")
        tb.Button(ib, text="✖ ยกเลิกใบกำกับภาษี", bootstyle="danger-outline", command=self.cancel_invoice).pack(
            side="right")
        self.inv_tree.bind("<Double-1>", lambda e: self.open_invoice())
        self.invoices: dict[str, Any] = {}
        nb.add(invs, text="📑 ใบกำกับภาษี")

        self.audit_tree, f = make_tree(nb, [("time", "เวลา", 150, "w"), ("user", "ผู้ใช้", 100, "w"),
                                            ("station", "เครื่อง", 110, "w"), ("action", "การกระทำ", 170, "w"),
                                            ("detail", "รายละเอียด", 420, "w")])
        nb.add(f, text="🛡 บันทึกการใช้งาน")

    # ------------------------------------------------------------
    def on_show(self) -> None:
        self._render_cutoff()
        self.period_changed()

    def _render_cutoff(self) -> None:
        start = timeutil.business_day_start(refresh=True)
        self.btn_cutoff.configure(text=f"🕓 ตัดยอดวัน {start:%H:%M}")

    def set_cutoff(self) -> None:
        current = timeutil.business_day_start(refresh=True)
        text = ask_text(self, "เวลาตัดยอดวัน (วันทำการ)",
                        "ร้านเปิดเลยเที่ยงคืน? ตั้งเวลาตัดยอด เช่น 04:00\n"
                        "= บิลหลังเที่ยงคืนถึงตี 4 นับเป็นยอดของวันก่อนหน้า  (00:00 = ตามปฏิทิน)\n"
                        "มีผลกับบิลใหม่เท่านั้น บิลที่ชำระไปแล้วยังอยู่วันเดิม", current.strftime("%H:%M"))
        if not text:
            return
        try:
            new = timeutil.set_business_day_start(text)
        except ValueError as exc:
            show_error(self, str(exc))
            return
        from app.models import setting
        setting.audit(self.app.user.id, "setting_changed", {"entity": "business_day_start",
                                                            "old": current.strftime("%H:%M"),
                                                            "new": new.strftime("%H:%M")})
        self._render_cutoff()
        self.period_changed()

    def period_changed(self) -> None:
        today = timeutil.business_today()
        p = self.period.get()
        if p == "custom":
            self.custom.pack(side="left")
            if not self.v_from.get():
                self.v_from.set(today.replace(day=1).isoformat())
                self.v_to.set(today.isoformat())
            return
        self.custom.pack_forget()
        if p == "today":
            self.start = self.end = today
        elif p == "week":
            self.start, self.end = today - timedelta(days=6), today
        else:
            self.start, self.end = today.replace(day=1), today
        self.load()

    def apply_custom(self) -> None:
        try:
            s = date.fromisoformat(self.v_from.get().strip())
            e = date.fromisoformat(self.v_to.get().strip())
        except ValueError:
            show_error(self, "รูปแบบวันที่ไม่ถูกต้อง ใช้ ปปปป-ดด-วว เช่น 2026-12-01")
            return
        if s > e:
            s, e = e, s
        if (e - s).days > 366:
            show_warning(self, "เลือกช่วงได้ไม่เกิน 1 ปี")
            return
        self.start, self.end = s, e
        self.load()

    def load(self) -> None:
        s, e = self.start, self.end
        self.range_label.configure(text=f"ช่วงวันที่ {thai_date(s)} – {thai_date(e)}  (กำลังโหลด...)")

        def work() -> dict[str, Any]:
            return {"summary": report_model.summary(s, e), "daily": report_model.daily(s, e),
                    "top": report_model.top_products(s, e), "payment": report_model.by_payment(s, e),
                    "orders": order_model.list_orders(s, e), "invoices": tax_invoice.list_invoices(s, e),
                    "audit": setting.recent_audit(*timeutil.business_range(s, e))}

        def done(data: dict[str, Any]) -> None:
            if not self.winfo_exists():
                return
            self.data = data
            self.render()

        run_async(work, done, lambda exc: show_error(self, exc))

    def render(self) -> None:
        d = self.data
        s = d["summary"]
        self.range_label.configure(text=f"ช่วงวันที่ {thai_date(self.start)} – {thai_date(self.end)}"
                                        f"   •   ส่วนลดรวม {money(s['discount'])}   •   ยกเลิก {s['voided']} บิล")
        self.kpis["revenue"].configure(text=money(s["revenue"]))
        self.kpis["bills"].configure(text=f"{s['bills']:,}")
        self.kpis["avg_bill"].configure(text=money(s["avg_bill"]))
        self.kpis["cost"].configure(text=money(s["cost"]))
        self.kpis["profit"].configure(text=money(s["profit"]))
        fill_tree(self.top_tree, [(str(r["rank"]), (r["rank"], r["name"], r["qty"], money(r["revenue"], False),
                                                    money(r["profit"], False)), ()) for r in d["top"]])
        fill_tree(self.day_tree, [(r["day"].isoformat(), (thai_date(r["day"]), r["bills"],
                                                          money(r["revenue"], False), money(r["cost"], False),
                                                          money(r["profit"], False)), ())
                                  for r in reversed(d["daily"])])
        fill_tree(self.pay_tree, [(str(i), (C.PAYMENT_METHODS.get(r["method"] or "", "-"), r["bills"],
                                            money(r["revenue"], False)), ()) for i, r in enumerate(d["payment"])])
        fill_tree(self.bill_tree, [(str(o.id), (o.order_no, thai_datetime(o.completed_at or o.created_at),
                                                o.username, C.PAYMENT_METHODS.get(o.payment_method or "", "-"),
                                                money(o.grand_total, False), C.ORDER_STATUS[o.status]),
                                    ("voided",) if o.status == "voided" else ()) for o in d["orders"]])
        self.invoices = {str(i.id): i for i in d.get("invoices", [])}
        fill_tree(self.inv_tree, [(str(i.id), (i.invoice_no, thai_date(i.invoice_date), i.order_no, i.buyer.name,
                                               i.buyer.tax_id or "-", money(i.vat_amount, False),
                                               money(i.grand_total, False),
                                               "ใช้งาน" if i.status == "issued" else "ยกเลิก"),
                                   ("voided",) if i.status == "cancelled" else ()) for i in d.get("invoices", [])])
        fill_tree(self.audit_tree, [(str(a["id"]), (thai_datetime(a["created_at"]), a.get("username") or "-",
                                                    a.get("station_name") or "-",
                                                    C.AUDIT_ACTIONS.get(a["action"], a["action"]),
                                                    audit_summary(a.get("detail"))), ())
                                    for a in d.get("audit", [])])

    # ------------------------------------------------------------ bills
    def _selected_bill(self) -> int | None:
        sel = self.bill_tree.selection()
        if not sel:
            show_warning(self, "เลือกบิลในแท็บ \"รายการบิล\" ก่อน")
            return None
        return int(sel[0])

    def view_bill(self) -> None:
        oid = self._selected_bill()
        if oid is None:
            return
        o = guard(self, order_model.get_order, oid)
        if o:
            from app.ui.widgets.receipt_view import ReceiptPreview

            extra = f"เหตุผลที่ยกเลิก: {o.void_reason}" if o.status == "voided" and o.void_reason else ""
            on_print = (lambda: self._print(o)) if o.status == "completed" else None
            ReceiptPreview(self, receipt.blocks_for(o, self.app.cfg, reprint=True),
                           receipt.paper_mm(self.app.cfg.app), f"บิล {o.order_no}", extra, on_print).show()

    def reprint(self) -> None:
        oid = self._selected_bill()
        if oid is None:
            return
        o = guard(self, order_model.get_order, oid)
        if o is None:
            return
        if o.status != "completed":
            show_warning(self, "พิมพ์ใบเสร็จได้เฉพาะบิลที่ชำระแล้ว")
            return
        self._print(o)

    def _print(self, o: Any) -> None:
        cfg = self.app.cfg
        run_async(lambda: receipt.print_order(o, cfg, reprint=True),
                  lambda _: self.winfo_exists() and self.app.set_message(f"🖨 ส่งพิมพ์บิล {o.order_no} แล้ว (สำเนา)"),
                  lambda exc: show_error(self, exc))

    # ------------------------------------------------------------ tax invoices
    def issue_invoice(self) -> None:
        oid = self._selected_bill()
        if oid is None:
            return
        from app.ui.widgets.tax_invoice_dialog import issue_flow

        if issue_flow(self, oid, self.app.cfg, self.app.user.id):
            self.load()

    def _selected_invoice(self) -> Any:
        sel = self.inv_tree.selection()
        if not sel:
            show_warning(self, "เลือกใบกำกับภาษีในแท็บ \"ใบกำกับภาษี\" ก่อน")
            return None
        return self.invoices.get(sel[0])

    def open_invoice(self) -> None:
        inv = self._selected_invoice()
        if inv:
            from app.ui.widgets.tax_invoice_dialog import open_pdf

            open_pdf(self, inv, reprint=True)

    def cancel_invoice(self) -> None:
        inv = self._selected_invoice()
        if inv is None:
            return
        if inv.status != "issued":
            show_warning(self, "ใบกำกับภาษีนี้ถูกยกเลิกไปแล้ว")
            return
        if not ask_yes_no(self, f"ยกเลิกใบกำกับภาษี {inv.invoice_no}\n"
                                f"ผู้ซื้อ {inv.buyer.name} ยอด {money(inv.grand_total)}?\n\n"
                                "เลขที่นี้จะถูกยกเลิกถาวร (ไม่นำกลับมาใช้) — ถ้าข้อมูลผิด ออกใบใหม่จากบิลเดิมได้\n"
                                "ควรเรียกต้นฉบับคืนจากลูกค้าแล้วเก็บไว้คู่กับสำเนา", yes="ยกเลิกใบกำกับ", no="ไม่",
                          danger=True):
            return
        reason = ask_text(self, "เหตุผลการยกเลิกใบกำกับภาษี", "เช่น ชื่อ/เลขภาษีผู้ซื้อผิด, ลูกค้าคืนสินค้า")
        if not reason:
            return
        if try_run(self, tax_invoice.cancel, inv.id, self.app.user.id, reason):
            self.app.set_message(f"ยกเลิกใบกำกับภาษี {inv.invoice_no} แล้ว")
            self.load()

    def void(self) -> None:
        oid = self._selected_bill()
        if oid is None:
            return
        o = guard(self, order_model.get_order, oid)
        if o is None:
            return
        if o.status != "completed":
            show_warning(self, "ยกเลิกได้เฉพาะบิลที่ชำระแล้ว")
            return
        bill_day = o.business_date or (o.completed_at.date() if o.completed_at else None)
        backdated = bool(bill_day and bill_day < timeutil.business_today())
        if backdated:
            # นโยบายชั่วคราว: void ย้อนวันต้องรู้ผลกระทบและพิมพ์ยืนยัน (รอนักบัญชีกำหนดรูปแบบรายงาน)
            if not ask_yes_no(self, f"⚠️ บิล {o.order_no} เป็นยอดของวันที่ {thai_date(bill_day)} — ไม่ใช่วันนี้\n\n"
                                    f"ถ้ายกเลิก ยอดขายของวันที่ {thai_date(bill_day)} จะลดลง {money(o.grand_total)} ย้อนหลัง\n"
                                    "รายงาน/สรุปยอดที่ส่งไปแล้วของวันนั้นจะไม่ตรงกับในระบบ\n"
                                    "และระบบจะบันทึกว่าเป็นการยกเลิกย้อนหลัง", "ยกเลิกบิลย้อนหลัง",
                              yes="เข้าใจแล้ว ทำต่อ", no="ไม่ยกเลิก", danger=True):
                return
            if (ask_text(self, "ยืนยันยกเลิกบิลย้อนหลัง", "พิมพ์คำว่า  ยืนยัน  เพื่อยกเลิกบิลของวันก่อนหน้า") or "") \
                    .strip() != "ยืนยัน":
                return
        elif not ask_yes_no(self, f"ยกเลิกบิล {o.order_no} ยอด {money(o.grand_total)}?\n"
                                  "ยอดขายจะถูกหักออก และคืนสต็อกให้อัตโนมัติ", yes="ยกเลิกบิล", no="ไม่",
                            danger=True):
            return
        reason = ask_text(self, "เหตุผลการยกเลิกบิล", "ระบุเหตุผล (เช่น คิดเงินผิด, ลูกค้าเปลี่ยนใจ)")
        if not reason:
            return
        guard(self, order_model.void_order, oid, self.app.user.id, reason, backdated)
        self.load()

    # ------------------------------------------------------------ export
    def export(self) -> None:
        if not self.data:
            return
        C.EXPORT_DIR.mkdir(parents=True, exist_ok=True)
        path = filedialog.asksaveasfilename(
            parent=self, title="Export รายงาน", defaultextension=".xlsx", initialdir=str(C.EXPORT_DIR),
            initialfile=f"report_{self.start:%Y%m%d}_{self.end:%Y%m%d}.xlsx", filetypes=[("Excel", "*.xlsx")])
        if not path:
            return
        d = self.data
        s = d["summary"]
        sheets = {
            "สรุป": (["หัวข้อ", "ค่า"], [
                ["ช่วงวันที่", f"{self.start.isoformat()} ถึง {self.end.isoformat()}"],
                ["จำนวนบิล", s["bills"]], ["จำนวนชิ้น", s["items"]], ["ยอดก่อนส่วนลด", s["gross"]],
                ["ส่วนลด", s["discount"]], ["ยอดขายสุทธิ", s["revenue"]], ["ต้นทุน", s["cost"]],
                ["กำไรขั้นต้น", s["profit"]], ["เฉลี่ยต่อบิล", s["avg_bill"]], ["บิลที่ยกเลิก", s["voided"]],
                ["ออกรายงานเมื่อ", datetime.now()]]),
            "รายวัน": (["วันที่", "บิล", "ยอดขาย", "ต้นทุน", "กำไร"],
                       [[r["day"], r["bills"], r["revenue"], r["cost"], r["profit"]] for r in d["daily"]]),
            "Top10": (["อันดับ", "เมนู", "จำนวน", "ยอดขาย", "กำไร"],
                      [[r["rank"], r["name"], r["qty"], r["revenue"], r["profit"]] for r in d["top"]]),
            "ช่องทางชำระ": (["ช่องทาง", "บิล", "ยอดขาย"],
                            [[C.PAYMENT_METHODS.get(r["method"] or "", "-"), r["bills"], r["revenue"]]
                             for r in d["payment"]]),
            "รายการบิล": (["เลขบิล", "เวลา", "พนักงาน", "ชำระ", "ยอดรวม", "ส่วนลด", "ยอดสุทธิ", "สถานะ"],
                          [[o.order_no, o.completed_at or o.created_at, o.username,
                            C.PAYMENT_METHODS.get(o.payment_method or "", "-"), o.total, o.discount, o.grand_total,
                            C.ORDER_STATUS[o.status]] for o in d["orders"]]),
        }
        if try_run(self, excel_io.export_table, Path(path), sheets):
            show_success(self, f"Export รายงานแล้ว\n{path}")
            try:
                os.startfile(path)  # type: ignore[attr-defined]
            except OSError:
                pass


def audit_summary(detail: Any) -> str:
    """แปลง detail (JSON) เป็นข้อความสั้นอ่านง่าย เช่น "ลาเต้: price 55 → 49" """
    import json

    if not detail:
        return ""
    try:
        d = json.loads(detail)
    except (ValueError, TypeError):
        return str(detail)[:200]
    if not isinstance(d, dict):
        return str(d)[:200]
    name = d.get("product") or d.get("name") or d.get("username") or d.get("user") or d.get("order_no") or ""
    parts = [str(name)] if name else []
    for field, (old, new) in (d.get("changes") or {}).items():
        parts.append(f"{field}: {old if old is not None else '-'} → {new}")
    for key in ("reason", "note", "count_no", "file", "entity"):
        if key in d and key != "entity" and d[key]:
            parts.append(f"{key}: {d[key]}")
    if not d.get("changes") and not parts:
        parts.append(", ".join(f"{k}={v}" for k, v in d.items())[:200])
    return " • ".join(parts)[:300]
