"""หน้าตรวจนับสต็อก

แท็บ:
  📝 ใบตรวจนับ        — เริ่มนับ, กรอกยอด (คีย์บอร์ดล้วน: พิมพ์ → Enter ลงบรรทัดถัดไป), ยืนยันปรับยอด
  📈 ความเคลื่อนไหว   — วันนี้ / 7 วัน / เดือนนี้ / กำหนดเอง: ยกมา → รับ/ขาย/เบิก/ปรับ → คงเหลือ
  ⏱ รอบการนับ        — กำหนดว่าสินค้าไหนนับทุกวัน / ทุก 7 วัน / ทุกเดือน
พนักงาน: สร้างใบและกรอกยอดได้ • ผู้ดูแล: ยืนยัน/ยกเลิกใบ และตั้งรอบการนับ
"""
from __future__ import annotations

import os
import tkinter as tk
from datetime import date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from tkinter import filedialog
from typing import TYPE_CHECKING, Any

import ttkbootstrap as tb

from app import timeutil
from app import constants as C
from app.errors import ValidationError
from app.models import stock_count as sc_model
from app.models.stock_count import StockCount
from app.ui.common import (BaseScreen, ModalDialog, ask_yes_no, fill_tree, guard, make_tree, run_async, show_error,
                           show_success, show_warning, try_run)
from app.ui.theme import FONTS
from app.utils import excel_io
from app.utils.formatting import money, parse_qty, qty, thai_date, thai_datetime

if TYPE_CHECKING:
    from app.ui.main_window import MainWindow


def _signed(v: Any) -> str:
    if v is None:
        return ""
    if v == 0:
        return "0"
    s = f"{v:+,.2f}"
    return s.rstrip("0").rstrip(".") if "." in s else s


def _blank0(v: Any) -> str:
    """ช่องที่ไม่มีความเคลื่อนไหวให้เว้นว่าง อ่านง่ายกว่า +0"""
    return "" if not v else _signed(v)


