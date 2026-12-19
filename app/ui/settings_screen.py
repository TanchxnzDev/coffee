"""หน้าตั้งค่า: ข้อมูลร้าน/ใบเสร็จ, ฐานข้อมูล, เสียง, สำรอง-กู้คืนข้อมูล, ผู้ใช้และสิทธิ์"""
from __future__ import annotations

import os
import tkinter as tk
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from tkinter import filedialog
from typing import TYPE_CHECKING, Any

import ttkbootstrap as tb
from PIL import ImageTk

from app import constants as C
from app.errors import AppError, ValidationError
from app.models import setting
from app.models import user as user_model
from app.models.user import User
from app.services import promptpay
from app.services.sound import player as sound
from app.ui.common import (BaseScreen, ModalDialog, ScrollFrame, ask_text, ask_yes_no, fill_tree, guard, make_tree,
                           run_async, show_error, show_success, show_warning, try_run)
from app.ui.db_settings_dialog import DbSettingsDialog
from app.ui.theme import FONTS
from app.utils import backup, receipt
from app.utils.formatting import set_currency, thai_datetime

if TYPE_CHECKING:
    from app.ui.main_window import MainWindow


def _row(parent: tk.Misc, r: int, label: str, widget: tk.Widget, hint: str = "") -> None:
    tb.Label(parent, text=label).grid(row=r, column=0, sticky="w", pady=2, padx=(0, C.PAD_M))
    widget.grid(row=r, column=1, sticky="ew", pady=2)
    if hint:
        tb.Label(parent, text=hint, font=FONTS.small, foreground=C.COLOR_MUTED).grid(row=r, column=2, sticky="w",
                                                                                   padx=C.PAD_S)


