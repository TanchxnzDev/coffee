"""Coffee POS — จุดเริ่มต้นโปรแกรม

ลำดับ: log → config → หน้าต่าง → ต่อฐานข้อมูล (ไม่ได้ = เปิดหน้าตั้งค่า DB) → สร้างตาราง → login → หน้าหลัก
ปิดโปรแกรม: สำรองข้อมูลอัตโนมัติวันละครั้ง (ถ้าเปิดไว้)
"""
from __future__ import annotations

import logging
import sys
from pathlib import Path
import tkinter as tk
from datetime import date, datetime

import ttkbootstrap as tb

from app import constants as C
from app.config import AppConfig
from app.database import get_db, init_db
from app.errors import AppError, DBConnectionError, friendly_message
from app import migrations, station
from app.models import seed, setting
from app.models import user as user_model
from app.models.user import User
from app.plugins.manager import get_manager, init_manager
from app.services import sound as sound_service
from app.services.events import hub
from app.ui.common import Dispatcher, ModalDialog, ask_yes_no, run_async, show_error, show_info, show_warning
from app.ui.db_settings_dialog import DbSettingsDialog
from app.ui.login_window import LoginFrame
from app.ui.main_window import MainWindow
from app.ui.theme import FONTS, setup_theme
from app.utils import backup
from app.utils.formatting import set_currency
from app.utils.logger import setup_logging

log = logging.getLogger("main")


