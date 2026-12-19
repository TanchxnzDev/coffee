"""หน้าจัดการปลั๊กอิน: ใส่คีย์ → ทดสอบ → เปิดใช้, ดูประวัติการส่ง, คู่มือ, การใช้งาน AI

ฟอร์มสร้างจาก SettingField ของปลั๊กอินอัตโนมัติ (เพิ่มปลั๊กอินใหม่ไม่ต้องแก้หน้านี้)
งานที่ต่อเน็ต (ทดสอบ, ดึงโมเดล, เข้าสู่ระบบ Google) รันเบื้องหลัง หน้าจอไม่ค้าง
"""
from __future__ import annotations

import tkinter as tk
from typing import TYPE_CHECKING, Any

import ttkbootstrap as tb

from app import constants as C
from app.plugins.base import ActionResult, Plugin, PluginError, SettingField, mask
from app.plugins.manager import PluginManager, get_manager
from app.services.events import EVENT_LABELS
from app.ui.common import (BaseScreen, ModalDialog, ScrollFrame, fill_tree, make_tree, run_async, show_error,
                           show_info, show_success, show_warning)
from app.ui.theme import FONTS
from app.utils.formatting import thai_datetime

if TYPE_CHECKING:
    from app.ui.main_window import MainWindow

CATEGORY = {"channel": "แจ้งเตือน/แชต", "storage": "Cloud", "ai": "AI"}
STATUS_TEXT = {"sent": "ส่งแล้ว", "pending": "รอส่ง", "failed": "ล้มเหลว (จะลองใหม่)", "dead": "ล้มเหลวถาวร"}


def _err_text(exc: BaseException) -> str:
    return exc.message if isinstance(exc, PluginError) else f"{type(exc).__name__}: {exc}"


