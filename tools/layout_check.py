"""ตรวจ layout จอเล็ก: วางหน้าต่างไว้นอกจอ (มองไม่เห็น) แล้วหาปุ่ม/ช่องกรอกที่หลุดขอบหรือถูกซ่อนเพราะที่ไม่พอ

    python tools/layout_check.py [ความสูงใช้งาน=697] [กว้าง=1366] [scale=1.0]
    697 = จอ 768 - taskbar 40 - title bar 31   (ใช้ฐานข้อมูลทดสอบ coffee_pos_test)
    scale = จำลอง Windows display scaling (1.25 = 125%: ตัวอักษรใหญ่ขึ้นเหมือนเครื่องจริง)
      ตัวอย่าง 1920x1080 @125%:  python tools/layout_check.py 990 1920 1.25
"""
import sys
sys.path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parent.parent))
import keyring
keyring.get_password = lambda s, u: None
import tkinter as tk
import mysql.connector
import ttkbootstrap as tb
from decimal import Decimal
from pathlib import Path
from app import constants as C, station
from app.config import AppConfig
from app.database import init_db
from app.models import seed, stock, product, stock_count, user as user_model
from app.plugins.manager import init_manager
from app.ui.common import Dispatcher
from app.ui.theme import setup_theme

H = int(sys.argv[1]) if len(sys.argv) > 1 else 697
W = int(sys.argv[2]) if len(sys.argv) > 2 else 1366
SCALE = float(sys.argv[3]) if len(sys.argv) > 3 else 1.0     # 768 - taskbar 40 - title 31 (menubar อยู่ในพื้นที่นี้)
raw = mysql.connector.connect(host="127.0.0.1", user="root", password="")
raw.cursor().execute("DROP DATABASE IF EXISTS coffee_pos_test"); raw.close()
cfg = AppConfig(path=Path(__import__("tempfile").gettempdir()) / "coffee_pos_layout_check.ini")
cfg.database.name = "coffee_pos_test"; cfg.app.auto_lock_minutes = 0
db = init_db(cfg.database, ""); db.init_schema(); seed.seed_if_empty(); station.register(cfg); init_manager(cfg)
stock_count.create_count("all", None)
root = tb.Window(themename=C.THEME)
if SCALE != 1.0:   # Windows 125%: Tk ขยายฟอนต์หน่วย point ตาม DPI (ระยะที่เป็น pixel ไม่ขยาย — เหมือนเครื่องจริง)
    root.tk.call("tk", "scaling", float(root.tk.call("tk", "scaling")) * SCALE)
setup_theme(root); Dispatcher(root)
root.overrideredirect(True)                      # ไม่มีขอบ/ไม่ขึ้น taskbar
root.geometry(f"{W}x{H}+-5000+0")               # นอกจอ — ผู้ใช้มองไม่เห็น
from app.ui.main_window import MainWindow
admin = user_model.User(1, "admin", "ผู้ดูแลระบบ", "admin")
mw = MainWindow(root, cfg, admin, lambda: None, lambda *a: None); mw.pack(fill="both", expand=True)
MENU = int(20 * SCALE)   # overrideredirect ไม่แสดงเมนูบาร์ → หักความสูงเมนูเอง
root.geometry(f"{W}x{H - MENU}+-5000+0")


def walk(w):
    for c in w.winfo_children():
        yield c
        yield from walk(c)


def in_scroll(w):
    from app.ui.common import ScrollFrame
    while w is not None:
        if isinstance(w, ScrollFrame):
            return True
        w = w.master
    return False


def clipped(container):
    bottom = root.winfo_rooty() + root.winfo_height()
    right = root.winfo_rootx() + root.winfo_width()
    out = []
    for w in walk(container):
        if not isinstance(w, (tb.Button, tb.Entry, tb.Checkbutton, tb.Combobox, tk.Button)):
            continue
        if not w.winfo_ismapped() or not w.winfo_viewable() or in_scroll(w):
            continue   # อยู่ในพื้นที่เลื่อนได้ (ScrollFrame) — เลื่อนไปถึงได้ ไม่นับว่าหลุด
        y2 = w.winfo_rooty() + w.winfo_height()
        x2 = w.winfo_rootx() + w.winfo_width()
        if y2 > bottom + 1 or x2 > right + 1 or w.winfo_height() < 10:
            txt = ""
            try:
                txt = w.cget("text")
            except tk.TclError:
                pass
            out.append(f"{type(w).__name__}:{txt[:20]!r} y2={y2 - root.winfo_rooty()} h={w.winfo_height()}")
    return out


def pump():
    for _ in range(20):
        root.update()


pump()
print(f"scale {SCALE:.2f} width {W} window content height {root.winfo_height()} (screen 1366x768, usable {H}, menubar {MENU})")
for key in ("order", "products", "stock", "stockcount", "reports", "settings", "plugins"):
    mw.show(key); pump()
    scr = mw.screens[key]
    tabs = [None]
    if hasattr(scr, "nb"):
        tabs = list(range(len(scr.nb.tabs())))
    for t in tabs:
        if t is not None:
            scr.nb.select(t); pump()
        def visible_set():
            return {str(w) for w in walk(scr) if isinstance(w, (tb.Button, tb.Entry, tb.Checkbutton, tb.Combobox))
                    and w.winfo_ismapped() and w.winfo_viewable() and not in_scroll(w)}
        root.geometry(f"1920x1040+-5000+0"); pump(); big = visible_set()
        root.geometry(f"{W}x{H - MENU}+-5000+0"); pump(); small = visible_set()
        hidden = sorted(big - small)
        bad = clipped(scr) + clipped(mw) + [f"HIDDEN {h}" for h in hidden]
        label = key if t is None else f"{key}[tab {t}]"
        print(f"{label:18s} {'OK' if not bad else 'CLIPPED: ' + ' | '.join(bad[:6])}")
mw.teardown(); root.destroy()