class StockCountScreen(BaseScreen):
    title_text = "ตรวจนับสต็อก"

    def __init__(self, master: tk.Misc, app: "MainWindow") -> None:
        super().__init__(master, app)
        self.current: StockCount | None = None
        self.counts: list[StockCount] = []
        self.nb = tb.Notebook(self.content)
        self.nb.pack(fill="both", expand=True)
        self.nb.add(self._count_tab(self.nb), text="📝 ใบตรวจนับ")
        self.nb.add(self._movement_tab(self.nb), text="📈 ความเคลื่อนไหวสต็อก")
        self.nb.add(self._freq_tab(self.nb), text="⏱ รอบการนับ")
        self.nb.bind("<<NotebookTabChanged>>", lambda e: self._tab_changed())

    def on_show(self) -> None:
        self._tab_changed()

    def _tab_changed(self) -> None:
        idx = self.nb.index("current")
        if idx == 0:
            self.refresh_counts()
        elif idx == 1:
            self.load_movement()
        else:
            self.refresh_freq()

    # ================================================================ tab: ใบตรวจนับ
    def _count_tab(self, nb: tb.Notebook) -> tb.Frame:
        f = tb.Frame(nb, padding=C.PAD_S)
        f.columnconfigure(0, weight=2)
        f.columnconfigure(1, weight=5)
        f.rowconfigure(1, weight=1)

        top = tb.Frame(f)
        top.grid(row=0, column=0, columnspan=2, sticky="ew", pady=(0, C.PAD_S))
        tb.Button(top, text="➕ เริ่มตรวจนับใหม่", bootstyle="success", command=self.new_count).pack(side="left")
        self.due_label = tb.Label(top, text="", font=FONTS.body_bold, bootstyle="warning")
        self.due_label.pack(side="left", padx=C.PAD_M)

        left = tb.Frame(f)
        left.grid(row=1, column=0, sticky="nsew", padx=(0, C.PAD_S))
        self.count_tree, lf = make_tree(left, [("no", "เลขที่", 120, "w"), ("period", "รอบ", 100, "w"),
                                               ("status", "สถานะ", 85, "center"), ("progress", "นับแล้ว", 70, "center")],
                                        height=12)
        lf.pack(fill="both", expand=True)
        self.count_tree.tag_configure("draft", foreground=C.COLOR_WARN)
        self.count_tree.bind("<<TreeviewSelect>>", lambda e: self.load_selected())

        right = tb.Frame(f)
        right.grid(row=1, column=1, sticky="nsew")
        self.head_label = tb.Label(right, text="เลือกใบตรวจนับทางซ้าย หรือกด \"เริ่มตรวจนับใหม่\"",
                                   font=FONTS.large)
        self.head_label.pack(anchor="w")
        self.sub_label = tb.Label(right, text="", font=FONTS.small, foreground=C.COLOR_MUTED)
        self.sub_label.pack(anchor="w")

        # ส่วนล่าง pack ก่อน (side=bottom) ให้มองเห็นเสมอ
        bottom = tb.Frame(right)
        bottom.pack(side="bottom", fill="x", pady=(C.PAD_S, 0))
        self.summary_label = tb.Label(right, text="", font=FONTS.body_bold)   # บรรทัดของตัวเอง (จอแคบ 1024 ปุ่มไม่หลุด)
        self.summary_label.pack(side="bottom", anchor="w", pady=(C.PAD_S, 0))
        self.btn_complete = tb.Button(bottom, text="✔ ยืนยันและปรับยอด", bootstyle="success",
                                      command=self.complete)
        self.btn_complete.pack(side="right")
        self.btn_cancel = tb.Button(bottom, text="ยกเลิกใบนี้", bootstyle="danger-outline", command=self.cancel)
        self.btn_cancel.pack(side="right", padx=C.PAD_S)
        tb.Button(bottom, text="⬆ Export", bootstyle="dark-outline", command=self.export_count).pack(side="right")

        entry_row = tb.Labelframe(right, text="กรอกยอดที่นับได้ (พิมพ์ตัวเลข → Enter ไปรายการถัดไป, ↑/↓ เลือก)",
                                  padding=C.PAD_S)
        entry_row.pack(side="bottom", fill="x", pady=(C.PAD_S, 0))
        tb.Button(entry_row, text="บันทึก (Enter)", bootstyle="primary", command=self.save_item).pack(
            side="right", padx=(C.PAD_S, 0))          # pack ก่อน → จอแคบปุ่มไม่หลุด
        self.item_label = tb.Label(entry_row, text="—", font=FONTS.body_bold, width=18, anchor="w")
        self.item_label.pack(side="left")
        tb.Label(entry_row, text="นับได้").pack(side="left", padx=(C.PAD_S, 4))
        self.v_counted = tk.StringVar()
        self.e_counted = tb.Entry(entry_row, textvariable=self.v_counted, font=FONTS.large, width=8, justify="right")
        self.e_counted.pack(side="left")
        tb.Label(entry_row, text="หมายเหตุ").pack(side="left", padx=(C.PAD_S, 4))
        self.v_note = tk.StringVar()
        self.e_note = tb.Entry(entry_row, textvariable=self.v_note, width=10)
        self.e_note.pack(side="left", fill="x", expand=True)
        for w in (self.e_counted, self.e_note):
            w.bind("<Return>", lambda e: self.save_item())
            w.bind("<KP_Enter>", lambda e: self.save_item())
            w.bind("<Up>", lambda e: (self._move(-1), "break")[1])
            w.bind("<Down>", lambda e: (self._move(1), "break")[1])

        self.item_tree, rf = make_tree(right, [
            ("name", "สินค้า", 200, "w"), ("system", "ในระบบ", 80, "e"), ("counted", "นับได้", 80, "e"),
            ("var", "ส่วนต่าง", 80, "e"), ("value", "มูลค่าส่วนต่าง", 125, "e"), ("note", "หมายเหตุ", 150, "w")],
            height=10)
        rf.pack(fill="both", expand=True, pady=(C.PAD_S, 0))
        self.item_tree.tag_configure("pending", foreground=C.COLOR_MUTED)
        self.item_tree.tag_configure("minus", foreground=C.COLOR_ERROR)
        self.item_tree.tag_configure("plus", foreground=C.COLOR_OK)
        self.item_tree.bind("<<TreeviewSelect>>", lambda e: self._item_selected())
        self.item_tree.bind("<Return>", lambda e: self.e_counted.focus_set())
        self._set_editable(False)
        return f

    def refresh_counts(self, select: int | None = None) -> None:
        counts = guard(self, sc_model.list_counts)
        if counts is None:
            return
        self.counts = counts
        fill_tree(self.count_tree, [
            (str(c.id), (c.count_no, C.COUNT_PERIODS[c.period].split(" (")[0], C.COUNT_STATUS[c.status],
                         f"{c.counted_count}/{c.item_count}"),
             ("draft",) if c.status == "draft" else (("voided",) if c.status == "cancelled" else ()))
            for c in counts])
        due = guard(self, sc_model.due_products) or []
        self.due_label.configure(text=f"⚠️ ถึงรอบตรวจนับวันนี้ {len(due)} รายการ" if due else "✅ วันนี้ไม่มีรายการถึงรอบนับ")
        target = select or (self.current.id if self.current else None)
        if target and self.count_tree.exists(str(target)):
            self.count_tree.selection_set(str(target))
            self.count_tree.see(str(target))
        elif counts and not self.current:
            first = str(counts[0].id)
            self.count_tree.selection_set(first)

    def load_selected(self) -> None:
        sel = self.count_tree.selection()
        if not sel:
            return
        sc = guard(self, sc_model.get_count, int(sel[0]))
        if sc:
            self.current = sc
            self.render_count()

    def render_count(self, select_item: int | None = None) -> None:
        sc = self.current
        if sc is None:
            return
        self.head_label.configure(text=f"{sc.count_no} • {C.COUNT_PERIODS[sc.period]} • {C.COUNT_STATUS[sc.status]}")
        sub = f"เริ่ม {thai_datetime(sc.created_at)} โดย {sc.created_by or '-'}"
        if sc.completed_at:
            sub += f"   •   ปิด {thai_datetime(sc.completed_at)} โดย {sc.completed_by or '-'}"
        self.sub_label.configure(text=sub)
        rows = []
        for it in sc.items:
            var = it.variance
            tag = "pending" if var is None else ("minus" if var < 0 else ("plus" if var > 0 else ""))
            rows.append((str(it.id), (it.product_name, qty(it.system_qty),
                                      "" if it.counted_qty is None else qty(it.counted_qty), _signed(var),
                                      "" if var is None else money(it.variance_value, False), it.note),
                         (tag,) if tag else ()))
        fill_tree(self.item_tree, rows)
        counted = sum(1 for i in sc.items if i.counted_qty is not None)
        self.summary_label.configure(text=f"นับแล้ว {counted}/{len(sc.items)} รายการ   •   "
                                          f"มูลค่าส่วนต่างรวม {money(sc.variance_value)}")
        draft = sc.status == "draft"
        self._set_editable(draft)
        from app.models import stock as stock_model

        admin = self.app.user.is_admin
        can_adjust = admin or bool(guard(self, stock_model.staff_can_adjust))   # นโยบายร้าน
        self.btn_complete.configure(state="normal" if draft and can_adjust else "disabled",
                                    text="✔ ยืนยันและปรับยอด" if can_adjust else "✔ ให้ผู้ดูแลยืนยัน")
        self.btn_cancel.configure(state="normal" if draft and admin else "disabled")
        if sc.items:
            target = str(select_item) if select_item else next(
                (str(i.id) for i in sc.items if i.counted_qty is None), str(sc.items[0].id))
            self.item_tree.selection_set(target)
            self.item_tree.see(target)
            if draft:
                self.after(50, self._focus_entry)

    def _set_editable(self, on: bool) -> None:
        state = "normal" if on else "disabled"
        self.e_counted.configure(state=state)
        self.e_note.configure(state=state)

    def _focus_entry(self) -> None:
        if str(self.e_counted.cget("state")) == "normal":
            self.e_counted.focus_set()
            self.e_counted.select_range(0, "end")

    def _selected_item(self) -> sc_model.CountItem | None:
        sel = self.item_tree.selection()
        if not sel or self.current is None:
            return None
        return next((i for i in self.current.items if str(i.id) == sel[0]), None)

    def _item_selected(self) -> None:
        it = self._selected_item()
        if it is None:
            self.item_label.configure(text="—")
            return
        self.item_label.configure(text=f"{it.product_name} (ระบบ {qty(it.system_qty)})")
        self.v_counted.set("" if it.counted_qty is None else qty(it.counted_qty))
        self.v_note.set(it.note)

    def _move(self, step: int) -> None:
        kids = self.item_tree.get_children()
        sel = self.item_tree.selection()
        if not kids:
            return
        i = kids.index(sel[0]) if sel else 0
        j = max(0, min(len(kids) - 1, i + step))
        self.item_tree.selection_set(kids[j])
        self.item_tree.see(kids[j])
        self._focus_entry()

    def save_item(self) -> None:
        it = self._selected_item()
        if it is None or self.current is None or self.current.status != "draft":
            return
        text = self.v_counted.get().strip()
        try:
            counted = parse_qty(text, "ยอดที่นับได้") if text else None
        except ValidationError as exc:
            show_error(self, exc)
            return
        if not try_run(self, sc_model.set_counted, it.id, counted, self.v_note.get().strip()):
            return
        it.counted_qty, it.note = counted, self.v_note.get().strip()
        kids = self.item_tree.get_children()
        idx = kids.index(str(it.id))
        next_id = int(kids[idx + 1]) if idx + 1 < len(kids) else it.id
        self.render_count(select_item=next_id)
        c = next((x for x in self.counts if x.id == self.current.id), None)
        if c is not None and self.count_tree.exists(str(c.id)):
            done = sum(1 for i in self.current.items if i.counted_qty is not None)
            self.count_tree.set(str(c.id), "progress", f"{done}/{len(self.current.items)}")

    def new_count(self) -> None:
        res = NewCountDialog(self).show()
        if not res:
            return
        period, note = res
        cid = guard(self, sc_model.create_count, period, self.app.user.id, note)
        if cid:
            self.current = None
            self.refresh_counts(select=cid)
            self.load_selected()

    def complete(self) -> None:
        sc = self.current
        if sc is None:
            return
        pending = sum(1 for i in sc.items if i.counted_qty is None)
        msg = (f"ยืนยันใบตรวจนับ {sc.count_no}?\nระบบจะปรับยอดสต็อกตามส่วนต่าง (มูลค่ารวม {money(sc.variance_value)})")
        if pending:
            msg += f"\n\n⚠️ ยังไม่ได้กรอก {pending} รายการ — รายการเหล่านี้จะไม่ถูกปรับยอด"
        if not ask_yes_no(self, msg, yes="ยืนยันปรับยอด", no="กลับไปนับต่อ"):
            return
        res = guard(self, sc_model.complete, sc.id, self.app.user.id)
        if res:
            show_success(self, f"ปรับยอดแล้ว {res['adjusted']} รายการ, ตรงกับระบบ {res['unchanged']} รายการ"
                               + (f", ข้าม {res['skipped']} รายการ" if res["skipped"] else "")
                               + f"\nมูลค่าส่วนต่างรวม {money(res['value'])}")
            self.refresh_counts(select=sc.id)
            self.load_selected()
            self.app.refresh_alerts()

    def cancel(self) -> None:
        sc = self.current
        if sc and ask_yes_no(self, f"ยกเลิกใบตรวจนับ {sc.count_no}?\n(ยอดสต็อกจะไม่ถูกปรับ)", yes="ยกเลิกใบนี้",
                             no="ไม่", danger=True):
            if try_run(self, sc_model.cancel, sc.id, self.app.user.id):
                self.refresh_counts(select=sc.id)
                self.load_selected()

    def export_count(self) -> None:
        sc = self.current
        if sc is None:
            return
        path = self._ask_save(f"{sc.count_no}.xlsx")
        if not path:
            return
        rows = [[i.product_name, i.system_qty, i.counted_qty, i.variance, i.unit_cost, i.variance_value, i.note]
                for i in sc.items]
        sheets = {"ใบตรวจนับ": (["สินค้า", "ยอดในระบบ", "นับได้", "ส่วนต่าง", "ต้นทุน/หน่วย", "มูลค่าส่วนต่าง",
                                 "หมายเหตุ"], rows),
                  "ข้อมูลใบ": (["หัวข้อ", "ค่า"], [["เลขที่", sc.count_no], ["รอบ", C.COUNT_PERIODS[sc.period]],
                                                 ["สถานะ", C.COUNT_STATUS[sc.status]], ["เริ่ม", sc.created_at],
                                                 ["ผู้เริ่ม", sc.created_by], ["ปิด", sc.completed_at],
                                                 ["ผู้ยืนยัน", sc.completed_by],
                                                 ["มูลค่าส่วนต่างรวม", sc.variance_value]])}
        self._export(path, sheets)

    # ================================================================ tab: ความเคลื่อนไหว
    def _movement_tab(self, nb: tb.Notebook) -> tb.Frame:
        f = tb.Frame(nb, padding=C.PAD_S)
        bar = tb.Frame(f)
        bar.pack(fill="x", pady=(0, C.PAD_S))
        self.mv_period = tk.StringVar(value="today")
        for code, label in (("today", "วันนี้"), ("week", "7 วันล่าสุด"), ("month", "เดือนนี้"), ("custom", "กำหนดเอง")):
            tb.Radiobutton(bar, text=label, value=code, variable=self.mv_period,
                           bootstyle="primary-outline-toolbutton", command=self._mv_period_changed).pack(
                side="left", padx=2, ipadx=8, ipady=4)
        self.mv_custom = tb.Frame(bar)
        self.mv_from, self.mv_to = tk.StringVar(), tk.StringVar()
        tb.Label(self.mv_custom, text="จาก").pack(side="left", padx=(C.PAD_M, 4))
        tb.Entry(self.mv_custom, textvariable=self.mv_from, width=11).pack(side="left")
        tb.Label(self.mv_custom, text="ถึง").pack(side="left", padx=4)
        tb.Entry(self.mv_custom, textvariable=self.mv_to, width=11).pack(side="left")
        tb.Button(self.mv_custom, text="ดู", bootstyle="primary", command=self._mv_custom).pack(side="left", padx=4)
        tb.Button(bar, text="⬆ Export Excel", bootstyle="success-outline", command=self.export_movement).pack(
            side="right")
        self.mv_label = tb.Label(f, text="", font=FONTS.body, foreground=C.COLOR_MUTED)
        self.mv_label.pack(anchor="w")
        self.mv_tree, tf = make_tree(f, [
            ("name", "สินค้า", 190, "w"), ("opening", "ยกมา", 75, "e"), ("receive", "รับเข้า", 75, "e"),
            ("sell", "ขาย", 75, "e"), ("use", "เบิกใช้", 75, "e"), ("void", "คืนจากยกเลิก", 110, "e"),
            ("adjust", "ปรับยอด", 75, "e"), ("count", "ตรวจนับ", 75, "e"), ("closing", "คงเหลือ", 80, "e"),
            ("value", "มูลค่าส่วนต่าง", 125, "e")], height=14)
        tf.pack(fill="both", expand=True)
        self.mv_tree.tag_configure("minus", foreground=C.COLOR_ERROR)
        self.mv_start = self.mv_end = timeutil.business_today()
        self.mv_rows: list[dict[str, Any]] = []
        return f

    def _mv_period_changed(self) -> None:
        today = timeutil.business_today()
        p = self.mv_period.get()
        if p == "custom":
            self.mv_custom.pack(side="left")
            if not self.mv_from.get():
                self.mv_from.set(today.replace(day=1).isoformat())
                self.mv_to.set(today.isoformat())
            return
        self.mv_custom.pack_forget()
        self.mv_start = {"today": today, "week": today - timedelta(days=6), "month": today.replace(day=1)}[p]
        self.mv_end = today
        self.load_movement()

    def _mv_custom(self) -> None:
        try:
            s, e = date.fromisoformat(self.mv_from.get().strip()), date.fromisoformat(self.mv_to.get().strip())
        except ValueError:
            show_error(self, "รูปแบบวันที่ไม่ถูกต้อง ใช้ ปปปป-ดด-วว เช่น 2026-12-01")
            return
        self.mv_start, self.mv_end = min(s, e), max(s, e)
        self.load_movement()

    def load_movement(self) -> None:
        s, e = self.mv_start, self.mv_end
        self.mv_label.configure(text=f"ช่วงวันที่ {thai_date(s)} – {thai_date(e)} (กำลังโหลด...)")

        def done(rows: list[dict[str, Any]]) -> None:
            if not self.winfo_exists():
                return
            self.mv_rows = rows
            total_loss = sum((r["count_value"] for r in rows), Decimal(0))
            self.mv_label.configure(text=f"ช่วงวันที่ {thai_date(s)} – {thai_date(e)}   •   {len(rows)} รายการ   •   "
                                         f"มูลค่าส่วนต่างจากการตรวจนับ {money(total_loss)}")
            fill_tree(self.mv_tree, [
                (str(r["product_id"]), (r["name"], qty(r["opening"]), _blank0(r["receive"]),
                                        _blank0(r["sell"]), _blank0(r["use"]), _blank0(r["void"]),
                                        _blank0(r["adjust"]), _blank0(r["count"]), qty(r["closing"]),
                                        money(r["count_value"], False)),
                 ("minus",) if r["count"] < 0 else ())
                for r in rows])

        run_async(lambda: sc_model.movement_summary(s, e), done, lambda exc: show_error(self, exc))

    def export_movement(self) -> None:
        if not self.mv_rows:
            show_warning(self, "ไม่มีข้อมูลในช่วงนี้")
            return
        path = self._ask_save(f"stock_movement_{self.mv_start:%Y%m%d}_{self.mv_end:%Y%m%d}.xlsx")
        if not path:
            return
        headers = ["สินค้า", "หมวด", "ยกมา", "รับเข้า", "ขาย", "เบิกใช้", "คืนจากยกเลิกบิล", "ปรับยอด", "ตรวจนับ",
                   "คงเหลือ", "ต้นทุน/หน่วย", "มูลค่าส่วนต่างตรวจนับ"]
        rows = [[r["name"], r["category"], r["opening"], r["receive"], r["sell"], r["use"], r["void"], r["adjust"],
                 r["count"], r["closing"], r["cost"], r["count_value"]] for r in self.mv_rows]
        self._export(path, {"ความเคลื่อนไหว": (headers, rows)})

    # ================================================================ tab: รอบการนับ
    def _freq_tab(self, nb: tb.Notebook) -> tb.Frame:
        f = tb.Frame(nb, padding=C.PAD_S)
        bar = tb.Frame(f)
        bar.pack(fill="x", pady=(0, C.PAD_S))
        tb.Label(bar, text="เลือกสินค้า (กด Ctrl/Shift เลือกหลายรายการ) แล้วกดรอบการนับ:").pack(side="left")
        self.freq_buttons = []
        for code, label in C.COUNT_FREQUENCIES.items():
            b = tb.Button(bar, text=label, bootstyle="info-outline" if code != "none" else "dark-outline",
                          command=lambda c=code: self.set_freq(c))
            b.pack(side="left", padx=2)
            self.freq_buttons.append(b)
        self.freq_tree, tf = make_tree(f, [("name", "สินค้า", 220, "w"), ("cat", "หมวด", 120, "w"),
                                           ("freq", "รอบการนับ", 120, "center"), ("last", "นับล่าสุด", 180, "w"),
                                           ("due", "สถานะ", 140, "center")], height=14, selectmode="extended")
        tf.pack(fill="both", expand=True)
        self.freq_tree.tag_configure("due", foreground=C.COLOR_WARN)
        tb.Label(f, text="แสดงเฉพาะสินค้าที่เปิด \"ตัดสต็อกเมื่อขาย\" (ตั้งได้ที่หน้าจัดการเมนู)   •   "
                         "ทุกวัน = ของสด/เบเกอรี่, ทุก 7 วัน = วัตถุดิบหลัก, ทุกเดือน = ของแห้ง/บรรจุภัณฑ์",
                 font=FONTS.small, foreground=C.COLOR_MUTED).pack(anchor="w", pady=(C.PAD_S, 0))
        return f

    def refresh_freq(self) -> None:
        def work() -> tuple[list[Any], dict[int, datetime]]:
            return sc_model.tracked_products(), sc_model.last_counted()

        def done(res: tuple[list[Any], dict[int, datetime]]) -> None:
            if not self.winfo_exists():
                return
            prods, last = res
            today = date.today()
            sel = set(self.freq_tree.selection())
            rows = []
            for p in prods:
                lt = last.get(p.id)
                due = sc_model.is_due(p.count_frequency, lt, today)
                status = "⚠ ถึงรอบนับ" if due else ("ยังไม่ถึงรอบ" if p.count_frequency != "none" else "-")
                rows.append((str(p.id), (p.name, p.category_name, C.COUNT_FREQUENCIES[p.count_frequency],
                                         thai_datetime(lt) if lt else "ยังไม่เคยนับ", status),
                             ("due",) if due else ()))
            fill_tree(self.freq_tree, rows)
            if not rows:
                self.freq_tree.insert("", "end", iid="_empty", values=(
                    "ยังไม่มีสินค้าที่ตัดสต็อก — เปิดได้ที่หน้าจัดการเมนู", "", "", "", ""), tags=("muted",))
            for iid in sel:
                if self.freq_tree.exists(iid):
                    self.freq_tree.selection_add(iid)
            admin = self.app.user.is_admin
            for b in self.freq_buttons:
                b.configure(state="normal" if admin else "disabled")

        run_async(work, done, lambda exc: show_error(self, exc))

    def set_freq(self, code: str) -> None:
        ids = [int(i) for i in self.freq_tree.selection() if i != "_empty"]
        if not ids:
            show_warning(self, "เลือกสินค้าในตารางก่อน")
            return
        if try_run(self, sc_model.set_frequency, ids, code):
            self.app.set_message(f"⏱ ตั้งรอบนับ \"{C.COUNT_FREQUENCIES[code]}\" ให้ {len(ids)} รายการแล้ว")
            self.refresh_freq()
            self.app.refresh_alerts()

    # ================================================================ helpers
    def _ask_save(self, name: str) -> str:
        C.EXPORT_DIR.mkdir(parents=True, exist_ok=True)
        return filedialog.asksaveasfilename(parent=self, title="Export Excel", defaultextension=".xlsx",
                                            initialdir=str(C.EXPORT_DIR), initialfile=name,
                                            filetypes=[("Excel", "*.xlsx")])

    def _export(self, path: str, sheets: dict[str, tuple[list[str], list[list[Any]]]]) -> None:
        if try_run(self, excel_io.export_table, Path(path), sheets):
            show_success(self, f"Export แล้ว\n{path}")
            try:
                os.startfile(path)  # type: ignore[attr-defined]
            except OSError:
                pass