class PluginScreen(BaseScreen):
    title_text = "ปลั๊กอิน"
    admin_only = True

    def __init__(self, master: tk.Misc, app: "MainWindow") -> None:
        super().__init__(master, app)
        self.current: Plugin | None = None
        self.widgets: dict[str, Any] = {}
        self.choice_maps: dict[str, list[tuple[str, str]]] = {}
        self._busy = False

        self.content.columnconfigure(0, weight=2)
        self.content.columnconfigure(1, weight=5)
        self.content.rowconfigure(0, weight=1)
        left = tb.Frame(self.content)
        left.grid(row=0, column=0, sticky="nsew", padx=(0, C.PAD_M))
        self.list_tree, lf = make_tree(left, [("name", "ปลั๊กอิน", 230, "w"), ("type", "ประเภท", 80, "w"),
                                              ("status", "สถานะ", 110, "center")], height=12)
        lf.pack(fill="both", expand=True)
        self.list_tree.tag_configure("on", foreground=C.COLOR_OK)
        self.list_tree.tag_configure("err", foreground=C.COLOR_ERROR)
        self.list_tree.bind("<<TreeviewSelect>>", lambda e: self._select())
        tb.Label(left, text="คีย์ทั้งหมดเก็บใน Windows Credential Manager ของเครื่องนี้\n"
                            "ข้อมูลส่งตรงจากร้านไปยังบริการที่คุณเลือก ไม่ผ่านเซิร์ฟเวอร์ของเรา",
                 font=FONTS.small, foreground=C.COLOR_MUTED, justify="left").pack(anchor="w", pady=(C.PAD_S, 0))

        right = tb.Frame(self.content)
        right.grid(row=0, column=1, sticky="nsew")
        self.head = tb.Label(right, text="เลือกปลั๊กอินทางซ้าย", font=FONTS.large)
        self.head.pack(anchor="w")
        self.desc = tb.Label(right, text="", font=FONTS.body, foreground=C.COLOR_MUTED, wraplength=760,
                             justify="left")
        self.desc.pack(anchor="w", pady=(0, C.PAD_S))
        self.nb = tb.Notebook(right)
        self.nb.pack(fill="both", expand=True)

        self.tab_form = tb.Frame(self.nb, padding=C.PAD_S)
        self.nb.add(self.tab_form, text="⚙ ตั้งค่า")
        bar = tb.Frame(self.tab_form)
        bar.pack(side="bottom", fill="x", pady=(C.PAD_S, 0))
        self.status_label = tb.Label(self.tab_form, text="", font=FONTS.body_bold, wraplength=640, justify="left")
        self.status_label.pack(side="bottom", anchor="w", pady=(C.PAD_S, 0))   # บรรทัดของตัวเอง (จอแคบไม่ดันปุ่มหลุด)
        self.enabled_var = tk.BooleanVar()
        self.chk_enabled = tb.Checkbutton(bar, text="เปิดใช้ปลั๊กอินนี้", variable=self.enabled_var,
                                          bootstyle="round-toggle", command=self._toggle)
        self.chk_enabled.pack(side="right", padx=(C.PAD_M, 0))
        self.btn_save = tb.Button(bar, text="💾 บันทึก", bootstyle="primary", command=self.save)
        self.btn_save.pack(side="right", padx=(C.PAD_S, 0))
        self.btn_test = tb.Button(bar, text="🧪 ทดสอบ", bootstyle="success", command=self.test)
        self.btn_test.pack(side="right", padx=(C.PAD_S, 0))
        self.action_bar = tb.Frame(self.tab_form)
        self.action_bar.pack(side="bottom", fill="x", pady=(C.PAD_S, 0))
        self.form_area = ScrollFrame(self.tab_form)
        self.form_area.pack(fill="both", expand=True)

        self.tab_history = tb.Frame(self.nb, padding=C.PAD_S)
        self.nb.add(self.tab_history, text="📜 ประวัติการส่ง")
        hb = tb.Frame(self.tab_history)
        hb.pack(fill="x", pady=(0, C.PAD_S))
        tb.Button(hb, text="⟳ โหลดใหม่", bootstyle="dark-outline", command=self.load_history).pack(side="left")
        tb.Button(hb, text="↻ ส่งรายการที่เลือกใหม่", bootstyle="info-outline", command=self.retry).pack(
            side="left", padx=C.PAD_S)
        self.hist_tree, hf = make_tree(self.tab_history, [
            ("time", "เวลา", 160, "w"), ("event", "เรื่อง", 160, "w"), ("status", "สถานะ", 140, "center"),
            ("tries", "ครั้ง", 50, "center"), ("error", "สาเหตุ", 320, "w")], height=12)
        hf.pack(fill="both", expand=True)
        self.hist_tree.tag_configure("bad", foreground=C.COLOR_ERROR)
        self.hist_tree.tag_configure("ok", foreground=C.COLOR_OK)

        self.tab_guide = tb.Frame(self.nb, padding=C.PAD_S)
        self.nb.add(self.tab_guide, text="📖 คู่มือ")
        self.guide_text = tk.Text(self.tab_guide, wrap="word", font=FONTS.body, relief="flat", padx=C.PAD_M,
                                  pady=C.PAD_M)
        self.guide_text.pack(fill="both", expand=True)

        self.tab_usage = tb.Frame(self.nb, padding=C.PAD_L)
        self.usage_label = tb.Label(self.tab_usage, text="", font=FONTS.large, justify="left")
        self.usage_label.pack(anchor="w")
        tb.Label(self.tab_usage, text="ค่าใช้จ่ายจริงดูได้ในหน้า Billing ของผู้ให้บริการ AI — ตัวเลขนี้นับจากในเครื่องนี้",
                 font=FONTS.small, foreground=C.COLOR_MUTED).pack(anchor="w", pady=(C.PAD_S, 0))
        self.nb.bind("<<NotebookTabChanged>>", lambda e: self._tab_changed())

    # ================================================================ data
    @property
    def manager(self) -> PluginManager:
        m = get_manager()
        if m is None:
            raise PluginError("ระบบปลั๊กอินยังไม่พร้อม (ดูรายละเอียดใน log)")
        return m

    def on_show(self) -> None:
        try:
            self.manager.reload()
        except PluginError as exc:
            show_error(self, exc.message)
            return
        self.refresh_list()

    def _status(self, p: Plugin) -> tuple[str, str]:
        m = self.manager
        if m.is_enabled(p.id):
            return ("🔴 มีปัญหา", "err") if m.last_error(p.id) else ("🟢 เปิดใช้", "on")
        return ("🟡 ทดสอบผ่าน", "") if m.is_tested(p.id) else ("⚪ ปิด", "")

    def refresh_list(self) -> None:
        rows = []
        for p in self.manager.plugins.values():
            status, tag = self._status(p)
            rows.append((p.id, (f"{p.icon} {p.name}", CATEGORY.get(p.category, p.category), status),
                         (tag,) if tag else ()))
        fill_tree(self.list_tree, rows)
        target = self.current.id if self.current else (rows[0][0] if rows else None)
        if target and self.list_tree.exists(target):
            self.list_tree.selection_set(target)

    def _select(self) -> None:
        sel = self.list_tree.selection()
        if not sel:
            return
        plugin = self.manager.plugins.get(sel[0])
        if plugin is None or (self.current is plugin and self.widgets):
            return
        self.current = plugin
        self.head.configure(text=f"{plugin.icon} {plugin.name}")
        self.desc.configure(text=plugin.description)
        if plugin.category == "ai":
            if str(self.tab_usage) not in self.nb.tabs():
                self.nb.add(self.tab_usage, text="📈 การใช้งาน AI")
        elif str(self.tab_usage) in self.nb.tabs():
            self.nb.forget(self.tab_usage)
        self.guide_text.configure(state="normal")
        self.guide_text.delete("1.0", "end")
        self.guide_text.insert("1.0", plugin.guide or "-")
        self.guide_text.configure(state="disabled")
        self.build_form()
        self._tab_changed()

    def _tab_changed(self) -> None:
        if self.current is None:
            return
        tab = self.nb.select()
        if tab == str(self.tab_history):
            self.load_history()
        elif tab == str(self.tab_usage):
            self.load_usage()

    # ================================================================ form
    def build_form(self) -> None:
        p = self.current
        assert p is not None
        inner = self.form_area.inner
        for w in inner.winfo_children():
            w.destroy()
        for w in self.action_bar.winfo_children():
            w.destroy()
        self.widgets.clear()
        self.choice_maps.clear()
        inner.columnconfigure(1, weight=1)
        m = self.manager
        values = m.settings(p.id)
        for r, f in enumerate(p.fields):
            tb.Label(inner, text=f.label + (" *" if f.required else "")).grid(
                row=r * 2, column=0, sticky="nw", padx=(0, C.PAD_M), pady=(C.PAD_S, 0))
            widget = self._make_widget(inner, f, values.get(f.key, f.default))
            widget.grid(row=r * 2, column=1, sticky="ew", pady=(C.PAD_S, 0))
            hint = f.help
            if f.kind == "secret":
                saved = m.get_secret(p.id, f.key)
                hint = (f"บันทึกไว้แล้ว {mask(saved)} — เว้นว่าง = ใช้ค่าเดิม" if saved else "ยังไม่ได้บันทึก") + (
                    f"  •  {f.help}" if f.help else "")
            if hint:
                tb.Label(inner, text=hint, font=FONTS.small, foreground=C.COLOR_MUTED, wraplength=560,
                         justify="left").grid(row=r * 2 + 1, column=1, sticky="w")
        for key, label in p.actions:
            tb.Button(self.action_bar, text=label, bootstyle="info-outline",
                      command=lambda k=key: self.action(k)).pack(side="left", padx=(0, C.PAD_S))
        self.enabled_var.set(m.is_enabled(p.id))
        self._render_status()
        self.form_area.scroll_top()

    def _make_widget(self, parent: tk.Misc, f: SettingField, value: Any) -> tk.Widget:
        if f.kind == "bool":
            var = tk.BooleanVar(value=bool(value))
            self.widgets[f.key] = var
            return tb.Checkbutton(parent, variable=var, bootstyle="round-toggle")
        if f.kind == "events":
            frame = tb.Frame(parent)
            selected = set(value or [])
            evars = {}
            for i, (code, label) in enumerate(f.choices):
                v = tk.BooleanVar(value=code in selected)
                evars[code] = v
                tb.Checkbutton(frame, text=label, variable=v).grid(row=i // 2, column=i % 2, sticky="w",
                                                                    padx=(0, C.PAD_L), pady=2)
            self.widgets[f.key] = evars
            return frame
        if f.kind == "choice":
            choices = list(f.choices)
            if value and value not in [c for c, _ in choices]:
                choices.insert(0, (str(value), str(value)))
            self.choice_maps[f.key] = choices
            var = tk.StringVar(value=next((lbl for c, lbl in choices if c == value), ""))
            self.widgets[f.key] = var
            return tb.Combobox(parent, textvariable=var, values=[lbl for _, lbl in choices], state="readonly")
        var = tk.StringVar(value="" if f.kind == "secret" else ("" if value is None else str(value)))
        self.widgets[f.key] = var
        return tb.Entry(parent, textvariable=var, show="•" if f.kind == "secret" else "")

    def collect(self) -> tuple[dict[str, Any], dict[str, str | None]]:
        p = self.current
        assert p is not None
        values: dict[str, Any] = {}
        secrets: dict[str, str | None] = {}
        for f in p.fields:
            w = self.widgets.get(f.key)
            if w is None:
                continue
            if f.kind == "secret":
                text = w.get().strip()
                secrets[f.key] = text or None
            elif f.kind == "bool":
                values[f.key] = bool(w.get())
            elif f.kind == "events":
                values[f.key] = [code for code, v in w.items() if v.get()]
            elif f.kind == "choice":
                label = w.get()
                values[f.key] = next((c for c, lbl in self.choice_maps.get(f.key, []) if lbl == label), label)
            elif f.kind == "int":
                try:
                    values[f.key] = int(str(w.get()).replace(",", "").strip() or 0)
                except ValueError:
                    raise PluginError(f"\"{f.label}\" ต้องเป็นตัวเลข") from None
            else:
                values[f.key] = w.get().strip()
        return values, secrets

    def _apply_result(self, res: ActionResult) -> None:
        for key, choices in res.choices.items():
            self.choice_maps[key] = choices
            for child in self.form_area.inner.winfo_children():
                if isinstance(child, tb.Combobox) and str(child.cget("textvariable")) == str(self.widgets[key]):
                    child.configure(values=[lbl for _, lbl in choices])
            current = self.widgets[key].get()
            if current not in [lbl for _, lbl in choices] and choices:
                self.widgets[key].set(choices[0][1])
        for key, value in res.values.items():
            w = self.widgets.get(key)
            if isinstance(w, tk.Variable):
                if key in self.choice_maps:
                    w.set(next((lbl for c, lbl in self.choice_maps[key] if c == value), str(value)))
                else:
                    w.set(value)

    def _render_status(self) -> None:
        p = self.current
        if p is None:
            return
        m = self.manager
        if m.is_enabled(p.id):
            err = m.last_error(p.id)
            text, style = (f"🔴 เปิดใช้ แต่ส่งล่าสุดล้มเหลว: {err}", "danger") if err else ("🟢 กำลังทำงาน", "success")
        elif m.is_tested(p.id):
            text, style = "🟡 ทดสอบผ่านแล้ว — ติ๊ก \"เปิดใช้ปลั๊กอินนี้\" ได้เลย", "warning"
        else:
            text, style = "⚪ ยังไม่ได้ทดสอบ — กรอกข้อมูล → บันทึก → ทดสอบ", "dark"
        self.status_label.configure(text=text, bootstyle=style)

    # ================================================================ actions
    def _set_busy(self, busy: bool, text: str = "") -> None:
        self._busy = busy
        for b in (self.btn_test, self.btn_save, self.chk_enabled, *self.action_bar.winfo_children()):
            b.configure(state="disabled" if busy else "normal")
        if text:
            self.status_label.configure(text=text, bootstyle="info")
        self.winfo_toplevel().configure(cursor="watch" if busy else "")

    def _save_quiet(self) -> bool | None:
        """บันทึกค่าในฟอร์ม คืน True ถ้าข้อมูลเชื่อมต่อเปลี่ยน, None ถ้าบันทึกไม่ได้"""
        p = self.current
        if p is None:
            return None
        try:
            values, secrets = self.collect()
            return self.manager.save(p.id, values, secrets)
        except PluginError as exc:
            show_error(self, exc.message)
        except Exception as exc:
            show_error(self, exc)
        return None

    def save(self) -> None:
        changed = self._save_quiet()
        if changed is None:
            return
        self.build_form()
        self.refresh_list()
        self.app.set_message("💾 บันทึกการตั้งค่าปลั๊กอินแล้ว")
        if changed:
            show_info(self, "ข้อมูลการเชื่อมต่อเปลี่ยน — กด \"ทดสอบ\" อีกครั้งก่อนเปิดใช้")

    def test(self) -> None:
        p = self.current
        if p is None or self._busy or self._save_quiet() is None:
            return
        self._set_busy(True, "⏳ กำลังทดสอบ…")

        def done(message: str) -> None:
            self._set_busy(False)
            self.build_form()
            self.refresh_list()
            show_success(self, message, "ทดสอบผ่าน")

        def fail(exc: BaseException) -> None:
            self._set_busy(False)
            self.build_form()
            self.refresh_list()
            show_error(self, _err_text(exc), "ทดสอบไม่ผ่าน")

        run_async(lambda: self.manager.test(p.id), done, fail)

    def action(self, key: str) -> None:
        p = self.current
        if p is None or self._busy or self._save_quiet() is None:
            return
        label = dict(p.actions).get(key, key)
        self._set_busy(True, f"⏳ {label}… (ถ้ามีเบราว์เซอร์เปิดขึ้น ให้ทำตามขั้นตอนในนั้น)")

        def done(res: ActionResult) -> None:
            self._set_busy(False)
            self._apply_result(res)
            self._save_quiet()
            self.build_form()
            self.refresh_list()
            show_info(self, res.message, label)

        def fail(exc: BaseException) -> None:
            self._set_busy(False)
            self._render_status()
            show_error(self, _err_text(exc), label)

        run_async(lambda: self.manager.run_action(p.id, key), done, fail)

    def _toggle(self) -> None:
        p = self.current
        if p is None:
            return
        want = self.enabled_var.get()
        try:
            msg = self.manager.set_enabled(p.id, want)
            self.app.set_message(("🔌 " if want else "") + msg.splitlines()[0])
            if "\n" in msg:
                show_info(self, msg)
        except PluginError as exc:
            self.enabled_var.set(not want)
            show_warning(self, exc.message)
        self.refresh_list()
        self._render_status()

    # ================================================================ history / usage
    def load_history(self) -> None:
        p = self.current
        if p is None:
            return

        def done(jobs: list[Any]) -> None:
            if not self.winfo_exists():
                return
            fill_tree(self.hist_tree, [
                (str(j.id), (thai_datetime(j.created_at), EVENT_LABELS.get(j.event, j.event),
                             STATUS_TEXT.get(j.status, j.status), j.attempts, j.last_error),
                 ("ok",) if j.status == "sent" else (("bad",) if j.status in ("failed", "dead") else ()))
                for j in jobs])

        run_async(lambda: self.manager.outbox.recent(p.id, 200), done, lambda e: show_error(self, e))

    def retry(self) -> None:
        sel = self.hist_tree.selection()
        if not sel:
            show_warning(self, "เลือกรายการในตารางก่อน")
            return
        for iid in sel:
            self.manager.outbox.retry(int(iid))
        self.app.set_message("↻ ส่งใหม่แล้ว จะส่งภายในไม่กี่วินาที")
        self.after(3000, self.load_history)

    def load_usage(self) -> None:
        p = self.current
        if p is None:
            return

        def done(u: dict[str, int]) -> None:
            if not self.winfo_exists():
                return
            max_calls = p.setting("max_calls_per_day") or 0
            max_tokens = p.setting("max_tokens_per_month") or 0
            self.usage_label.configure(text=(
                f"วันนี้: {u['day_calls']:,} ครั้ง (เพดาน {int(max_calls):,})  •  {u['day_tokens']:,} token\n"
                f"เดือนนี้: {u['month_calls']:,} ครั้ง  •  {u['month_tokens']:,} token (เพดาน {int(max_tokens):,})\n"
                f"   ขาเข้า {u['month_input']:,}  /  ขาออก {u['month_output']:,}"))

        run_async(lambda: self.manager.ai_usage(p.id), done, lambda e: show_error(self, e))