class App:
    def __init__(self, root: tb.Window, cfg: AppConfig) -> None:
        self.root = root
        self.cfg = cfg
        self.view: tk.Widget | None = None
        self.main: MainWindow | None = None
        root.protocol("WM_DELETE_WINDOW", lambda: self.exit(False))

    # ------------------------------------------------------------ startup
    def _set_view(self, widget: tk.Widget) -> None:
        if self.view is not None:
            self.view.destroy()
        self.view = widget
        widget.pack(fill="both", expand=True)

    def start(self) -> None:
        splash = tb.Frame(self.root)
        tb.Label(splash, text="☕ กำลังเชื่อมต่อฐานข้อมูล...", font=FONTS.title).place(relx=.5, rely=.45,
                                                                                    anchor="center")
        self._set_view(splash)
        self.root.update()
        self.connect()

    def _sync_shop_info(self) -> None:
        """ข้อมูลร้าน/ภาษีใช้ค่าจากฐานข้อมูล (ตรงกันทุกเครื่อง) — ครั้งแรกคัดลอกจาก config.ini ขึ้นไป"""
        from app.models import shop_info

        try:
            if shop_info.sync(self.cfg.shop):
                self.cfg.save()
        except Exception:
            log.warning("shop info sync failed", exc_info=True)

    def connect(self) -> None:
        message = ""
        while True:
            try:
                init_db(self.cfg.database, self.cfg.get_db_password())
                get_db().init_schema()
                seed.seed_if_empty()
                station.register(self.cfg)
                self._sync_shop_info()
                setting.purge_old_audit()   # เก็บ audit ตามระยะที่ตั้ง (ค่าเริ่ม 3 ปี)
                break
            except (DBConnectionError, ValueError) as exc:
                message = exc.message if isinstance(exc, AppError) else str(exc)
            except Exception as exc:
                log.exception("startup failed")
                message = friendly_message(exc)
            if DbSettingsDialog(self.root, self.cfg, message).show():
                continue
            if not ask_yes_no(self.root, f"{message}\n\nลองเชื่อมต่อใหม่อีกครั้ง?", yes="ลองใหม่", no="ออกจากโปรแกรม"):
                self.root.destroy()
                return
        versions = station.check_versions(migrations.LATEST)
        if versions.block:
            show_error(self.root, versions.block, "ต้องอัปเดตโปรแกรม")
            self.root.destroy()
            return
        self.start_plugins()
        self.show_login()
        if versions.warn:
            self.root.after(500, lambda: show_warning(self.root, versions.warn, "มีเวอร์ชันใหม่"))
        self.root.after(1500, self.check_update)

    def start_plugins(self) -> None:
        """ปลั๊กอินพังต้องไม่ทำให้เปิดโปรแกรมไม่ได้"""
        try:
            init_manager(self.cfg).start()
        except Exception:
            log.exception("plugin manager failed to start")

    # ------------------------------------------------------------ login/logout
    def show_login(self) -> None:
        self.main = None
        first_run = False
        try:
            users = user_model.list_all()   # ไม่ตรวจรหัสตรงนี้ (ช้า) — ดูจากธงบังคับเปลี่ยนรหัสแทน
            first_run = len(users) == 1 and users[0].must_change_password
        except Exception:
            pass
        self._set_view(LoginFrame(self.root, self.cfg, self.on_login, first_run))

    def on_login(self, user: User, default_password: bool) -> None:
        log.info("Login: %s (%s)", user.username, user.role)
        setting.audit(user.id, "login")
        self.main = MainWindow(self.root, self.cfg, user, self.logout, self.exit)
        self.main.on_check_update = lambda: self.check_update(manual=True)
        self._set_view(self.main)

    def logout(self) -> None:
        if self.main is not None:
            setting.audit(self.main.user.id, "logout")
            self.main.teardown()
        self.show_login()

    # ------------------------------------------------------------ update
    def check_update(self, manual: bool = False) -> None:
        """เช็กโฟลเดอร์อัปเดตในร้าน (ตั้งที่ ตั้งค่า → ฐานข้อมูล) — มีเวอร์ชันใหม่ → สำรองข้อมูล → เปิดตัวติดตั้ง"""
        from app.utils import updates

        info = updates.check(self.cfg.app.update_dir)
        if info is None:
            if manual:
                text = ("ยังไม่ได้ตั้งโฟลเดอร์อัปเดต (ตั้งค่า → ฐานข้อมูล)" if not self.cfg.app.update_dir
                        else f"ใช้เวอร์ชันล่าสุดอยู่แล้ว ({C.APP_VERSION})")
                show_info(self.root, text, "ตรวจหาอัปเดต")
            return
        if self.main is not None and getattr(self.main.screens.get("order"), "has_open_cart", lambda: False)():
            if not info.force and not manual:
                return  # กำลังขายอยู่ ไม่ขัดจังหวะ — เช็กใหม่ตอนเปิดครั้งหน้า
        if info.error:   # checksum ไม่ตรง/ไม่มี → ไม่ติดตั้งเด็ดขาด (บังคับอัปเดตก็ไม่ติดตั้ง)
            log.warning("update %s rejected: %s", info.version, info.error)
            show_warning(self.root, f"พบเวอร์ชัน {info.version} แต่ไม่ผ่านการตรวจสอบ\n\n{info.error}", "ไม่ติดตั้งอัปเดต")
            return
        msg = (f"มีเวอร์ชันใหม่ {info.version} (เครื่องนี้ {C.APP_VERSION})\n\n{info.notes}\n\n"
               "ระบบจะสำรองข้อมูลก่อน แล้วเปิดตัวติดตั้ง และปิดโปรแกรมนี้")
        if info.force:
            if not ask_yes_no(self.root, msg + "\n\n(เวอร์ชันนี้จำเป็นต้องอัปเดต)", "ต้องอัปเดต",
                              yes="อัปเดตตอนนี้", no="ปิดโปรแกรม"):
                self._quit()
                return
        elif not ask_yes_no(self.root, msg, "มีเวอร์ชันใหม่", yes="อัปเดตตอนนี้", no="ไว้ทีหลัง"):
            return
        self._run_update(info)

    def _run_update(self, info: object) -> None:
        import os

        dlg = ModalDialog(self.root, "อัปเดตโปรแกรม")
        tb.Label(dlg.body, text="⏳ กำลังสำรองข้อมูลก่อนอัปเดต...", font=FONTS.large).pack(padx=C.PAD_L, pady=C.PAD_L)
        dlg.protocol("WM_DELETE_WINDOW", lambda: None)

        def done(_: object) -> None:
            from app.utils import updates

            problem = updates.verify(info)  # type: ignore[arg-type]   # ตรวจซ้ำก่อนรัน (ไฟล์อาจถูกเปลี่ยนระหว่างรอ)
            if problem:
                dlg.destroy()
                show_warning(self.root, problem, "ไม่ติดตั้งอัปเดต")
                return
            try:
                os.startfile(str(info.installer))  # type: ignore[attr-defined]
            except OSError as exc:
                dlg.destroy()
                show_error(self.root, f"เปิดตัวติดตั้งไม่ได้\n{exc}")
                return
            self._quit()

        def fail(exc: BaseException) -> None:
            dlg.destroy()
            show_error(self.root, exc, "สำรองข้อมูลก่อนอัปเดตไม่สำเร็จ — ยกเลิกการอัปเดต")

        self.root.after(100, lambda: run_async(lambda: backup.backup_now(self.cfg, "before_update"), done, fail))
        dlg.show()

    # ------------------------------------------------------------ exit / ปิดร้าน
    def exit(self, close_day: bool = False) -> None:
        """close_day=True = "ปิดร้าน": ส่งสรุปยอดผ่านปลั๊กอิน + สำรองข้อมูลเสมอ
        close_day=False = ออกจากโปรแกรมเฉย ๆ: สำรองข้อมูลวันละครั้งตามเดิม ไม่ส่งสรุป"""
        if self.main is not None:
            order = self.main.screens.get("order")
            if order is not None and getattr(order, "has_open_cart", lambda: False)():
                if not ask_yes_no(self.root, "ยังมีบิลที่ยังไม่ชำระ ต้องการปิดโปรแกรมหรือไม่?\n(ระบบเก็บตะกร้าไว้ให้กู้คืนตอนเปิดครั้งหน้า — หรือกดพักบิลไว้ก่อนก็ได้)",
                                  yes="ปิดโปรแกรม", no="กลับไปขาย", danger=True):
                    return
        if close_day:
            if not ask_yes_no(self.root, "ปิดร้านวันนี้?\n\nระบบจะส่งสรุปยอดผ่านปลั๊กอินที่เปิดไว้ (Telegram/LINE/Google Sheet)"
                                         "\nและสำรองข้อมูล แล้วปิดโปรแกรม", yes="ปิดร้าน", no="ยกเลิก"):
                return
            self._closing(close_day=True, do_backup=True)
        elif self.cfg.backup.auto_backup and self._need_backup():
            self._closing(close_day=False, do_backup=True)
        else:
            self._quit()

    def _need_backup(self) -> bool:
        try:
            last = setting.get("last_backup_at") or ""
            return not last.startswith(date.today().isoformat())
        except Exception:
            return False  # DB ใช้ไม่ได้ ก็ backup ไม่ได้อยู่แล้ว

    def _quit(self) -> None:
        manager = get_manager()
        if manager is not None:
            manager.stop()
        self.root.destroy()

    def _closing(self, close_day: bool, do_backup: bool) -> None:
        dlg = ModalDialog(self.root, "ปิดร้าน" if close_day else "ปิดโปรแกรม")
        text = "⏳ กำลังสรุปยอด ส่งแจ้งเตือน และสำรองข้อมูล..." if close_day else "⏳ กำลังสำรองข้อมูลประจำวัน..."
        tb.Label(dlg.body, text=text + "\nกรุณารอสักครู่", font=FONTS.large, justify="center").pack(
            padx=C.PAD_L, pady=C.PAD_L)
        bar = tb.Progressbar(dlg.body, mode="indeterminate", length=320, bootstyle="success")
        bar.pack(pady=(0, C.PAD_M))
        bar.start(12)
        dlg.protocol("WM_DELETE_WINDOW", lambda: None)
        dlg.unbind("<Escape>")
        manager = get_manager()

        def work() -> object:
            if close_day:
                hub.emit("day.closed")
            path = None
            if do_backup and self.cfg.backup.auto_backup or close_day:
                path = backup.backup_now(self.cfg, "close" if close_day else "daily")
                try:
                    setting.set("last_backup_at", datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
                except Exception:
                    log.warning("cannot save last_backup_at", exc_info=True)
            if manager is not None and manager.enabled_plugins():
                manager.outbox.flush(timeout=25)   # ให้สรุปยอด/backup ขึ้น cloud ก่อนปิด (ไม่ทันก็ส่งตอนเปิดครั้งหน้า)
            return path

        def done(path: object) -> None:
            log.info("Closing done (close_day=%s, backup=%s)", close_day, path)
            self._quit()

        def fail(exc: BaseException) -> None:
            dlg.destroy()
            show_error(self.root, exc, "สำรองข้อมูลไม่สำเร็จ")
            if ask_yes_no(self.root, "ปิดโปรแกรมโดยไม่สำรองข้อมูลหรือไม่?", yes="ปิดเลย", no="ไม่ปิด"):
                self._quit()

        self.root.after(100, lambda: run_async(work, done, fail))
        dlg.show()


def load_config() -> tuple[AppConfig, str]:
    """อ่าน config.ini ถ้าไฟล์เสีย: เก็บไฟล์เดิมไว้เป็น .broken แล้วใช้ค่าเริ่มต้น (ไม่ให้แอปเปิดไม่ขึ้น)"""
    try:
        return AppConfig.load(), ""
    except Exception:
        log.exception("config.ini is broken")
        broken = C.CONFIG_PATH.with_name(f"config.ini.broken-{datetime.now():%Y%m%d%H%M%S}")
        try:
            C.CONFIG_PATH.replace(broken)
        except OSError:
            pass
        return AppConfig.load(), (f"ไฟล์ตั้งค่า config.ini เสีย ระบบใช้ค่าเริ่มต้นแทน\n"
                                  f"ไฟล์เดิมเก็บไว้ที่ {broken.name}")


def main() -> int:
    setup_logging()
    log.info("===== %s v%s starting =====", C.APP_NAME, C.APP_VERSION)
    cfg, config_warning = load_config()
    set_currency(cfg.shop.currency)
    sound_service.player.configure(cfg.app.sound_enabled, cfg.app.sound_volume)
    if not all((C.SOUNDS_DIR / f"{n}.wav").exists() for n in sound_service.PATTERNS):
        try:
            sound_service.generate_assets()
        except OSError:
            log.warning("cannot write sound assets (read-only?)")

    root = tb.Window(title=f"{C.APP_NAME} — {cfg.shop.name}", themename=C.THEME, size=(1280, 800),
                     minsize=(1024, 680))
    try:
        root.iconbitmap(str(C.ICON_PATH))
    except tk.TclError:
        pass
    setup_theme(root)
    Dispatcher(root)
    try:
        root.state("zoomed")
    except tk.TclError:
        pass

    # error ใน callback ของ Tk → แสดงข้อความไทย + log ไม่ crash เงียบ
    def report_callback_exception(exc_type, exc, tb_):  # type: ignore[no-untyped-def]
        log.error("Tk callback error", exc_info=(exc_type, exc, tb_))
        try:
            show_error(root, exc)
        except Exception:
            pass

    root.report_callback_exception = report_callback_exception  # type: ignore[method-assign]

    app = App(root, cfg)
    if config_warning:
        root.after(100, lambda: show_warning(root, config_warning))
    root.after(50 if not config_warning else 200, app.start)
    root.mainloop()
    log.info("===== exit =====")
    return 0


def selfcheck() -> int:
    """coffee-pos.exe --selfcheck : ตรวจว่า library ของปลั๊กอินถูกแพ็คมาครบ (ใช้ทดสอบบนเครื่องสะอาด)
    ผลลัพธ์เขียนที่ logs/selfcheck.txt"""
    import importlib

    lines = []
    ok = True
    for mod in ("ttkbootstrap", "mysql.connector", "keyring", "openpyxl", "PIL", "qrcode", "httpx", "anthropic",
                "openai", "google.genai", "googleapiclient.discovery", "google_auth_oauthlib.flow",
                "app.plugins.channels.telegram", "app.plugins.channels.line", "app.plugins.storage.google_drive",
                "app.plugins.ai.claude", "app.plugins.ai.openai_compat", "app.plugins.ai.gemini",
                "app.utils.winprint", "app.utils.tax_invoice_pdf", "app.ui.widgets.tax_invoice_dialog",
                "app.ui.widgets.receipt_view"):
        try:
            importlib.import_module(mod)
            lines.append(f"OK   {mod}")
        except Exception as exc:  # noqa: BLE001
            ok = False
            lines.append(f"FAIL {mod}: {type(exc).__name__}: {exc}")
    try:
        from app.utils import tax_invoice_pdf, winprint

        lines.append(f"{'OK  ' if tax_invoice_pdf.find_edge() else 'WARN'} Microsoft Edge (PDF ใบกำกับภาษี)")
        lines.append(f"INFO default printer: {winprint.default_printer() or '(ไม่มี)'}")
    except Exception as exc:  # noqa: BLE001
        lines.append(f"WARN printer/edge check: {exc}")
    try:
        from googleapiclient.discovery import build_from_document  # noqa: F401
        import googleapiclient.discovery_cache as dc

        docs = Path(dc.__file__).parent / "documents"
        for name in ("drive.v3.json", "sheets.v4.json"):
            exists = (docs / name).exists()
            ok = ok and exists
            lines.append(f"{'OK  ' if exists else 'FAIL'} discovery {name}")
    except Exception as exc:  # noqa: BLE001
        ok = False
        lines.append(f"FAIL discovery docs: {exc}")
    C.LOG_DIR.mkdir(parents=True, exist_ok=True)
    (C.LOG_DIR / "selfcheck.txt").write_text("\n".join(lines) + f"\n\nRESULT: {'PASS' if ok else 'FAIL'}\n",
                                              encoding="utf-8")
    return 0 if ok else 1


def run() -> int:
    """กันทุกกรณี: error ร้ายแรงตอนเปิดโปรแกรม → ข้อความภาษาไทย + log (ไม่โชว์ traceback)"""
    try:
        return main()
    except Exception:
        log.critical("Fatal error", exc_info=True)
        try:
            from tkinter import messagebox
            messagebox.showerror(C.APP_NAME, "โปรแกรมเปิดไม่สำเร็จ\n"
                                             f"รายละเอียดถูกบันทึกไว้ที่ {C.LOG_DIR / 'coffee-pos.log'}\n"
                                             "กรุณาส่งไฟล์นี้ให้ผู้ดูแลระบบ")
        except Exception:
            pass
        return 1


if __name__ == "__main__":
    sys.exit(selfcheck() if "--selfcheck" in sys.argv else run())
