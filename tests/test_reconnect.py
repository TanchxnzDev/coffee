"""จำลอง DB หลุด (ไฟตก/MySQL รีสตาร์ท) โดย kill connection ทุกตัวใน pool จากฝั่ง server"""
from __future__ import annotations

import mysql.connector


def _kill_app_connections(db_cfg) -> int:
    cfg, pw = db_cfg
    admin = mysql.connector.connect(host=cfg.host, port=cfg.port, user=cfg.user, password=pw)
    cur = admin.cursor()
    cur.execute("SELECT CONNECTION_ID()")
    me = cur.fetchone()[0]
    cur.execute("SELECT ID FROM information_schema.PROCESSLIST WHERE DB = %s AND ID <> %s", (cfg.name, me))
    ids = [r[0] for r in cur.fetchall()]
    for i in ids:
        try:
            cur.execute(f"KILL {int(i)}")
        except mysql.connector.Error:
            pass
    admin.close()
    return len(ids)


def test_query_recovers_after_connections_killed(db, db_cfg):
    assert db.scalar("SELECT COUNT(*) FROM categories") == 3
    killed = _kill_app_connections(db_cfg)
    assert killed >= 1
    # query ถัดไปต้องต่อใหม่ให้เองและได้ผลถูกต้อง
    assert db.scalar("SELECT COUNT(*) FROM categories") == 3
    assert db.ping() is True


def test_transaction_works_after_connections_killed(db, db_cfg):
    from decimal import Decimal

    from app.models import category, product
    from app.models.product import Product

    cat_id = category.list_all()[0].id
    _kill_app_connections(db_cfg)
    # product.save ใช้ db.transaction() — ต้อง ping/reconnect ก่อนเริ่ม transaction
    pid = product.save(Product(None, cat_id, "เมนูหลังไฟตก", Decimal("50")))
    assert product.get(pid).name == "เมนูหลังไฟตก"
