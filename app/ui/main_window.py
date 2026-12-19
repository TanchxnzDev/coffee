"""หน้าต่างหลัก: เมนูบาร์ด้านบน + พื้นที่หน้าจอ + แถบสถานะ (สถานะ DB/จอลูกค้า อยู่มุมล่าง)"""
from __future__ import annotations

import logging
import tkinter as tk
from collections.abc import Callable
from datetime import datetime
from typing import Any

import ttkbootstrap as tb

from app import constants as C
from app.config import AppConfig
from app.database import get_db
from app.models import product as product_model
from app.models.user import User
from app.ui.common import BaseScreen, ask_yes_no, run_async, show_error, show_info, show_warning
from app.ui.theme import FONTS

log = logging.getLogger(__name__)

# (key, ป้าย, คีย์ลัด, admin เท่านั้น)
NAV_ITEMS: list[tuple[str, str, str, bool]] = [
    ("order", "🛒 ขายหน้าร้าน", "Ctrl+1", False),
    ("products", "📋 จัดการเมนู", "Ctrl+2", True),
    ("stock", "📦 สต็อก", "Ctrl+3", False),
    ("stockcount", "✅ ตรวจนับสต็อก", "Ctrl+4", False),
    ("reports", "📊 รายงาน", "Ctrl+5", True),
    ("settings", "⚙️ ตั้งค่า", "Ctrl+6", True),
    ("plugins", "🔌 ปลั๊กอิน", "Ctrl+7", True),
]

SHORTCUTS_TEXT = """หน้าขาย
  F2  ช่องสแกนบาร์โค้ด        F3  ค้นหาเมนู
  F4  ชำระเงิน                F5  พักบิล
  F6  เรียกบิลพัก             F8  ยกเลิกบิล
  ↑/↓ เลือกรายการ   + / −  จำนวน   Delete  ลบรายการ
  Esc กลับช่องสแกน

หน้าชำระเงิน
  F1 เงินสด   F2 QR พร้อมเพย์   F3 บัตร   Enter ยืนยัน

ทั่วไป
  Ctrl+1 … Ctrl+6  สลับหน้า     Esc  กลับหน้าขาย
  F11  เปิด/ปิดจอลูกค้า"""


