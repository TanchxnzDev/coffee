"""อัปเกรดฐานข้อมูลเดิมของร้านให้ตรงกับเวอร์ชันโปรแกรม (ข้อมูลเดิมไม่หาย)

ทำงานต่อจาก schema.sql ทุกครั้งที่เปิดโปรแกรม:
- schema.sql สร้างตารางใหม่ที่ยังไม่มี (CREATE TABLE IF NOT EXISTS)
- ไฟล์นี้เพิ่ม/แก้คอลัมน์ในตารางที่มีอยู่แล้ว (ซึ่ง CREATE TABLE IF NOT EXISTS ทำไม่ได้)
เวอร์ชันล่าสุดเก็บใน settings.schema_version

เพิ่ม migration ใหม่: เขียนฟังก์ชัน _vN แล้วใส่ใน MIGRATIONS (ต้องรันซ้ำได้ปลอดภัย)
"""
from __future__ import annotations

import logging
from collections.abc import Callable
from typing import Any

log = logging.getLogger(__name__)


def _column_type(cur: Any, table: str, column: str) -> str | None:
    cur.execute("SELECT COLUMN_TYPE FROM information_schema.COLUMNS"
                " WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = %s AND COLUMN_NAME = %s", (table, column))
    row = cur.fetchone()
    if not row:
        return None
    value = row[0] if not isinstance(row, dict) else row["COLUMN_TYPE"]
    return value.decode() if isinstance(value, (bytes, bytearray)) else str(value)


def _v2(cur: Any) -> None:
    """ตรวจนับสต็อก: products.count_frequency + ประเภทความเคลื่อนไหว 'count'"""
    if _column_type(cur, "products", "count_frequency") is None:
        cur.execute("ALTER TABLE products ADD COLUMN count_frequency"
                    " ENUM('none','daily','weekly','monthly') NOT NULL DEFAULT 'none' AFTER min_stock")
    mtype = _column_type(cur, "stock_movements", "type") or ""
    if "'count'" not in mtype:
        cur.execute("ALTER TABLE stock_movements MODIFY type"
                    " ENUM('receive','use','adjust','sell','void','count') NOT NULL")


def _v3(cur: Any) -> None:
    """เครื่อง/จุดขาย: orders.station_id + audit_log.station_id (ตาราง stations มาจาก schema.sql)"""
    if _column_type(cur, "orders", "station_id") is None:
        cur.execute("ALTER TABLE orders ADD COLUMN station_id INT UNSIGNED NULL AFTER branch_id")
    if _column_type(cur, "audit_log", "station_id") is None:
        cur.execute("ALTER TABLE audit_log ADD COLUMN station_id INT UNSIGNED NULL AFTER user_id")


def _v4(cur: Any) -> None:
    """บังคับเปลี่ยนรหัส (users.must_change_password) + วันทำการ (orders.business_date)"""
    if _column_type(cur, "users", "must_change_password") is None:
        cur.execute("ALTER TABLE users ADD COLUMN must_change_password TINYINT(1) NOT NULL DEFAULT 0 AFTER is_active")
    if _column_type(cur, "orders", "business_date") is None:
        cur.execute("ALTER TABLE orders ADD COLUMN business_date DATE NULL AFTER status")
        cur.execute("ALTER TABLE orders ADD KEY ix_orders_business_date (business_date, status)")
    # บิลเก่า: วันทำการ = วันที่ชำระ (ร้านเดิมใช้วันตามปฏิทินมาตลอด)
    cur.execute("UPDATE orders SET business_date = DATE(COALESCE(completed_at, created_at)) WHERE business_date IS NULL")


def _v5(cur: Any) -> None:
    """ใบกำกับภาษีเต็มรูป: ตาราง customers / doc_counters / tax_invoices มาจาก schema.sql

    ไม่มีคอลัมน์ให้แก้ — ขึ้นเลขเวอร์ชันเพื่อให้ version gate กันเครื่องเวอร์ชันเก่า (ที่ไม่รู้จักใบกำกับ)
    ไม่ให้ void บิลที่ออกใบกำกับภาษีไปแล้ว
    """


MIGRATIONS: list[tuple[int, Callable[[Any], None]]] = [
    (2, _v2),
    (3, _v3),
    (4, _v4),
    (5, _v5),
]
LATEST = max(v for v, _ in MIGRATIONS)


def run(conn: Any) -> int:
    """รัน migration ที่ยังไม่ได้รัน คืนค่าเวอร์ชันปัจจุบัน"""
    cur = conn.cursor()
    cur.execute("SELECT setting_value FROM settings WHERE setting_key = 'schema_version'")
    row = cur.fetchone()
    current = int(row[0]) if row else 1
    for version, fn in MIGRATIONS:
        if version <= current:
            continue
        log.info("Migrating database to schema v%d", version)
        fn(cur)
        cur.execute("INSERT INTO settings (setting_key, setting_value) VALUES ('schema_version', %s)"
                    " ON DUPLICATE KEY UPDATE setting_value = VALUES(setting_value)", (str(version),))
        conn.commit()
        current = version
    cur.close()
    return current
