"""หน้าจัดการเมนู: เพิ่ม/แก้/ลบ เมนู, ตัวเลือก, รูป, บาร์โค้ด, หมวด, Import/Export Excel

คีย์ลัด: Ctrl+N เมนูใหม่, Ctrl+S บันทึก, Ctrl+F ค้นหา
"""
from __future__ import annotations

import logging
import os
import tkinter as tk
from datetime import datetime
from pathlib import Path
from tkinter import filedialog
from typing import TYPE_CHECKING

import ttkbootstrap as tb

from app import constants as C
from app.errors import ValidationError
from app.models import category as category_model
from app.models import product as product_model
from app.models.category import Category
from app.models.product import Product, ProductOption
from app.models.seed import drink_options
from app.ui.common import (BaseScreen, ModalDialog, ScrollFrame, ask_text, ask_yes_no, fill_tree, guard, make_tree,
                           show_error, show_info, show_success, show_warning)
from app.ui.theme import FONTS
from app.utils import excel_io, images
from app.utils.formatting import money, parse_money, qty

if TYPE_CHECKING:
    from app.ui.main_window import MainWindow

log = logging.getLogger(__name__)


class ProductScreen(BaseScreen):
    title_text = "จัดการเมนู"
    admin_only = True

    def __init__(self, master: tk.Misc, app: "MainWindow") -> None:
        super().__init__(master, app)
        self.categories: list[Category] = []
        self.current: Product | None = None
        self.options: list[ProductOption] = []
        self.image_path: str | None = None
        self._img_ref: object = None

        self.content.columnconfigure(0, weight=3)
        self.content.columnconfigure(1, weight=2)
        self.content.rowconfigure(0, weight=1)
        self._build_list()
        self._build_form()
        for seq, fn in (("<Control-n>", self.new_product), ("<Control-s>", self.save),
                        ("<Control-f>", lambda: self.e_search.focus_set())):
            self.bind_all_local(seq, fn)

    def bind_all_local(self, seq: str, fn: object) -> None:
        top = self.winfo_toplevel()
        top.bind(seq, lambda e: (fn(), "break")[1] if self.app.current_key == "products" and not self.app.locked  # type: ignore[operator]
                 and e.widget.winfo_toplevel() is top else None, add="+")

    # ------------------------------------------------------------ list side
    def _build_list(self) -> None:
        left = tb.Frame(self.content)
        left.grid(row=0, column=0, sticky="nsew", padx=(0, C.PAD_M))
        f = tb.Frame(left)
        f.pack(fill="x", pady=(0, C.PAD_S))
        tb.Label(f, text="หมวด").pack(side="left")
        self.filter_cat = tk.StringVar(value="ทุกหมวด")
        self.cb_filter = tb.Combobox(f, textvariable=self.filter_cat, state="readonly", width=14)
        self.cb_filter.pack(side="left", padx=C.PAD_S)
        self.cb_filter.bind("<<ComboboxSelected>>", lambda e: self.refresh())
        tb.Label(f, text="ค้นหา").pack(side="left", padx=(C.PAD_S, 0))
        self.search = tk.StringVar()
        self.e_search = tb.Entry(f, textvariable=self.search, width=20)
        self.e_search.pack(side="left", padx=C.PAD_S, fill="x", expand=True)
        self.search.trace_add("write", lambda *_: self.refresh())

        self.tree, frame = make_tree(left, [
            ("name", "ชื่อเมนู", 150, "w"), ("cat", "หมวด", 75, "w"), ("price", "ราคา", 65, "e"),
            ("cost", "ต้นทุน", 65, "e"), ("barcode", "บาร์โค้ด", 135, "w"), ("stock", "สต็อก", 55, "e"),
            ("status", "สถานะ", 70, "center")], height=8)
        frame.pack(fill="both", expand=True)
        self.tree.bind("<<TreeviewSelect>>", lambda e: self.load_selected())

        bar = tb.Frame(left)
        bar.pack(fill="x", pady=(C.PAD_S, 0))
        tb.Button(bar, text="➕ เมนูใหม่ (Ctrl+N)", bootstyle="success", command=self.new_product).pack(side="left")
        tb.Button(bar, text="🗂 จัดการหมวด", bootstyle="info-outline", command=self.manage_categories).pack(
            side="left", padx=C.PAD_S)
        tb.Button(bar, text="⬆ Export", bootstyle="dark-outline", command=self.export_excel).pack(
            side="right")
        tb.Button(bar, text="⬇ Import", bootstyle="dark-outline", command=self.import_excel).pack(
            side="right", padx=C.PAD_S)

    # ------------------------------------------------------------ form side
    def _build_form(self) -> None:
        box = tb.Labelframe(self.content, text="รายละเอียดเมนู", padding=C.PAD_M)
        box.grid(row=0, column=1, sticky="nsew")
        self._form_bar = tb.Frame(box)                  # ปุ่มบันทึก/ลบ อยู่นอกพื้นที่เลื่อน เห็นเสมอ
        self._form_bar.pack(side="bottom", fill="x", pady=(C.PAD_S, 0))
        scroll = ScrollFrame(box)                       # จอเตี้ย/DPI 125% ฟอร์มเลื่อนได้ ไม่หลุดขอบ
        scroll.pack(fill="both", expand=True)
        form = scroll.inner
        form.columnconfigure(1, weight=1)
        self.v: dict[str, tk.Variable] = {
            "name": tk.StringVar(), "category": tk.StringVar(), "price": tk.StringVar(),
            "cost": tk.StringVar(), "barcode": tk.StringVar(), "min_stock": tk.StringVar(),
            "active": tk.BooleanVar(value=True), "track": tk.BooleanVar(value=False),
        }
        r = 0
        for key, label in (("name", "ชื่อเมนู *"), ("category", "หมวด *"), ("price", "ราคาขาย *"),
                           ("cost", "ต้นทุน"), ("barcode", "บาร์โค้ด")):
            tb.Label(form, text=label).grid(row=r, column=0, sticky="w", pady=3, padx=(0, C.PAD_S))
            if key == "category":
                self.cb_cat = tb.Combobox(form, textvariable=self.v["category"], state="readonly")
                self.cb_cat.grid(row=r, column=1, sticky="ew", pady=3)
            else:
                e = tb.Entry(form, textvariable=self.v[key])  # type: ignore[arg-type]
                e.grid(row=r, column=1, sticky="ew", pady=3)
                if key == "name":
                    self.e_name = e
            r += 1
        tb.Label(form, text="ยิงบาร์โค้ดใส่ช่องได้เลย", font=FONTS.small, foreground=C.COLOR_MUTED).grid(
            row=r, column=1, sticky="w")
        r += 1

        chk = tb.Frame(form)
        chk.grid(row=r, column=0, columnspan=3, sticky="w", pady=4)
        tb.Checkbutton(chk, text="เปิดขาย", variable=self.v["active"], bootstyle="round-toggle").pack(side="left")
        tb.Checkbutton(chk, text="ตัดสต็อกเมื่อขาย", variable=self.v["track"],
                       bootstyle="round-toggle").pack(side="left", padx=C.PAD_M)
        r += 1
        srow = tb.Frame(form)
        srow.grid(row=r, column=0, columnspan=3, sticky="ew", pady=3)
        tb.Label(srow, text="สต็อกขั้นต่ำ (แจ้งเตือน)").pack(side="left")
        tb.Entry(srow, textvariable=self.v["min_stock"], width=8).pack(side="left", padx=C.PAD_S)  # type: ignore[arg-type]
        self.stock_label = tb.Label(srow, text="", foreground=C.COLOR_MUTED)
        self.stock_label.pack(side="left", padx=C.PAD_S)
        r += 1

        # รูปอยู่คอลัมน์ขวาของช่องกรอก (ประหยัดความสูงจอ)
        img_box = tb.Frame(form)
        img_box.grid(row=0, column=2, rowspan=5, sticky="n", padx=(C.PAD_M, 0))
        self.img_label = tb.Label(img_box)
        self.img_label.pack()
        tb.Button(img_box, text="🖼 เลือกรูป", bootstyle="info-outline", command=self.pick_image).pack(
            fill="x", pady=(4, 0))
        tb.Button(img_box, text="ลบรูป", bootstyle="dark-link", command=self.clear_image).pack(fill="x")

        ob = tb.Labelframe(form, text="ตัวเลือก (ขนาด / ความหวาน / ท็อปปิ้ง)", padding=C.PAD_S)
        ob.grid(row=r, column=0, columnspan=3, sticky="nsew", pady=(C.PAD_S, 0))
        self.opt_tree, oframe = make_tree(ob, [("type", "ประเภท", 90, "w"), ("name", "ชื่อ", 140, "w"),
                                               ("delta", "+ราคา", 70, "e")], height=3)
        tb.Button(ob, text="ใส่ชุดตัวเลือกเครื่องดื่มมาตรฐาน", bootstyle="dark-link",
                  command=self.default_options).pack(side="bottom", anchor="w")
        add = tb.Frame(ob)
        add.pack(side="bottom", fill="x", pady=(C.PAD_S, 0))
        oframe.pack(fill="both", expand=True)
        self.opt_type = tk.StringVar(value=C.OPTION_TYPES["size"])
        tb.Combobox(add, textvariable=self.opt_type, values=list(C.OPTION_TYPES.values()), state="readonly",
                    width=7).pack(side="left")
        self.opt_name = tk.StringVar()
        self.opt_delta = tk.StringVar(value="0")
        e_on = tb.Entry(add, textvariable=self.opt_name, width=9)
        e_on.pack(side="left", padx=4)
        e_od = tb.Entry(add, textvariable=self.opt_delta, width=5)
        e_od.pack(side="left")
        e_od.bind("<Return>", lambda e: self.add_option())
        tb.Button(add, text="เพิ่ม", bootstyle="success-outline", command=self.add_option).pack(side="left", padx=4)
        tb.Button(add, text="ลบ", bootstyle="danger-outline", command=self.remove_option).pack(side="left")
        r += 1

        bar = self._form_bar
        tb.Button(bar, text="💾 บันทึก (Ctrl+S)", bootstyle="success", command=self.save).pack(side="left")
        self.btn_delete = tb.Button(bar, text="🗑 ลบเมนู", bootstyle="danger-outline", command=self.delete)
        self.btn_delete.pack(side="right")

    # ------------------------------------------------------------ data
    def on_show(self) -> None:
        self.load_categories()
        self.refresh()
        if self.current is None:
            self.new_product()

    def load_categories(self) -> None:
        cats = guard(self, category_model.list_all)
        if cats is None:
            return
        self.categories = cats
        names = [c.name for c in cats]
        self.cb_cat.configure(values=names)
        self.cb_filter.configure(values=["ทุกหมวด"] + names)
        if self.filter_cat.get() not in ["ทุกหมวด"] + names:
            self.filter_cat.set("ทุกหมวด")

    def _cat_id(self, name: str) -> int | None:
        return next((c.id for c in self.categories if c.name == name), None)

    def refresh(self) -> None:
        cat_id = self._cat_id(self.filter_cat.get())
        items = guard(self, product_model.list_products, cat_id, self.search.get())
        if items is None:
            return
        rows = []
        for p in items:
            tags: tuple[str, ...] = ()
            if not p.is_active:
                tags = ("muted",)
            elif p.is_low_stock:
                tags = ("low",)
            rows.append((str(p.id), (p.name, p.category_name, money(p.price, False), money(p.cost, False),
                                     p.barcode or "", qty(p.stock_qty) if p.track_stock else "-",
                                     "เปิดขาย" if p.is_active else "ปิดขาย"), tags))
        fill_tree(self.tree, rows)
        if self.current and self.current.id and self.tree.exists(str(self.current.id)):
            self.tree.selection_set(str(self.current.id))

    def load_selected(self) -> None:
        sel = self.tree.selection()
        if not sel:
            return
        if self.current and str(self.current.id) == sel[0]:
            return
        p = guard(self, product_model.get, int(sel[0]))
        if p:
            self.fill_form(p)

    def fill_form(self, p: Product | None) -> None:
        self.current = p
        v = self.v
        v["name"].set(p.name if p else "")
        v["category"].set(p.category_name if p else (self.categories[0].name if self.categories else ""))
        v["price"].set(f"{p.price:.2f}" if p else "")
        v["cost"].set(f"{p.cost:.2f}" if p else "")
        v["barcode"].set(p.barcode or "" if p else "")
        v["min_stock"].set(qty(p.min_stock) if p else "0")
        v["active"].set(p.is_active if p else True)
        v["track"].set(p.track_stock if p else False)
        self.stock_label.configure(text=f"คงเหลือ {qty(p.stock_qty)} (แก้ที่หน้าสต็อก)" if p and p.track_stock else "")
        self.options = list(p.options) if p else []
        self.image_path = p.image_path if p else None
        self._render_options()
        self._render_image()
        self.btn_delete.configure(state="normal" if p and p.id else "disabled")

    def new_product(self) -> None:
        self.tree.selection_remove(*self.tree.selection())
        self.fill_form(None)
        self.e_name.focus_set()

    # ------------------------------------------------------------ image
    def _render_image(self) -> None:
        img = images.thumbnail(self.image_path) or images.placeholder(self.v["category"].get() or "x")
        self._img_ref = img
        self.img_label.configure(image=img)

    def pick_image(self) -> None:
        path = filedialog.askopenfilename(parent=self, title="เลือกรูปเมนู",
                                          filetypes=[("รูปภาพ", "*.png *.jpg *.jpeg *.webp *.bmp *.gif")])
        if not path:
            return
        rel = guard(self, images.import_image, path)
        if rel:
            self.image_path = rel
            self._render_image()

    def clear_image(self) -> None:
        self.image_path = None
        self._render_image()

    # ------------------------------------------------------------ options
    def _render_options(self) -> None:
        fill_tree(self.opt_tree, [(str(i), (C.OPTION_TYPES[o.option_type], o.option_name,
                                            f"{o.price_delta:,.2f}"), ())
                                  for i, o in enumerate(self.options)])

    def add_option(self) -> None:
        name = self.opt_name.get().strip()
        if not name:
            show_warning(self, "ใส่ชื่อตัวเลือก เช่น S, M, หวานน้อย, ไข่มุก")
            return
        try:
            delta = parse_money(self.opt_delta.get(), "ราคาเพิ่ม", allow_negative=True)
        except ValidationError as exc:
            show_error(self, exc)
            return
        otype = next(k for k, v in C.OPTION_TYPES.items() if v == self.opt_type.get())
        self.options.append(ProductOption(None, otype, name, delta))
        self.opt_name.set("")
        self.opt_delta.set("0")
        self._render_options()

    def remove_option(self) -> None:
        sel = self.opt_tree.selection()
        if sel:
            del self.options[int(sel[0])]
            self._render_options()

    def default_options(self) -> None:
        if self.options and not ask_yes_no(self, "แทนที่ตัวเลือกเดิมทั้งหมดด้วยชุดมาตรฐาน?"):
            return
        self.options = drink_options(True)
        self._render_options()

    # ------------------------------------------------------------ save/delete
    def _collect(self) -> Product:
        v = self.v
        cat_id = self._cat_id(v["category"].get())
        if not cat_id:
            raise ValidationError("กรุณาเลือกหมวด (ถ้ายังไม่มี กด \"จัดการหมวด\")")
        price_text = str(v["price"].get()).strip()
        if not price_text:
            raise ValidationError("กรุณาใส่ราคาขาย")
        return Product(
            id=self.current.id if self.current else None, category_id=cat_id,
            name=str(v["name"].get()), price=parse_money(price_text, "ราคาขาย"),
            cost=parse_money(str(v["cost"].get()), "ต้นทุน"), barcode=str(v["barcode"].get()).strip() or None,
            image_path=self.image_path, is_active=bool(v["active"].get()), track_stock=bool(v["track"].get()),
            min_stock=parse_money(str(v["min_stock"].get()), "สต็อกขั้นต่ำ"), options=list(self.options),
        )

    def save(self) -> None:
        try:
            p = self._collect()
        except ValidationError as exc:
            show_error(self, exc)
            return
        pid = guard(self, product_model.save, p)
        if pid is None:
            return
        self.app.set_message(f"💾 บันทึก \"{p.name}\" แล้ว")
        self.current = guard(self, product_model.get, pid)
        self.refresh()
        if self.current:
            self.fill_form(self.current)

    def delete(self) -> None:
        if not self.current or not self.current.id:
            return
        if not ask_yes_no(self, f"ลบเมนู \"{self.current.name}\"?", yes="ลบ", no="ยกเลิก", danger=True):
            return
        res = guard(self, product_model.delete, self.current.id)
        if res == "deactivated":
            show_info(self, "เมนูนี้มีประวัติการขายแล้ว จึงเปลี่ยนเป็น \"ปิดขาย\" แทนการลบ\n(รายงานย้อนหลังยังถูกต้อง)")
        if res:
            self.current = None
            self.refresh()
            self.new_product()

    # ------------------------------------------------------------ excel
    def export_excel(self) -> None:
        C.EXPORT_DIR.mkdir(parents=True, exist_ok=True)
        path = filedialog.asksaveasfilename(parent=self, title="Export เมนูเป็น Excel", defaultextension=".xlsx",
                                            initialdir=str(C.EXPORT_DIR),
                                            initialfile=f"menu_{datetime.now():%Y%m%d}.xlsx",
                                            filetypes=[("Excel", "*.xlsx")])
        if not path:
            return
        n = guard(self, excel_io.export_products, Path(path))
        if n is not None:
            show_success(self, f"Export {n} เมนูแล้ว\n{path}")
            try:
                os.startfile(path)  # type: ignore[attr-defined]
            except OSError:
                pass

    def import_excel(self) -> None:
        path = filedialog.askopenfilename(parent=self, title="Import เมนูจาก Excel",
                                          filetypes=[("Excel", "*.xlsx")])
        if not path:
            return
        if not ask_yes_no(self, "Import จะเพิ่มเมนูใหม่และอัปเดตเมนูเดิมที่บาร์โค้ด/ชื่อตรงกัน\n"
                                "(ไม่แตะยอดสต็อก) ดำเนินการต่อ?"):
            return
        res = guard(self, excel_io.import_products, Path(path))
        if res is None:
            return
        msg = f"เพิ่มใหม่ {res.created} รายการ, อัปเดต {res.updated} รายการ"
        if res.errors:
            msg += f"\n\nมีปัญหา {len(res.errors)} แถว:\n" + "\n".join(res.errors[:10])
            show_warning(self, msg, "Import เสร็จ (มีบางแถวผิดพลาด)")
        else:
            show_success(self, msg, "Import สำเร็จ")
        self.load_categories()
        self.refresh()

    def manage_categories(self) -> None:
        CategoryDialog(self).show()
        self.load_categories()
        self.refresh()