class MainWindow(tb.Frame):
    def __init__(self, master: tk.Misc, cfg: AppConfig, user: User, on_logout: Callable[[], None],
                 on_exit: Callable[..., None]) -> None:
        super().__init__(master)
        self.cfg = cfg
        from app.models import setting as _setting

        _setting.set_current_user(user.id)   # model ที่บันทึก audit เองจะรู้ว่าใครเป็นคนทำ
        self.user = user
        self.on_logout = on_logout
        self.on_exit = on_exit
        self.screens: dict[str, BaseScreen] = {}
        self.current_key: str | None = None
        self.customer_display: Any = None
        self.locked = False
        self._lock_overlay: Any = None
        self.on_check_update: Callable[[], None] = lambda: None

        self.columnconfigure(0, weight=1)
        self.rowconfigure(0, weight=1)
        self._build_menubar()
        self.container = tb.Frame(self)
        self.container.grid(row=0, column=0, sticky="nsew")
        self.container.rowconfigure(0, weight=1)
        self.container.columnconfigure(0, weight=1)
        self._build_statusbar()
        self._bind_keys()
        self.show("order")
        if cfg.display.enabled:
            self.after(400, self.open_customer_display)
        self.after(300, self._poll_db)
        self.after(1000, self._tick)
        self.after(800, self._refresh_alerts)
        from app.ui.lock_screen import IdleWatcher

        self.idle = IdleWatcher(self)

    # ------------------------------------------------------------ menubar
    def allowed(self, key: str) -> bool:
        return any(k == key and (not admin or self.user.is_admin) for k, _, _, admin in NAV_ITEMS)

    def _build_menubar(self) -> None:
        top = self.winfo_toplevel()
        mb = tk.Menu(top, tearoff=False)
        self.menubar = mb

        m_file = tk.Menu(mb, tearoff=False)
        if self.user.is_admin:
            m_file.add_command(label="สำรองข้อมูล...", command=lambda: self._settings_tab(3))
            m_file.add_separator()
        m_file.add_command(label="ล็อกหน้าจอ", accelerator="Ctrl+L", command=lambda: self.lock(auto=False))
        m_file.add_command(label="ออกจากระบบ", command=self.logout)
        m_file.add_command(label="ปิดร้าน (สรุปยอด + สำรองข้อมูล)", command=lambda: self.on_exit(True))
        m_file.add_command(label="ออกจากโปรแกรม", command=lambda: self.on_exit(False))
        mb.add_cascade(label="ไฟล์", menu=m_file)

        m_sale = tk.Menu(mb, tearoff=False)
        m_sale.add_command(label="หน้าขาย", accelerator="Ctrl+1", command=lambda: self.show("order"))
        m_sale.add_separator()
        m_sale.add_command(label="ชำระเงิน", accelerator="F4", command=lambda: self._order_action("checkout"))
        m_sale.add_command(label="พักบิล", accelerator="F5", command=lambda: self._order_action("hold"))
        m_sale.add_command(label="เรียกบิลพัก", accelerator="F6", command=lambda: self._order_action("recall"))
        m_sale.add_command(label="ยกเลิกบิล", accelerator="F8", command=lambda: self._order_action("cancel_bill"))
        m_sale.add_separator()
        m_sale.add_command(label="เปิด/ปิดจอลูกค้า", accelerator="F11", command=self.toggle_customer_display)
        mb.add_cascade(label="ขาย", menu=m_sale)

        if self.user.is_admin:
            m_prod = tk.Menu(mb, tearoff=False)
            m_prod.add_command(label="จัดการเมนู", accelerator="Ctrl+2", command=lambda: self.show("products"))
            mb.add_cascade(label="สินค้า", menu=m_prod)

        m_stock = tk.Menu(mb, tearoff=False)
        m_stock.add_command(label="สต็อก (รับเข้า/เบิก/ปรับยอด)", accelerator="Ctrl+3",
                            command=lambda: self.show("stock"))
        m_stock.add_command(label="ตรวจนับสต็อก", accelerator="Ctrl+4", command=lambda: self.show("stockcount"))
        mb.add_cascade(label="สต็อก", menu=m_stock)

        if self.user.is_admin:
            m_rep = tk.Menu(mb, tearoff=False)
            m_rep.add_command(label="รายงานยอดขาย", accelerator="Ctrl+5", command=lambda: self.show("reports"))
            m_rep.add_command(label="ความเคลื่อนไหวสต็อก", command=lambda: self._stockcount_tab(1))
            mb.add_cascade(label="รายงาน", menu=m_rep)

            m_set = tk.Menu(mb, tearoff=False)
            for i, label in enumerate(("ข้อมูลร้าน / ใบเสร็จ / พร้อมเพย์", "ฐานข้อมูล", "เสียง", "สำรองข้อมูล",
                                       "ผู้ใช้และสิทธิ์", "จอลูกค้า")):
                m_set.add_command(label=label, accelerator="Ctrl+6" if i == 0 else "",
                                  command=lambda n=i: self._settings_tab(n))
            mb.add_cascade(label="ตั้งค่า", menu=m_set)

        if self.user.is_admin:
            m_plug = tk.Menu(mb, tearoff=False)
            m_plug.add_command(label="จัดการปลั๊กอิน", accelerator="Ctrl+7", command=lambda: self.show("plugins"))
            m_plug.add_command(label="ถาม AI...", command=self.ask_ai)
            mb.add_cascade(label="ปลั๊กอิน", menu=m_plug)

        m_help = tk.Menu(mb, tearoff=False)
        m_help.add_command(label="คีย์ลัด", command=lambda: show_info(self, SHORTCUTS_TEXT, "คีย์ลัด"))
        m_help.add_command(label="ตรวจหาอัปเดต", command=lambda: self.on_check_update())
        m_help.add_command(label="เกี่ยวกับโปรแกรม",
                           command=lambda: show_info(self, f"{C.APP_NAME} v{C.APP_VERSION}\n{self.cfg.shop.name}",
                                                     "เกี่ยวกับ"))
        mb.add_cascade(label="ช่วยเหลือ", menu=m_help)
        top.configure(menu=mb)

    def _build_statusbar(self) -> None:
        bar = tb.Frame(self, padding=(C.PAD_S, 4), bootstyle="dark")
        bar.grid(row=1, column=0, sticky="ew")
        self.db_label = tb.Label(bar, text="● กำลังตรวจสอบฐานข้อมูล...", font=FONTS.small,
                                 bootstyle="inverse-dark")
        self.db_label.pack(side="left")
        self.display_label = tb.Label(bar, text="", font=FONTS.small, bootstyle="inverse-dark", cursor="hand2")
        self.display_label.pack(side="left", padx=(C.PAD_L, 0))
        self.plugin_label = tb.Label(bar, text="", font=FONTS.small, bootstyle="inverse-dark", cursor="hand2")
        self.plugin_label.pack(side="left", padx=(C.PAD_L, 0))
        self.plugin_label.bind("<Button-1>", lambda e: self.show("plugins") if self.user.is_admin else None)
        self.display_label.bind("<Button-1>", lambda e: self.toggle_customer_display())
        self.msg_label = tb.Label(bar, text="", font=FONTS.small, bootstyle="inverse-dark")
        self.msg_label.pack(side="left", padx=C.PAD_L)
        self.clock_label = tb.Label(bar, text="", font=FONTS.small, bootstyle="inverse-dark")
        self.clock_label.pack(side="right")
        tb.Label(bar, text=f"👤 {self.user.display_name} ({C.ROLES[self.user.role]})", font=FONTS.small,
                 bootstyle="inverse-dark").pack(side="right", padx=C.PAD_L)
        from app import station

        if station.current_name():
            tb.Label(bar, text=f"🖳 {station.current_name()}", font=FONTS.small,
                     bootstyle="inverse-dark").pack(side="right")
        self._render_display_status()

    # ------------------------------------------------------------ navigation
    def _create_screen(self, key: str) -> BaseScreen:
        # import ตอนใช้ เพื่อให้เปิดแอปเร็ว
        if key == "order":
            from app.ui.order_screen import OrderScreen as S
        elif key == "products":
            from app.ui.product_screen import ProductScreen as S  # type: ignore[assignment]
        elif key == "stock":
            from app.ui.stock_screen import StockScreen as S  # type: ignore[assignment]
        elif key == "stockcount":
            from app.ui.stock_count_screen import StockCountScreen as S  # type: ignore[assignment]
        elif key == "reports":
            from app.ui.report_screen import ReportScreen as S  # type: ignore[assignment]
        elif key == "plugins":
            from app.ui.plugin_screen import PluginScreen as S  # type: ignore[assignment]
        elif key == "settings":
            from app.ui.settings_screen import SettingsScreen as S  # type: ignore[assignment]
        else:
            raise KeyError(key)
        screen = S(self.container, self)
        screen.grid(row=0, column=0, sticky="nsew")
        return screen

    def show(self, key: str) -> None:
        if not self.allowed(key):
            show_warning(self, "หน้านี้สำหรับผู้ดูแลระบบเท่านั้น")
            return
        if key not in self.screens:
            try:
                self.screens[key] = self._create_screen(key)
            except Exception as exc:
                log.exception("cannot open screen %s", key)
                show_error(self, exc)
                return
        screen = self.screens[key]
        screen.tkraise()
        self.current_key = key
        try:
            screen.on_show()
        except Exception as exc:
            log.exception("on_show failed for %s", key)
            show_error(self, exc)

    def go_home(self) -> None:
        self.show("order")

    @property
    def current(self) -> BaseScreen | None:
        return self.screens.get(self.current_key or "")

    def _order_action(self, name: str) -> None:
        self.show("order")
        getattr(self.screens["order"], name)()

    def _settings_tab(self, index: int) -> None:
        self.show("settings")
        s = self.screens.get("settings")
        if s is not None and self.current_key == "settings":
            s.nb.select(index)  # type: ignore[attr-defined]

    def _stockcount_tab(self, index: int) -> None:
        self.show("stockcount")
        s = self.screens.get("stockcount")
        if s is not None and self.current_key == "stockcount":
            s.nb.select(index)  # type: ignore[attr-defined]

    def logout(self) -> None:
        order = self.screens.get("order")
        if order is not None and hasattr(order, "has_open_cart") and order.has_open_cart():  # type: ignore[attr-defined]
            if not ask_yes_no(self, "ยังมีสินค้าในบิลที่ยังไม่ชำระ\nระบบเก็บตะกร้าไว้ให้ จะถามให้กู้คืนตอนเข้าสู่ระบบครั้งถัดไป\nต้องการออกจากระบบหรือไม่?",
                              danger=True):
                return
        self.on_logout()

    # ------------------------------------------------------------ lock
    def lock(self, auto: bool = False) -> None:
        if self.locked:
            return
        from app.models import setting
        from app.ui.lock_screen import LockOverlay

        self.locked = True
        try:
            self.winfo_toplevel().configure(menu="")   # ซ่อนเมนูบาร์ระหว่างล็อก
        except tk.TclError:
            pass
        self._lock_overlay = LockOverlay(self, auto)
        setting.audit(self.user.id, "lock_auto" if auto else "lock")

    def unlock(self) -> None:
        if self._lock_overlay is not None:
            self._lock_overlay.destroy()
            self._lock_overlay = None
        self.locked = False
        self.idle.touch()
        try:
            self.winfo_toplevel().configure(menu=self.menubar)
        except tk.TclError:
            pass
        cur = self.current
        if cur is not None and hasattr(cur, "focus_scan"):
            cur.focus_scan()  # type: ignore[attr-defined]

    def teardown(self) -> None:
        from app.models import setting as _setting

        _setting.set_current_user(None)
        self._teardown_rest()

    def _teardown_rest(self) -> None:
        """เรียกก่อนทำลายหน้าต่างหลัก (logout): ปลดคีย์ลัด, เมนูบาร์, จอลูกค้า"""
        self.idle.stop()
        self.unbind_all_keys()
        self.close_customer_display()
        try:
            self.winfo_toplevel().configure(menu="")
            self.menubar.destroy()
        except tk.TclError:
            pass

    # ------------------------------------------------------------ customer display
    def open_customer_display(self) -> None:
        if self.customer_display is not None:
            return
        from app.ui.customer_display import CustomerDisplay
        try:
            self.customer_display = CustomerDisplay(self.winfo_toplevel(), self.cfg,
                                                    on_closed=self._display_closed)
        except Exception as exc:
            log.exception("cannot open customer display")
            show_error(self, exc)
            return
        order = self.screens.get("order")
        if order is not None:
            order.publish_cart()  # type: ignore[attr-defined]
        self._render_display_status()

    def close_customer_display(self) -> None:
        if self.customer_display is not None:
            self.customer_display.close()
        self.customer_display = None
        self._render_display_status()

    def _display_closed(self) -> None:
        self.customer_display = None
        if self.winfo_exists():
            self._render_display_status()

    def toggle_customer_display(self) -> None:
        if self.customer_display is None:
            self.open_customer_display()
        else:
            self.close_customer_display()

    def _render_display_status(self) -> None:
        if not hasattr(self, "display_label"):
            return
        if self.customer_display is not None:
            self.display_label.configure(text=f"🖥 จอลูกค้า: เปิด ({self.customer_display.where})",
                                         foreground="#b8f5c8")
        else:
            self.display_label.configure(text="🖥 จอลูกค้า: ปิด (F11)", foreground="#cccccc")

    # ------------------------------------------------------------ keys
    def _bind_keys(self) -> None:
        top = self.winfo_toplevel()
        self._bindings: list[tuple[str, str]] = []
        for i, (key, *_rest) in enumerate(NAV_ITEMS, start=1):
            self._bind(top, f"<Control-Key-{i}>", lambda e, k=key: None if self.locked else (self.show(k), "break")[1])
        self._bind(top, "<Escape>", self._on_escape)
        self._bind(top, "<F11>", lambda e: None if self.locked else (self.toggle_customer_display(), "break")[1])
        self._bind(top, "<Control-l>", lambda e: (self.lock(auto=False), "break")[1])

    def _bind(self, widget: tk.Misc, seq: str, fn: Callable[[tk.Event], object]) -> None:
        funcid = widget.bind(seq, fn, add="+")
        self._bindings.append((seq, funcid))

    def unbind_all_keys(self) -> None:
        top = self.winfo_toplevel()
        for seq, funcid in self._bindings:
            try:
                top.unbind(seq, funcid)
            except tk.TclError:
                pass
        for s in self.screens.values():
            if hasattr(s, "unbind_keys"):
                s.unbind_keys()  # type: ignore[attr-defined]

    def _on_escape(self, event: tk.Event) -> None:
        # Esc ใน dialog ถูกจัดการโดย dialog เอง (ไม่ใช่ toplevel หลัก)
        if self.locked or event.widget.winfo_toplevel() is not self.winfo_toplevel():
            return
        cur = self.current
        if cur is not None and cur.on_escape():
            return
        if self.current_key != "order":
            self.go_home()

    # ------------------------------------------------------------ status
    def set_message(self, text: str, ms: int = 4000) -> None:
        self.msg_label.configure(text=text)
        if ms:
            self.after(ms, lambda: self.msg_label.configure(text="") if self.msg_label.winfo_exists() else None)

    def _poll_db(self) -> None:
        if not self.winfo_exists():
            return
        from app.plugins.manager import get_manager

        def work() -> tuple[bool, int, int]:
            ok = get_db().ping()
            manager = get_manager()
            if not ok or manager is None:
                return ok, 0, 0
            return ok, len(manager.enabled_plugins()), manager.outbox.pending_count()

        def done(res: tuple[bool, int, int]) -> None:
            if not self.winfo_exists():
                return
            ok, active, pending = res
            if ok:
                d = self.cfg.database
                self.db_label.configure(text=f"● ฐานข้อมูล: เชื่อมต่อแล้ว ({d.host}/{d.name})", foreground="#b8f5c8")
                self._db_down_since = None
                self._db_down_sent = False
                text = f"🔌 ปลั๊กอิน {active} ทำงาน" + (f" • รอส่ง {pending}" if pending else "") if active else ""
                self.plugin_label.configure(text=text)
            else:
                self.db_label.configure(text="● ฐานข้อมูล: ขาดการเชื่อมต่อ — กำลังลองใหม่ (ตรวจสอบ XAMPP)",
                                        foreground="#ffd0d0")
                self._check_db_down()
            self.after(C.DB_STATUS_POLL_MS, self._poll_db)

        run_async(work, done, lambda e: done((False, 0, 0)))

    def _check_db_down(self) -> None:
        """DB หลุดเกิน 5 นาที → แจ้งเจ้าของผ่านปลั๊กอิน (ครั้งเดียวต่อการหลุด)"""
        import time

        from app.services.events import hub

        now = time.monotonic()
        if getattr(self, "_db_down_since", None) is None:
            self._db_down_since = now
            return
        if not getattr(self, "_db_down_sent", False) and now - self._db_down_since >= 300:
            self._db_down_sent = True
            hub.emit("system.db_down", minutes=int((now - self._db_down_since) // 60))

    def ask_ai(self) -> None:
        from app.ui.plugin_screen import AskAIDialog

        AskAIDialog(self).show()

    def _tick(self) -> None:
        if not self.winfo_exists():
            return
        now = datetime.now()
        self.clock_label.configure(text=now.strftime("%d/%m/") + str(now.year + 543) + now.strftime("  %H:%M:%S"))
        self.after(1000, self._tick)

    def _refresh_alerts(self) -> None:
        """แจ้งเตือนในแถบสถานะ: สินค้าใกล้หมด + ถึงรอบตรวจนับ"""
        from app.models import stock_count

        def work() -> tuple[list[product_model.Product], int]:
            return product_model.low_stock(), len(stock_count.due_products())

        def done(res: tuple[list[product_model.Product], int]) -> None:
            if not self.winfo_exists():
                return
            low, due = res
            parts = []
            if due:
                parts.append(f"✅ ถึงรอบตรวจนับ {due} รายการ")
            if low:
                names = ", ".join(p.name for p in low[:4]) + (" ..." if len(low) > 4 else "")
                parts.append(f"⚠️ ใกล้หมด {len(low)}: {names}")
            if parts:
                self.set_message("   •   ".join(parts), ms=0)

        run_async(work, done)

    def refresh_alerts(self) -> None:
        self.after(100, self._refresh_alerts)