class AskAIDialog(ModalDialog):
    """หน้าต่าง "ถาม AI" ในโปรแกรม (ใช้ปลั๊กอิน AI ที่เปิดอยู่)"""

    def __init__(self, parent: tk.Misc) -> None:
        super().__init__(parent, "ถาม AI", padding=C.PAD_L)
        self.resizable(True, True)
        manager = get_manager()
        self.ai = manager.active_ai() if manager else None
        name = self.ai.name if self.ai else "ยังไม่ได้เปิดปลั๊กอิน AI"
        tb.Label(self.body, text=f"🤖 {name}", font=FONTS.large).pack(anchor="w")
        tb.Label(self.body, text="ตัวอย่าง: \"เมื่อวานกับวันนี้ ลาเต้ขายต่างกันเท่าไร\", \"เดือนนี้ควรสั่งของอะไรเพิ่ม\"",
                 font=FONTS.small, foreground=C.COLOR_MUTED).pack(anchor="w", pady=(0, C.PAD_S))
        row = tb.Frame(self.body)
        row.pack(fill="x")
        self.q = tk.StringVar()
        self.entry = tb.Entry(row, textvariable=self.q, font=FONTS.body, width=60)
        self.entry.pack(side="left", fill="x", expand=True)
        self.btn = tb.Button(row, text="ถาม (Enter)", bootstyle="success", command=self.ask)
        self.btn.pack(side="left", padx=(C.PAD_S, 0))
        self.answer = tk.Text(self.body, wrap="word", font=FONTS.body, height=16, width=72, relief="flat",
                              padx=C.PAD_S, pady=C.PAD_S)
        self.answer.pack(fill="both", expand=True, pady=(C.PAD_S, 0))
        tb.Button(self.body, text="ปิด (Esc)", bootstyle="light", command=self.cancel).pack(anchor="e",
                                                                                         pady=(C.PAD_S, 0))
        self.entry.bind("<Return>", lambda e: self.ask())
        if self.ai is None:
            self._show("ยังไม่ได้เปิดปลั๊กอิน AI\nไปที่เมนู ปลั๊กอิน → จัดการปลั๊กอิน → เลือก AI → ใส่คีย์ → ทดสอบ → เปิดใช้")
            self.btn.configure(state="disabled")
        self.after(50, self.entry.focus_set)

    def _show(self, text: str) -> None:
        self.answer.configure(state="normal")
        self.answer.delete("1.0", "end")
        self.answer.insert("1.0", text)
        self.answer.configure(state="disabled")

    def ask(self) -> None:
        question = self.q.get().strip()
        if not question or self.ai is None:
            return
        self.btn.configure(state="disabled")
        self._show("⏳ กำลังถาม AI…")
        ai = self.ai

        def done(text: str) -> None:
            if self.winfo_exists():
                self.btn.configure(state="normal")
                self._show(text)

        def fail(exc: BaseException) -> None:
            if self.winfo_exists():
                self.btn.configure(state="normal")
                self._show("⚠️ " + _err_text(exc))

        run_async(lambda: ai.ask(question, purpose="app"), done, fail)  # type: ignore[attr-defined]
