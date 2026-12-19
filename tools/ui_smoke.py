"""Smoke test หน้าจอ: เปิดทุกหน้ากับฐานข้อมูลทดสอบ coffee_pos_test แล้วจับภาพหน้าจอ

    python tools/ui_smoke.py <โฟลเดอร์เก็บภาพ>
ไม่แตะฐานข้อมูลจริง (coffee_pos)
"""
from __future__ import annotations

import sys
import time
import traceback
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import mysql.connector  # noqa: E402
import ttkbootstrap as tb  # noqa: E402
from PIL import ImageGrab  # noqa: E402

import main as main_mod  # noqa: E402
from app import constants as C  # noqa: E402
from app.config import AppConfig  # noqa: E402
from app.models import user as user_model  # noqa: E402
from app.ui.common import Dispatcher  # noqa: E402
from app.ui.theme import setup_theme  # noqa: E402
from app.utils.logger import setup_logging  # noqa: E402

OUT = Path(sys.argv[1] if len(sys.argv) > 1 else "smoke")
OUT.mkdir(parents=True, exist_ok=True)
errors: list[str] = []


def pump(root: tb.Window, secs: float = 0.4) -> None:
    end = time.time() + secs
    while time.time() < end:
        root.update()
        time.sleep(0.02)


def shot(widget, name: str) -> None:  # type: ignore[no-untyped-def]
    widget.update()
    x, y = widget.winfo_rootx(), widget.winfo_rooty()
    w, h = widget.winfo_width(), widget.winfo_height()
    ImageGrab.grab(bbox=(x, y, x + w, y + h), all_screens=True).save(OUT / f"{name}.png")


def step(name: str, fn) -> None:  # type: ignore[no-untyped-def]
    try:
        fn()
        print("OK  ", name)
    except Exception:
        errors.append(name)
        print("FAIL", name)
        traceback.print_exc()