class NewCountDialog(ModalDialog):
    def __init__(self, parent: tk.Misc) -> None:
        super().__init__(parent, "เริ่มตรวจนับสต็อก", padding=C.PAD_L)
        tb.Label(self.body, text="เลือกรอบที่จะนับ", font=FONTS.large).pack(anchor="w", pady=(0, C.PAD_S))
        self.period = tk.StringVar(value="due")
        counts = guard(self, self._counts) or {}
        first = None
        for code, label in C.COUNT_PERIODS.items():
            n = counts.get(code, 0)
            rb = tb.Radiobutton(self.body, text=f"{label}  —  {n} รายการ", value=code, variable=self.period)
            rb.pack(anchor="w", pady=3)
            first = first or rb
        tb.Label(self.body, text="หมายเหตุ (ไม่บังคับ)").pack(anchor="w", pady=(C.PAD_M, 0))
        self.note = tk.StringVar()
        tb.Entry(self.body, textvariable=self.note, width=40).pack(fill="x")
        bar = tb.Frame(self.body)
        bar.pack(fill="x", pady=(C.PAD_M, 0))
        tb.Button(bar, text="ยกเลิก (Esc)", bootstyle="light", command=self.cancel).pack(side="right")
        tb.Button(bar, text="เริ่มนับ (Enter)", bootstyle="success", command=self.submit).pack(side="right",
                                                                                            padx=C.PAD_S)
        self.bind("<Return>", lambda e: self.submit())
        if first:
            self.after(50, first.focus_set)

    @staticmethod
    def _counts() -> dict[str, int]:
        tracked = sc_model.tracked_products()
        out = {"due": len(sc_model.due_products()), "all": len(tracked)}
        for f in sc_model.FREQ_DAYS:
            out[f] = sum(1 for p in tracked if p.count_frequency == f)
        return out

    def submit(self) -> None:
        self.ok((self.period.get(), self.note.get().strip()))