class SettingsScreen(BaseScreen):
    title_text = "ตั้งค่า"
    admin_only = True

    def __init__(self, master: tk.Misc, app: "MainWindow") -> None:
        super().__init__(master, app)
        self.cfg = app.cfg
        nb = tb.Notebook(self.content)
        nb.pack(fill="both", expand=True)
        self.nb = nb
        nb.add(self._shop_tab(nb), text="🏪 ข้อมูลร้าน / ใบเสร็จ")
        nb.add(self._db_tab(nb), text="🗄 ฐานข้อมูล")
        nb.add(self._sound_tab(nb), text="🔊 เสียง")
        nb.add(self._backup_tab(nb), text="💾 สำรองข้อมูล")
        nb.add(self._users_tab(nb), text="👥 ผู้ใช้และสิทธิ์")
        nb.add(self._display_tab(nb), text="🖥 จอลูกค้า")

    def on_show(self) -> None:
        self.refresh_backups()
        self.refresh_users()

    # =========================================================== shop
    def _scroll_tab(self, nb: tb.Notebook) -> tuple[tb.Frame, tb.Frame, tb.Frame]:
        """แท็บที่เนื้อหาเลื่อนได้ (จอเตี้ย/DPI 125%) + แถบปุ่มด้านล่างที่เห็นเสมอ คืน (outer, inner, bar)"""
        outer = tb.Frame(nb, padding=(C.PAD_L, C.PAD_M))
        bar = tb.Frame(outer)
        bar.pack(side="bottom", fill="x", pady=(C.PAD_S, 0))
        scroll = ScrollFrame(outer)
        scroll.pack(fill="both", expand=True)
        return outer, scroll.inner, bar

    def _shop_tab(self, nb: tb.Notebook) -> tb.Frame:
        outer, f, bottom = self._scroll_tab(nb)
        f.columnconfigure(1, weight=1)
        s, a = self.cfg.shop, self.cfg.app
        self.shop_vars: dict[str, tk.Variable] = {
            "name": tk.StringVar(value=s.name), "address": tk.StringVar(value=s.address),
            "phone": tk.StringVar(value=s.phone), "tax_id": tk.StringVar(value=s.tax_id),
            "currency": tk.StringVar(value=s.currency), "vat_enabled": tk.BooleanVar(value=s.vat_enabled),
            "vat_rate": tk.StringVar(value=f"{s.vat_rate:g}"), "receipt_footer": tk.StringVar(value=s.receipt_footer),
            "print_receipt": tk.BooleanVar(value=a.print_receipt),
            "receipt_width": tk.StringVar(value=str(a.receipt_width)),
            "promptpay_id": tk.StringVar(value=s.promptpay_id),
            "promptpay_name": tk.StringVar(value=s.promptpay_name),
            "legal_name": tk.StringVar(value=s.legal_name), "branch": tk.StringVar(value=s.branch),
            "paper_mm": tk.StringVar(value=f"{receipt.paper_mm(a)} mm"), "pos_reg_no": tk.StringVar(value=a.pos_reg_no),
        }
        v = self.shop_vars
        _row(f, 0, "ชื่อร้าน", tb.Entry(f, textvariable=v["name"]))  # type: ignore[arg-type]
        _row(f, 1, "ชื่อผู้ประกอบการ", tb.Entry(f, textvariable=v["legal_name"]),  # type: ignore[arg-type]
             "ตาม ภ.พ.20 เช่น บริษัท … จำกัด (ว่าง = ใช้ชื่อร้าน)")
        _row(f, 2, "สำนักงานใหญ่/สาขา", tb.Combobox(f, textvariable=v["branch"],
                                                   values=["สำนักงานใหญ่", "สาขาที่ 00001"]))
        _row(f, 3, "ที่อยู่", tb.Entry(f, textvariable=v["address"]))  # type: ignore[arg-type]
        _row(f, 4, "เบอร์โทร", tb.Entry(f, textvariable=v["phone"]))  # type: ignore[arg-type]
        _row(f, 5, "เลขผู้เสียภาษี", tb.Entry(f, textvariable=v["tax_id"]),  # type: ignore[arg-type]
             "13 หลัก + เปิด VAT = ออกใบกำกับภาษีได้")
        _row(f, 6, "สัญลักษณ์เงิน", tb.Entry(f, textvariable=v["currency"], width=6))  # type: ignore[arg-type]
        logo = tb.Frame(f)
        self.logo_label = tb.Label(logo, text="")
        self.logo_label.pack(side="left")
        tb.Button(logo, text="เลือกรูป…", bootstyle="info-outline", command=self.pick_logo).pack(
            side="left", padx=C.PAD_S)
        tb.Button(logo, text="ลบ", bootstyle="light", command=lambda: self.pick_logo(clear=True)).pack(side="left")
        _row(f, 13, "โลโก้", logo, "ใช้ทั้งใบเสร็จและใบกำกับภาษี (ทุกเครื่อง)")
        _row(f, 14, "เลขเครื่อง POS", tb.Entry(f, textvariable=v["pos_reg_no"], width=22),  # type: ignore[arg-type]
             "ที่สรรพากรอนุมัติ (ของเครื่องนี้) — พิมพ์ในใบกำกับภาษีอย่างย่อ")
        self._render_logo()
        vat = tb.Frame(f)
        tb.Checkbutton(vat, text="ราคารวม VAT แล้ว (แสดงในใบเสร็จ)", variable=v["vat_enabled"],
                       bootstyle="round-toggle").pack(side="left")
        tb.Entry(vat, textvariable=v["vat_rate"], width=5).pack(side="left", padx=C.PAD_S)  # type: ignore[arg-type]
        tb.Label(vat, text="%").pack(side="left")
        _row(f, 7, "ภาษีมูลค่าเพิ่ม", vat)
        _row(f, 8, "ข้อความท้ายใบเสร็จ", tb.Entry(f, textvariable=v["receipt_footer"]))  # type: ignore[arg-type]
        _row(f, 9, "กระดาษใบเสร็จ", tb.Combobox(f, textvariable=v["paper_mm"], values=["80 mm", "58 mm"],
                                                state="readonly", width=8), "เครื่องพิมพ์ใบเสร็จของเครื่องนี้")
        _row(f, 10, "พิมพ์อัตโนมัติ", tb.Checkbutton(f, text="พิมพ์ใบเสร็จทุกครั้งหลังชำระเงิน",
                                                    variable=v["print_receipt"], bootstyle="round-toggle"))
        pp = tb.Frame(f)
        tb.Entry(pp, textvariable=v["promptpay_id"], width=18).pack(side="left")  # type: ignore[arg-type]
        tb.Button(pp, text="ทดสอบ QR 1 บาท", bootstyle="info-outline", command=self.test_qr).pack(
            side="left", padx=C.PAD_S)
        _row(f, 11, "พร้อมเพย์", pp, "เบอร์มือถือ / เลขบัตร ปชช. / นิติบุคคล / e-Wallet")
        _row(f, 12, "ชื่อบัญชีพร้อมเพย์", tb.Entry(f, textvariable=v["promptpay_name"]),  # type: ignore[arg-type]
             "แสดงให้ลูกค้าตรวจก่อนโอน")
        tb.Button(bottom, text="💾 บันทึก", bootstyle="success", command=self.save_shop).pack(side="left")
        return outer

    def test_qr(self) -> None:
        pid = str(self.shop_vars["promptpay_id"].get()).strip()
        try:
            data = promptpay.payload(pid, Decimal("1.00"))
        except ValidationError as exc:
            show_error(self, exc)
            return
        dlg = ModalDialog(self, "ทดสอบ QR พร้อมเพย์ 1 บาท", padding=C.PAD_L)
        photo = ImageTk.PhotoImage(promptpay.qr_image(data, 300))
        lbl = tb.Label(dlg.body, image=photo)
        lbl.image = photo  # type: ignore[attr-defined]
        lbl.pack()
        name = str(self.shop_vars["promptpay_name"].get()).strip() or self.cfg.shop.name
        tb.Label(dlg.body, text=f"{name}\nพร้อมเพย์ {promptpay.mask_id(pid)} • ยอด ฿1.00\n"
                                "สแกนด้วยแอปธนาคาร ต้องขึ้นชื่อบัญชีและยอด 1 บาทถูกต้อง",
                 font=FONTS.body, justify="center").pack(pady=C.PAD_S)
        tb.Button(dlg.body, text="ปิด (Esc)", bootstyle="light", command=dlg.cancel).pack()
        dlg.show()

    def _render_logo(self) -> None:
        from app.models import shop_info

        img = None
        try:
            img = shop_info.logo_image()
        except Exception:
            log.warning("logo load failed", exc_info=True)
        if img is None:
            self.logo_label.configure(image="", text="(ยังไม่มี)")
            return
        img.thumbnail((120, 48))
        self._logo_photo = ImageTk.PhotoImage(img)
        self.logo_label.configure(image=self._logo_photo, text="")

    def pick_logo(self, clear: bool = False) -> None:
        from tkinter import filedialog

        from app.models import shop_info

        path = None
        if not clear:
            path = filedialog.askopenfilename(parent=self, title="เลือกรูปโลโก้",
                                              filetypes=[("รูปภาพ", "*.png *.jpg *.jpeg *.bmp *.gif"), ("ทั้งหมด", "*.*")])
            if not path:
                return
        if try_run(self, shop_info.set_logo, path):
            setting.audit(None, "setting_changed", {"entity": "shop", "logo": "removed" if clear else "changed"})
            self._render_logo()

    def save_shop(self) -> None:
        v = self.shop_vars
        try:
            if not str(v["name"].get()).strip():
                raise ValidationError("กรุณาใส่ชื่อร้าน")
            vat_rate = float(str(v["vat_rate"].get()) or 0)
            paper = 58 if str(v["paper_mm"].get()).startswith("58") else 80
            tax_digits = "".join(c for c in str(v["tax_id"].get()) if c.isdigit())
            if tax_digits and len(tax_digits) != 13:
                raise ValidationError("เลขประจำตัวผู้เสียภาษีต้องมี 13 หลัก")
            pid = str(v["promptpay_id"].get()).strip()
            if pid:
                promptpay.normalize_id(pid)
        except ValueError:
            show_error(self, "อัตรา VAT ต้องเป็นตัวเลข")
            return
        except ValidationError as exc:
            show_error(self, exc)
            return
        s, a = self.cfg.shop, self.cfg.app
        audit_fields = ("name", "legal_name", "branch", "address", "phone", "tax_id", "currency", "vat_enabled",
                        "vat_rate", "promptpay_id", "promptpay_name")
        before = {k: getattr(s, k) for k in audit_fields}
        s.name, s.address = str(v["name"].get()).strip(), str(v["address"].get()).strip()
        s.phone, s.tax_id = str(v["phone"].get()).strip(), str(v["tax_id"].get()).strip()
        s.currency = str(v["currency"].get()).strip() or "฿"
        s.vat_enabled, s.vat_rate = bool(v["vat_enabled"].get()), vat_rate
        s.receipt_footer = str(v["receipt_footer"].get())
        a.print_receipt, a.paper_mm = bool(v["print_receipt"].get()), paper
        a.receipt_width = 42 if paper == 80 else 32           # เผื่อเครื่องที่ยังเป็นเวอร์ชันเก่า
        a.pos_reg_no = str(v["pos_reg_no"].get()).strip()
        s.legal_name = str(v["legal_name"].get()).strip()
        from app.models.tax_invoice import normalize_branch
        s.branch = normalize_branch(str(v["branch"].get()))
        v["branch"].set(s.branch)
        s.promptpay_id, s.promptpay_name = pid, str(v["promptpay_name"].get()).strip()
        from app.models import shop_info

        if try_run(self, self.cfg.save) and try_run(self, shop_info.save, s):   # DB = ทุกเครื่องใช้ข้อมูลเดียวกัน
            setting.audit_change("setting_changed", "shop", "shop", before, {k: getattr(s, k) for k in audit_fields})
            set_currency(s.currency)
            show_success(self, "บันทึกข้อมูลร้านแล้ว\n(ชื่อร้านบนแถบด้านบนจะเปลี่ยนเมื่อเข้าสู่ระบบใหม่)")

    # =========================================================== db
    def _db_tab(self, nb: tb.Notebook) -> tb.Frame:
        outer, f, _bar = self._scroll_tab(nb)
        self.db_info = tb.Label(f, text="", font=FONTS.body, justify="left")
        self.db_info.pack(anchor="w")
        self._render_db_info()
        tb.Button(f, text="แก้ไขการเชื่อมต่อ", bootstyle="primary", command=self.edit_db).pack(anchor="w",
                                                                                            pady=C.PAD_M)
        tb.Label(f, text="หลังแก้ไขการเชื่อมต่อ ต้องปิดแล้วเปิดโปรแกรมใหม่\n"
                         "รหัสผ่านฐานข้อมูลเก็บใน Windows Credential Manager (ไม่อยู่ใน config.ini)",
                 font=FONTS.small, foreground=C.COLOR_MUTED, justify="left").pack(anchor="w")

        from app import station

        st = tb.Labelframe(f, text="เครื่องนี้ (จุดขาย)", padding=C.PAD_S)
        st.pack(fill="x", pady=(C.PAD_L, 0))
        self.station_name = tk.StringVar(value=station.current_name())
        tb.Label(st, text="ชื่อเครื่อง").pack(side="left")
        tb.Entry(st, textvariable=self.station_name, width=24).pack(side="left", padx=C.PAD_S)
        tb.Button(st, text="บันทึก", bootstyle="success-outline", command=self.save_station).pack(side="left")
        tb.Label(st, text=f"รหัสเครื่อง {self.cfg.app.device_id[:8] or '-'}… • แสดงในบิล/บันทึกการใช้งาน เมื่อใช้หลายเครื่อง",
                 font=FONTS.small, foreground=C.COLOR_MUTED).pack(side="left", padx=C.PAD_M)

        up = tb.Labelframe(f, text="อัปเดตโปรแกรมผ่านโฟลเดอร์แชร์ในร้าน", padding=C.PAD_S)
        up.pack(fill="x", pady=(C.PAD_M, 0))
        self.update_dir = tk.StringVar(value=self.cfg.app.update_dir)
        row = tb.Frame(up)
        row.pack(fill="x")
        tb.Entry(row, textvariable=self.update_dir).pack(side="left", fill="x", expand=True)
        tb.Button(row, text="เลือก...", bootstyle="dark-outline",
                  command=lambda: self._browse_dir(self.update_dir)).pack(side="left", padx=4)
        tb.Button(row, text="บันทึก", bootstyle="success-outline", command=self.save_update_dir).pack(side="left")
        tb.Label(up, text="วาง latest.json + ตัวติดตั้งเวอร์ชันใหม่ในโฟลเดอร์นี้ (เช่น \\\\POS-SERVER\\CoffeePOS-Update) "
                          "ทุกเครื่องจะถามให้อัปเดตตอนเปิดโปรแกรม — ว่าง = ไม่เช็ก",
                 font=FONTS.small, foreground=C.COLOR_MUTED, wraplength=900, justify="left").pack(anchor="w")
        return outer

    def save_station(self) -> None:
        from app import station

        if try_run(self, station.rename, self.station_name.get()):
            self.app.set_message("🖳 บันทึกชื่อเครื่องแล้ว (แสดงที่แถบล่างเมื่อเข้าสู่ระบบใหม่)")

    def save_update_dir(self) -> None:
        self.cfg.app.update_dir = self.update_dir.get().strip()
        if try_run(self, self.cfg.save):
            self.app.set_message("💾 บันทึกโฟลเดอร์อัปเดตแล้ว — ตรวจได้ที่ ช่วยเหลือ → ตรวจหาอัปเดต")

    def _render_db_info(self) -> None:
        d = self.cfg.database
        self.db_info.configure(text=f"เครื่อง: {d.host}:{d.port}\nฐานข้อมูล: {d.name}\nผู้ใช้: {d.user}\n"
                                    f"ไฟล์ตั้งค่า: {self.cfg.path}")

    def edit_db(self) -> None:
        if DbSettingsDialog(self, self.cfg).show():
            self._render_db_info()
            show_success(self, "บันทึกแล้ว กรุณาปิดและเปิดโปรแกรมใหม่เพื่อใช้การเชื่อมต่อใหม่")

    # =========================================================== sound
    def _sound_tab(self, nb: tb.Notebook) -> tb.Frame:
        f = tb.Frame(nb, padding=C.PAD_L)
        self.sound_on = tk.BooleanVar(value=self.cfg.app.sound_enabled)
        self.volume = tk.IntVar(value=self.cfg.app.sound_volume)
        tb.Checkbutton(f, text="เปิดเสียง", variable=self.sound_on, bootstyle="round-toggle",
                       command=self.save_sound).pack(anchor="w")
        row = tb.Frame(f)
        row.pack(anchor="w", pady=C.PAD_M)
        tb.Label(row, text="ระดับเสียง").pack(side="left")
        tb.Scale(row, from_=0, to=100, variable=self.volume, length=300,
                 command=lambda _v: self.vol_label.configure(text=f"{self.volume.get()}%")).pack(side="left",
                                                                                              padx=C.PAD_S)
        self.vol_label = tb.Label(row, text=f"{self.volume.get()}%", width=5)
        self.vol_label.pack(side="left")
        tb.Button(row, text="บันทึก", bootstyle="success-outline", command=self.save_sound).pack(side="left")
        test = tb.Labelframe(f, text="ทดสอบเสียง", padding=C.PAD_S)
        test.pack(anchor="w", pady=C.PAD_S)
        for text, name in (("สแกนสำเร็จ", "scan_ok"), ("ผิดพลาด", "scan_error"), ("สินค้าซ้ำ", "scan_dup"),
                           ("ชำระเงินสำเร็จ", "payment_ok")):
            tb.Button(test, text=text, bootstyle="info-outline",
                      command=lambda n=name: (self.save_sound(quiet=True), sound.play(n))).pack(side="left", padx=4)
        return f

    def save_sound(self, quiet: bool = False) -> None:
        self.cfg.app.sound_enabled = self.sound_on.get()
        self.cfg.app.sound_volume = int(self.volume.get())
        sound.configure(self.cfg.app.sound_enabled, self.cfg.app.sound_volume)
        if try_run(self, self.cfg.save) and not quiet:
            self.app.set_message("🔊 บันทึกการตั้งค่าเสียงแล้ว")

    # =========================================================== backup
    def _backup_tab(self, nb: tb.Notebook) -> tb.Frame:
        f = tb.Frame(nb, padding=C.PAD_L)
        f.columnconfigure(1, weight=1)
        b = self.cfg.backup
        self.bk_auto = tk.BooleanVar(value=b.auto_backup)
        self.bk_dir = tk.StringVar(value=str(self.cfg.backup_dir))
        self.bk_keep = tk.StringVar(value=str(b.keep_files))
        self.bk_dump = tk.StringVar(value=b.mysqldump_path)
        _row(f, 0, "อัตโนมัติ", tb.Checkbutton(f, text="สำรองข้อมูลตอนปิดร้าน (วันละครั้ง)", variable=self.bk_auto,
                                               bootstyle="round-toggle"))
        dir_row = tb.Frame(f)
        tb.Entry(dir_row, textvariable=self.bk_dir).pack(side="left", fill="x", expand=True)
        tb.Button(dir_row, text="เลือก...", bootstyle="dark-outline",
                  command=lambda: self._browse_dir(self.bk_dir)).pack(side="left", padx=4)
        _row(f, 1, "โฟลเดอร์เก็บไฟล์", dir_row)
        _row(f, 2, "เก็บไฟล์ล่าสุด", tb.Entry(f, textvariable=self.bk_keep, width=6), "ไฟล์ (เก่ากว่านี้ลบอัตโนมัติ)")
        dump_row = tb.Frame(f)
        tb.Entry(dump_row, textvariable=self.bk_dump).pack(side="left", fill="x", expand=True)
        tb.Button(dump_row, text="เลือก...", bootstyle="dark-outline", command=self._browse_dump).pack(
            side="left", padx=4)
        _row(f, 3, "mysqldump.exe", dump_row, "ว่าง = หาเองอัตโนมัติ (XAMPP)")
        self.bk_status = tb.Label(f, text="", font=FONTS.body)
        self.bk_status.grid(row=4, column=0, columnspan=3, sticky="w", pady=(C.PAD_S, 0))

        bar = tb.Frame(f)
        bar.grid(row=5, column=0, columnspan=3, sticky="ew", pady=C.PAD_S)
        self.bk_buttons = [
            tb.Button(bar, text="💾 บันทึกการตั้งค่า", bootstyle="success-outline", command=self.save_backup_cfg),
            tb.Button(bar, text="📀 สำรองข้อมูลตอนนี้", bootstyle="success", command=self.backup_now),
            tb.Button(bar, text="🧪 ทดสอบกู้คืน (ไม่กระทบข้อมูลจริง)", bootstyle="info", command=self.verify),
            tb.Button(bar, text="♻ กู้คืนข้อมูลจากไฟล์ที่เลือก", bootstyle="danger-outline", command=self.restore),
            tb.Button(bar, text="📂 เปิดโฟลเดอร์", bootstyle="dark-outline", command=self.open_dir),
        ]
        for btn in self.bk_buttons:
            btn.pack(side="left", padx=(0, C.PAD_S))
        self.bk_tree, tf = make_tree(f, [("file", "ไฟล์สำรอง", 420, "w"), ("time", "เวลา", 180, "w"),
                                         ("size", "ขนาด", 100, "e")], height=8)
        tf.grid(row=6, column=0, columnspan=3, sticky="nsew")
        f.rowconfigure(6, weight=1)
        return f

    def _browse_dir(self, var: tk.StringVar) -> None:
        d = filedialog.askdirectory(parent=self, initialdir=var.get() or str(C.APP_DIR))
        if d:
            var.set(d)

    def _browse_dump(self) -> None:
        p = filedialog.askopenfilename(parent=self, title="เลือก mysqldump.exe", filetypes=[("mysqldump", "*.exe")])
        if p:
            self.bk_dump.set(p)

    def save_backup_cfg(self) -> bool:
        try:
            keep = int(self.bk_keep.get())
            if keep < 1:
                raise ValueError
        except ValueError:
            show_error(self, "จำนวนไฟล์ที่เก็บต้องเป็นตัวเลขตั้งแต่ 1 ขึ้นไป")
            return False
        b = self.cfg.backup
        b.auto_backup, b.keep_files = self.bk_auto.get(), keep
        b.backup_dir = "" if Path(self.bk_dir.get()) == C.BACKUP_DIR_DEFAULT else self.bk_dir.get().strip()
        b.mysqldump_path = self.bk_dump.get().strip()
        ok = try_run(self, self.cfg.save)
        if ok:
            self.refresh_backups()
        return ok

    def refresh_backups(self) -> None:
        files = backup.list_backups(self.cfg)
        fill_tree(self.bk_tree, [(str(p), (p.name, thai_datetime(datetime.fromtimestamp(p.stat().st_mtime)),
                                           f"{p.stat().st_size / 1024:,.0f} KB"), ()) for p in files])
        last = guard(self, setting.get, "last_backup_at")
        try:
            tool = str(backup.find_tool("mysqldump", self.cfg.backup.mysqldump_path))
        except AppError:
            tool = "❌ ไม่พบ mysqldump — กรุณาเลือกไฟล์"
        self.bk_status.configure(text=f"สำรองล่าสุด: {last or 'ยังไม่เคย'}   •   ใช้โปรแกรม: {tool}")

    def _busy(self, busy: bool, text: str = "") -> None:
        for b in self.bk_buttons:
            b.configure(state="disabled" if busy else "normal")
        if text:
            self.bk_status.configure(text=text)
        self.winfo_toplevel().configure(cursor="watch" if busy else "")

    def backup_now(self) -> None:
        if not self.save_backup_cfg():
            return
        self._busy(True, "⏳ กำลังสำรองข้อมูล...")

        def done(path: Path) -> None:
            guard(self, setting.set, "last_backup_at", datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
            self._busy(False)
            self.refresh_backups()
            show_success(self, f"สำรองข้อมูลแล้ว\n{path}")

        def fail(exc: BaseException) -> None:
            self._busy(False)
            self.refresh_backups()
            show_error(self, exc)

        run_async(lambda: backup.backup_now(self.cfg, "manual"), done, fail)

    def _selected_backup(self) -> Path | None:
        sel = self.bk_tree.selection()
        if not sel:
            show_warning(self, "เลือกไฟล์สำรองในตารางก่อน")
            return None
        return Path(sel[0])

    def verify(self) -> None:
        path = self._selected_backup()
        if not path:
            return
        self._busy(True, f"⏳ กำลังทดสอบกู้คืน {path.name} ลงฐานข้อมูลชั่วคราว...")

        def work() -> tuple[dict[str, int], dict[str, int]]:
            return backup.verify_backup(self.cfg, path), backup.current_counts(self.cfg)

        def done(res: tuple[dict[str, int], dict[str, int]]) -> None:
            restored, current = res
            self._busy(False)
            self.refresh_backups()
            lines = [f"{t}: {restored[t]:,} แถว (ปัจจุบัน {current.get(t, 0):,})" for t in backup.TABLES]
            show_success(self, "✅ ไฟล์นี้กู้คืนได้จริง\n\n" + "\n".join(lines), "ผลทดสอบกู้คืน")

        def fail(exc: BaseException) -> None:
            self._busy(False)
            self.refresh_backups()
            show_error(self, exc, "ทดสอบกู้คืนไม่ผ่าน")

        run_async(work, done, fail)

    def restore(self) -> None:
        path = self._selected_backup()
        if not path:
            return
        if not ask_yes_no(self, f"กู้คืนข้อมูลจาก\n{path.name}\n\nข้อมูลปัจจุบันทั้งหมดจะถูกแทนที่ด้วยข้อมูลในไฟล์นี้\n"
                                "(ระบบจะสำรองข้อมูลปัจจุบันไว้ให้ก่อน 1 ชุด)", yes="กู้คืน", no="ยกเลิก", danger=True):
            return
        if ask_text(self, "ยืนยันการกู้คืน", "พิมพ์คำว่า  กู้คืน  เพื่อยืนยัน") != "กู้คืน":
            return
        self._busy(True, "⏳ กำลังสำรองข้อมูลปัจจุบันและกู้คืน...")

        def work() -> None:
            backup.backup_now(self.cfg, "before_restore")
            backup.restore(self.cfg, path)

        def done(_: Any) -> None:
            self._busy(False)
            setting.audit(self.app.user.id, "restore", {"file": path.name})
            show_success(self, "กู้คืนข้อมูลแล้ว ระบบจะออกจากระบบเพื่อโหลดข้อมูลใหม่")
            self.app.on_logout()

        def fail(exc: BaseException) -> None:
            self._busy(False)
            self.refresh_backups()
            show_error(self, exc)

        run_async(work, done, fail)

    def open_dir(self) -> None:
        d = self.cfg.backup_dir
        d.mkdir(parents=True, exist_ok=True)
        os.startfile(str(d))  # type: ignore[attr-defined]

    # =========================================================== customer display
    def _display_tab(self, nb: tb.Notebook) -> tb.Frame:
        f = tb.Frame(nb, padding=C.PAD_L)
        f.columnconfigure(1, weight=1)
        d = self.cfg.display
        self.dsp_enabled = tk.BooleanVar(value=d.enabled)
        self.dsp_welcome = tk.StringVar(value=d.welcome_text)
        self.dsp_thanks = tk.StringVar(value=str(d.thanks_seconds))
        self.dsp_monitor = tk.StringVar()
        self.cb_monitor = tb.Combobox(f, textvariable=self.dsp_monitor, state="readonly", width=34)
        _row(f, 0, "เปิดอัตโนมัติ", tb.Checkbutton(f, text="เปิดจอลูกค้าทุกครั้งหลังเข้าสู่ระบบ",
                                                   variable=self.dsp_enabled, bootstyle="round-toggle"))
        _row(f, 1, "แสดงบนจอ", self.cb_monitor, "ไม่มีจอที่ 2 = เปิดเป็นหน้าต่าง")
        _row(f, 2, "ข้อความต้อนรับ", tb.Entry(f, textvariable=self.dsp_welcome))
        _row(f, 3, "แสดง \"ขอบคุณ\" (วินาที)", tb.Entry(f, textvariable=self.dsp_thanks, width=6))
        bar = tb.Frame(f)
        bar.grid(row=4, column=1, sticky="w", pady=C.PAD_M)
        tb.Button(bar, text="💾 บันทึก", bootstyle="success", command=self.save_display).pack(side="left")
        tb.Button(bar, text="🖥 เปิด/ปิดจอลูกค้าตอนนี้ (F11)", bootstyle="info-outline",
                  command=self.app.toggle_customer_display).pack(side="left", padx=C.PAD_S)
        tb.Button(bar, text="🔄 ค้นหาจอใหม่", bootstyle="dark-outline", command=self._load_monitors).pack(
            side="left")
        tb.Label(f, text="จอลูกค้าแสดง: รอลูกค้า → รายการที่สั่ง → ยอดชำระ/QR พร้อมเพย์ → ขอบคุณ\n"
                         "ต่อจอที่ 2 แล้วตั้ง Windows เป็นโหมด \"ขยาย (Extend)\" (กด Win+P)",
                 font=FONTS.small, foreground=C.COLOR_MUTED, justify="left").grid(row=5, column=0, columnspan=3,
                                                                                sticky="w")
        self._load_monitors()
        return f

    def _load_monitors(self) -> None:
        from app.utils.monitors import list_monitors

        self.monitors = list_monitors()
        labels = ["อัตโนมัติ (จอที่ไม่ใช่จอหลัก)"] + [m.label for m in self.monitors]
        self.cb_monitor.configure(values=labels)
        idx = self.cfg.display.monitor
        self.dsp_monitor.set(labels[idx + 1] if 0 <= idx < len(self.monitors) else labels[0])

    def save_display(self) -> None:
        try:
            secs = int(self.dsp_thanks.get())
            if not 1 <= secs <= 60:
                raise ValueError
        except ValueError:
            show_error(self, "เวลาแสดง \"ขอบคุณ\" ต้องเป็นตัวเลข 1-60 วินาที")
            return
        d = self.cfg.display
        labels = [m.label for m in self.monitors]
        d.monitor = labels.index(self.dsp_monitor.get()) if self.dsp_monitor.get() in labels else -1
        d.enabled, d.welcome_text, d.thanks_seconds = self.dsp_enabled.get(), self.dsp_welcome.get().strip(), secs
        if try_run(self, self.cfg.save):
            if self.app.customer_display is not None:  # เปิดใหม่ให้ค่าใหม่มีผล
                self.app.close_customer_display()
                self.app.open_customer_display()
            self.app.set_message("🖥 บันทึกการตั้งค่าจอลูกค้าแล้ว")

    # =========================================================== users
    def _users_tab(self, nb: tb.Notebook) -> tb.Frame:
        f = tb.Frame(nb, padding=C.PAD_L)
        bottom_row = tb.Frame(f)                       # ล็อกจอ + นโยบายสิทธิ์ อยู่แถวล่าง (จอ 1366x768 ใส่พอ)
        bottom_row.pack(side="bottom", fill="x", pady=(C.PAD_S, 0))
        self.user_tree, tf = make_tree(f, [("username", "ชื่อผู้ใช้", 160, "w"), ("name", "ชื่อ-สกุล", 220, "w"),
                                           ("role", "สิทธิ์", 120, "center"), ("active", "สถานะ", 100, "center")],
                                       height=6)
        tf.pack(side="left", fill="both", expand=True)
        side = tb.Frame(f)
        side.pack(side="left", fill="y", padx=(C.PAD_M, 0))
        for text, style, cmd in (("➕ เพิ่มผู้ใช้", "success", self.add_user),
                                 ("✏ แก้ไข", "info-outline", self.edit_user),
                                 ("🔑 ตั้งรหัสผ่านใหม่", "warning-outline", self.reset_password),
                                 ("🔒 เปลี่ยนรหัสผ่านของฉัน", "dark-outline", self.change_my_password)):
            tb.Button(side, text=text, bootstyle=style, command=cmd, width=22).pack(fill="x", pady=3)
        tb.Label(side, text="ผู้ดูแล: ใช้ได้ทุกหน้า\nพนักงาน: ขาย + สต็อก", font=FONTS.small,
                 foreground=C.COLOR_MUTED, justify="left").pack(anchor="w", pady=C.PAD_M)
        lock = tb.Labelframe(bottom_row, text="ล็อกหน้าจออัตโนมัติ", padding=C.PAD_S)
        lock.pack(side="left", fill="y")
        self.lock_minutes = tk.StringVar(value=str(self.cfg.app.auto_lock_minutes))
        row = tb.Frame(lock)
        row.pack(fill="x")
        tb.Entry(row, textvariable=self.lock_minutes, width=5).pack(side="left")
        tb.Label(row, text="นาที (0 = ปิด)").pack(side="left", padx=4)
        tb.Button(row, text="บันทึก", bootstyle="success-outline", command=self.save_lock).pack(side="left", padx=4)
        tb.Label(lock, text="ล็อกเองได้ที่ ไฟล์ → ล็อกหน้าจอ (Ctrl+L)", font=FONTS.small,
                 foreground=C.COLOR_MUTED).pack(anchor="w")
        pol = tb.Labelframe(bottom_row, text="นโยบายสิทธิ์", padding=C.PAD_S)
        pol.pack(side="left", fill="y", padx=(C.PAD_M, 0))
        from app.models import stock as stock_model

        self.staff_adjust = tk.BooleanVar(value=bool(guard(self, stock_model.staff_can_adjust)))
        tb.Checkbutton(pol, text="พนักงานปรับยอดสต็อก / ยืนยันใบตรวจนับได้", variable=self.staff_adjust,
                       bootstyle="round-toggle", command=self.save_staff_adjust).pack(anchor="w")
        self.user_tree.bind("<Double-1>", lambda e: self.edit_user())
        self.users: list[User] = []
        return f

    def save_staff_adjust(self) -> None:
        from app.models import stock as stock_model

        value = "1" if self.staff_adjust.get() else "0"
        old = stock_model.staff_can_adjust()
        if try_run(self, setting.set, stock_model.STAFF_ADJUST_KEY, value):
            setting.audit_change("setting_changed", "policy", stock_model.STAFF_ADJUST_KEY,
                                 {"allow_staff_adjust_stock": old}, {"allow_staff_adjust_stock": value == "1"})
            self.app.set_message("🔐 บันทึกนโยบายสิทธิ์แล้ว")

    def save_lock(self) -> None:
        try:
            minutes = int(self.lock_minutes.get())
            if not 0 <= minutes <= 240:
                raise ValueError
        except ValueError:
            show_error(self, "ใส่จำนวนนาที 0-240 (0 = ไม่ล็อกอัตโนมัติ)")
            return
        self.cfg.app.auto_lock_minutes = minutes
        if try_run(self, self.cfg.save):
            self.app.set_message(f"🔒 ล็อกอัตโนมัติ: {'ปิด' if minutes == 0 else f'{minutes} นาที'}")

    def refresh_users(self) -> None:
        users = guard(self, user_model.list_all)
        if users is None:
            return
        self.users = users
        fill_tree(self.user_tree, [(str(u.id), (u.username, u.full_name, C.ROLES[u.role],
                                                "ใช้งาน" if u.is_active else "ปิด"),
                                    () if u.is_active else ("muted",)) for u in users])

    def _selected_user(self) -> User | None:
        sel = self.user_tree.selection()
        u = next((x for x in self.users if str(x.id) == sel[0]), None) if sel else None
        if u is None:
            show_warning(self, "เลือกผู้ใช้ก่อน")
        return u

    def add_user(self) -> None:
        if UserDialog(self, None).show():
            self.refresh_users()

    def edit_user(self) -> None:
        u = self._selected_user()
        if u and UserDialog(self, u).show():
            self.refresh_users()

    def reset_password(self) -> None:
        u = self._selected_user()
        if not u or u.id is None:
            return
        pw = ask_text(self, "ตั้งรหัสผ่านใหม่", f"รหัสผ่านใหม่ของ {u.username}", show="•")
        if pw and try_run(self, user_model.set_password, u.id, pw, u.id != self.app.user.id):
            setting.audit(self.app.user.id, "reset_password", {"user": u.username})
            show_success(self, f"ตั้งรหัสผ่านใหม่ให้ {u.username} แล้ว\n"
                               "เจ้าของบัญชีจะถูกบังคับให้ตั้งรหัสของตัวเองตอนเข้าสู่ระบบครั้งถัดไป")

    def change_my_password(self) -> None:
        me = self.app.user
        old = ask_text(self, "เปลี่ยนรหัสผ่าน", "รหัสผ่านปัจจุบัน", show="•")
        if not old:
            return
        if guard(self, user_model.authenticate, me.username, old) is None:
            show_error(self, "รหัสผ่านปัจจุบันไม่ถูกต้อง")
            return
        from app.ui.login_window import ChangePasswordDialog

        if ChangePasswordDialog(self, me).show():
            show_success(self, "เปลี่ยนรหัสผ่านแล้ว")


class UserDialog(ModalDialog):
    def __init__(self, parent: tk.Misc, user: User | None) -> None:
        super().__init__(parent, "แก้ไขผู้ใช้" if user else "เพิ่มผู้ใช้", padding=C.PAD_L)
        self.user = user
        self.v_user = tk.StringVar(value=user.username if user else "")
        self.v_name = tk.StringVar(value=user.full_name if user else "")
        self.v_role = tk.StringVar(value=C.ROLES[user.role] if user else C.ROLES["staff"])
        self.v_active = tk.BooleanVar(value=user.is_active if user else True)
        self.v_pw = tk.StringVar()
        b = self.body
        b.columnconfigure(1, weight=1)
        e = tb.Entry(b, textvariable=self.v_user, width=28)
        _row(b, 0, "ชื่อผู้ใช้", e)
        _row(b, 1, "ชื่อ-สกุล", tb.Entry(b, textvariable=self.v_name))
        _row(b, 2, "สิทธิ์", tb.Combobox(b, textvariable=self.v_role, values=list(C.ROLES.values()), state="readonly"))
        _row(b, 3, "สถานะ", tb.Checkbutton(b, text="ใช้งานได้", variable=self.v_active, bootstyle="round-toggle"))
        if user is None:
            _row(b, 4, "รหัสผ่าน", tb.Entry(b, textvariable=self.v_pw, show="•"))
        self.err = tb.Label(b, text="", bootstyle="danger")
        self.err.grid(row=5, column=0, columnspan=2, sticky="w")
        bar = tb.Frame(b)
        bar.grid(row=6, column=0, columnspan=2, sticky="ew", pady=(C.PAD_M, 0))
        tb.Button(bar, text="ยกเลิก", bootstyle="light", command=self.cancel).pack(side="right")
        tb.Button(bar, text="บันทึก", bootstyle="success", command=self.save).pack(side="right", padx=C.PAD_S)
        self.bind("<Return>", lambda ev: self.save())
        self.after(50, e.focus_set)

    def save(self) -> None:
        role = next(k for k, v in C.ROLES.items() if v == self.v_role.get())
        u = User(id=self.user.id if self.user else None, username=self.v_user.get(), full_name=self.v_name.get(),
                 role=role, is_active=self.v_active.get(),
                 must_change_password=self.user is None)  # ผู้ใช้ใหม่ต้องตั้งรหัสของตัวเองตอน login ครั้งแรก
        try:
            user_model.save(u, self.v_pw.get() if self.user is None else None)
        except Exception as exc:
            from app.errors import friendly_message
            self.err.configure(text=friendly_message(exc))
            return
        self.ok(True)