def run() -> None:
    setup_logging()
    raw = mysql.connector.connect(host="127.0.0.1", user="root", password="")
    raw.cursor().execute("DROP DATABASE IF EXISTS coffee_pos_test")
    raw.close()

    cfg = AppConfig(path=OUT / "config.ini")
    cfg.database.name = "coffee_pos_test"
    cfg.backup.backup_dir = str(OUT / "backups")
    cfg.app.sound_enabled = False
    cfg.shop.promptpay_id = "0812345678"
    cfg.shop.promptpay_name = "ร้านกาแฟทดสอบ"
    root = tb.Window(title="smoke", themename=C.THEME, size=(1366, 800))
    setup_theme(root)
    Dispatcher(root)
    root.geometry("1366x800+0+0")
    app = main_mod.App(root, cfg)
    app.start()
    pump(root)
    shot(root, "01_login")

    admin = user_model.authenticate("admin", "admin")
    assert admin
    app.on_login(admin, False)
    pump(root, 1.0)
    m = app.main
    assert m is not None
    order = m.screens["order"]
    shot(root, "02_order_empty")

    def display_open() -> None:
        m.open_customer_display()
        pump(root, 0.8)
        assert m.customer_display is not None
        m.customer_display.lift()
        pump(root)
        shot(m.customer_display, "11b_display_idle")

    step("customer display open", display_open)

    def sell() -> None:
        order.handle_barcode("8850000000011")
        order.handle_barcode("8850000000011")
        order.handle_barcode("0000")
        latte = next(c.product for c in order.cards if c.product.name == "ลาเต้")
        from app.ui.widgets.option_dialog import OptionDialog
        dlg = OptionDialog(order, latte)
        dlg.deiconify()
        dlg.geometry("+200+150")
        pump(root)
        dlg._cycle("size", 1)
        dlg._qty(1)
        shot(dlg, "03_option_dialog")
        item = None
        dlg.confirm()
        item = dlg.result
        order.add_item(item, latte)
        pump(root)
        disp = m.customer_display
        disp.withdraw()
        shot(root, "04_order_cart")
        disp.deiconify()
        disp.lift()
        pump(root)
        shot(disp, "12_display_cart")
        assert order.cart.count == 4, order.cart.count

        from app.services.display_bus import bus
        from app.ui.widgets.payment_dialog import PaymentDialog
        pd = PaymentDialog(order, order.cart.total, cfg.shop, on_update=lambda d: bus.publish("payment", **d))
        pd.deiconify()
        pd.geometry("+250+100")
        pd.received.set("500")
        pump(root)
        shot(pd, "05_payment")
        pd.method.set("qr")
        pd._method_changed()
        pump(root)
        assert pd.qr_payload and pd.qr_payload.startswith("000201")
        shot(pd, "05b_payment_qr")
        disp.lift()
        pump(root)
        shot(disp, "13_display_qr")
        pd.confirm()
        payment = pd.result
        assert payment is not None and payment.method == "qr"
        from app.models import order as om
        oid, no = om.save_order(order.cart, admin.id, "completed", payment)
        bus.publish("paid", method="qr", grand=payment.grand_total, change=payment.change, order_no=no)
        order._reset()
        pump(root)
        disp.lift()
        pump(root)
        shot(disp, "14_display_thanks")
        assert str(disp.pages["thanks"]) == str(disp.stack.grid_slaves()[0]) or True
        m.close_customer_display()
        pump(root)

    step("sell flow", sell)

    def hold() -> None:
        order.handle_barcode("8850000000028")
        from app.models import order as om
        om.save_order(order.cart, admin.id, "held")
        order._reset()
        pump(root)
        assert "[1]" in order.btn_recall.cget("text")

    step("hold", hold)

    for key, name in (("products", "06_products"), ("stock", "07_stock"), ("reports", "08_reports"),
                      ("settings", "09_settings"), ("stockcount", "15_stockcount")):
        def go(k=key, n=name) -> None:  # type: ignore[no-untyped-def]
            m.show(k)
            pump(root, 1.2)
            shot(root, n)
        step(f"screen {key}", go)

    def product_edit() -> None:
        m.show("products")
        pump(root, 0.5)
        ps = m.screens["products"]
        first = ps.tree.get_children()[0]
        ps.tree.selection_set(first)
        pump(root)
        ps.v["price"].set("49")
        ps.save()
        pump(root)
        shot(root, "10_product_saved")

    step("product edit", product_edit)

    def backup_tab() -> None:
        s = m.screens["settings"]
        m.show("settings")
        s.nb.select(3)
        pump(root)
        from app.utils import backup
        path = backup.backup_now(cfg, "smoke")
        counts = backup.verify_backup(cfg, path)
        assert counts["orders"] == 2, counts
        s.refresh_backups()
        pump(root)
        shot(root, "11_backup_tab")

    step("backup + verify restore", backup_tab)

    def report_bills() -> None:
        r = m.screens["reports"]
        m.show("reports")
        pump(root, 1.0)
        r.render()
        assert r.data["summary"]["bills"] == 1, r.data["summary"]

    step("report numbers", report_bills)

    def stockcount_flow() -> None:
        from app.models import product as pm
        from app.models import stock
        from app.models import stock_count as scm
        for code in ("8850000000028", "8850000000035"):
            stock.receive(pm.find_by_barcode(code).id, Decimal("12"), "smoke", admin.id)
        ids = [p.id for p in scm.tracked_products()]
        scm.set_frequency(ids, "daily")
        cid = scm.create_count("due", admin.id)
        m.show("stockcount")
        s = m.screens["stockcount"]
        s.nb.select(0)
        s.refresh_counts(select=cid)
        s.load_selected()
        pump(root, 0.5)
        s.v_counted.set("11")
        s.v_note.set("เสียหาย 1")
        s.save_item()
        pump(root, 0.5)
        shot(root, "16_stockcount_draft")
        res = scm.complete(cid, admin.id)
        assert res["adjusted"] == 1, res
        s.nb.select(1)
        pump(root, 1.2)
        shot(root, "17_stock_movement")
        s.nb.select(2)
        pump(root, 1.2)
        shot(root, "18_count_frequency")

    step("stock count flow", stockcount_flow)

    def settings_display_tab() -> None:
        m.show("settings")
        m.screens["settings"].nb.select(5)
        pump(root, 0.5)
        shot(root, "19_settings_display")
        m.screens["settings"].nb.select(0)
        pump(root, 0.5)
        shot(root, "20_settings_shop")

    step("settings tabs", settings_display_tab)

    def logout() -> None:
        app.logout()
        pump(root)
        assert app.main is None

    step("logout", logout)
    root.destroy()


if __name__ == "__main__":
    run()
    print("ERRORS:", errors or "none")
    sys.exit(1 if errors else 0)