class CategoryDialog(ModalDialog):
    def __init__(self, parent: tk.Misc) -> None:
        super().__init__(parent, "จัดการหมวด", padding=C.PAD_L)
        self.tree, frame = make_tree(self.body, [("name", "ชื่อหมวด", 200, "w"), ("order", "ลำดับ", 60, "center"),
                                                 ("active", "สถานะ", 90, "center")], height=8)
        frame.grid(row=0, column=0, sticky="nsew")
        side = tb.Frame(self.body)
        side.grid(row=0, column=1, sticky="n", padx=(C.PAD_M, 0))
        for text, style, cmd in (("➕ เพิ่ม", "success", self.add), ("✏ เปลี่ยนชื่อ", "info-outline", self.rename),
                                 ("▲ ขึ้น", "dark-outline", lambda: self.move(-1)),
                                 ("▼ ลง", "dark-outline", lambda: self.move(1)),
                                 ("เปิด/ปิด", "warning-outline", self.toggle),
                                 ("🗑 ลบ", "danger-outline", self.delete), ("ปิด", "light", self.cancel)):
            tb.Button(side, text=text, bootstyle=style, command=cmd, width=12).pack(fill="x", pady=2)
        self.cats: list[Category] = []
        self.reload()

    def reload(self, select: int | None = None) -> None:
        cats = guard(self, category_model.list_all)
        if cats is None:
            return
        self.cats = cats
        fill_tree(self.tree, [(str(c.id), (c.name, c.sort_order, "เปิด" if c.is_active else "ปิด"),
                               () if c.is_active else ("muted",)) for c in cats])
        if select and self.tree.exists(str(select)):
            self.tree.selection_set(str(select))

    def _selected(self) -> Category | None:
        sel = self.tree.selection()
        return next((c for c in self.cats if str(c.id) == sel[0]), None) if sel else None

    def add(self) -> None:
        name = ask_text(self, "เพิ่มหมวด", "ชื่อหมวด")
        if name:
            nxt = max((c.sort_order for c in self.cats), default=0) + 1
            cid = guard(self, category_model.save, Category(None, name, nxt))
            self.reload(cid)

    def rename(self) -> None:
        c = self._selected()
        if not c:
            return
        name = ask_text(self, "เปลี่ยนชื่อหมวด", "ชื่อใหม่", c.name)
        if name:
            c.name = name
            guard(self, category_model.save, c)
            self.reload(c.id)

    def move(self, step: int) -> None:
        c = self._selected()
        if not c:
            return
        i = self.cats.index(c)
        j = i + step
        if not 0 <= j < len(self.cats):
            return
        self.cats[i], self.cats[j] = self.cats[j], self.cats[i]
        for n, cat in enumerate(self.cats, start=1):
            if cat.sort_order != n:
                cat.sort_order = n
                guard(self, category_model.save, cat)
        self.reload(c.id)

    def toggle(self) -> None:
        c = self._selected()
        if c:
            c.is_active = not c.is_active
            guard(self, category_model.save, c)
            self.reload(c.id)

    def delete(self) -> None:
        c = self._selected()
        if c and ask_yes_no(self, f"ลบหมวด \"{c.name}\"?", yes="ลบ", no="ยกเลิก", danger=True):
            guard(self, category_model.delete, c.id)
            self.reload()
