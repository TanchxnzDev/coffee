"""สำรอง/กู้คืนฐานข้อมูลด้วย mysqldump / mysql (ของ XAMPP หรือ MySQL ที่ติดตั้งไว้)

- รหัสผ่านส่งผ่าน env MYSQL_PWD (ไม่โผล่ใน command line / task manager)
- verify_backup() กู้คืนลงฐานข้อมูลชั่วคราวแล้วเทียบจำนวนแถว → "ทดสอบกู้คืนจริง" ไม่ใช่แค่ตั้งไว้
"""
from __future__ import annotations

import logging
import os
import shutil
import subprocess
from datetime import datetime
from pathlib import Path

from app.config import AppConfig
from app.errors import AppError
from app.services.events import hub

log = logging.getLogger(__name__)

_CANDIDATE_DIRS = [
    Path(r"C:\xampp\mysql\bin"),
    Path(r"C:\Program Files\MySQL\MySQL Server 8.4\bin"),
    Path(r"C:\Program Files\MySQL\MySQL Server 8.0\bin"),
    Path(r"C:\Program Files\MariaDB 10.11\bin"),
]
TABLES = ["categories", "products", "product_options", "users", "orders", "order_items",
          "stock_movements", "settings", "audit_log", "stock_counts", "stock_count_items",
          "plugin_settings", "plugin_outbox", "ai_usage"]
_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def find_tool(name: str, configured: str = "") -> Path:
    """หา mysqldump.exe / mysql.exe"""
    if configured:
        p = Path(configured)
        if p.is_dir():
            p = p / f"{name}.exe"
        elif name != "mysqldump":  # ตั้งค่าเป็น path ของ mysqldump → ใช้โฟลเดอร์เดียวกัน
            p = p.parent / f"{name}.exe"
        if p.exists():
            return p
    found = shutil.which(name)
    if found:
        return Path(found)
    for d in _CANDIDATE_DIRS:
        if (d / f"{name}.exe").exists():
            return d / f"{name}.exe"
    raise AppError(f"ไม่พบโปรแกรม {name}\nตั้งค่าตำแหน่ง mysqldump ในหน้าตั้งค่า → สำรองข้อมูล")


def _env(cfg: AppConfig) -> dict[str, str]:
    env = os.environ.copy()
    env["MYSQL_PWD"] = cfg.get_db_password()
    return env


def _conn_args(cfg: AppConfig) -> list[str]:
    d = cfg.database
    return [f"--host={d.host}", f"--port={d.port}", f"--user={d.user}", "--default-character-set=utf8mb4"]


def backup_now(cfg: AppConfig, reason: str = "manual") -> Path:
    """สำรองข้อมูล + ประกาศ event backup.completed / backup.failed (ปลั๊กอินอัปโหลดขึ้น cloud ได้)"""
    try:
        path = _backup(cfg, reason)
    except AppError as exc:
        hub.emit("backup.failed", error=exc.message, reason=reason)
        raise
    if not reason.startswith("before_"):
        hub.emit("backup.completed", path=str(path), file=path.name, reason=reason)
    return path


def _backup(cfg: AppConfig, reason: str) -> Path:
    dump = find_tool("mysqldump", cfg.backup.mysqldump_path)
    out_dir = cfg.backup_dir
    out_dir.mkdir(parents=True, exist_ok=True)
    out_file = out_dir / f"{cfg.database.name}_{datetime.now():%Y%m%d_%H%M%S}_{reason}.sql"
    tmp = out_file.with_suffix(".sql.part")
    cmd = [str(dump), *_conn_args(cfg), "--single-transaction", "--routines", "--triggers",
           "--add-drop-table", cfg.database.name]
    log.info("Backup start -> %s", out_file)
    with open(tmp, "wb") as fh:
        proc = subprocess.run(cmd, stdout=fh, stderr=subprocess.PIPE, env=_env(cfg),
                              creationflags=_NO_WINDOW, timeout=600)
    if proc.returncode != 0:
        tmp.unlink(missing_ok=True)
        err = proc.stderr.decode("utf-8", "replace")
        log.error("Backup failed: %s", err)
        raise AppError(f"สำรองข้อมูลไม่สำเร็จ\n{err.strip()[:300]}")
    tmp.replace(out_file)
    prune(out_dir, cfg.backup.keep_files, cfg.database.name)
    log.info("Backup done (%d bytes)", out_file.stat().st_size)
    return out_file


def prune(out_dir: Path, keep: int, db_name: str) -> None:
    files = sorted(out_dir.glob(f"{db_name}_*.sql"), key=lambda p: p.stat().st_mtime, reverse=True)
    for old in files[max(keep, 1):]:
        try:
            old.unlink()
        except OSError:
            log.warning("cannot delete old backup %s", old)


def list_backups(cfg: AppConfig) -> list[Path]:
    d = cfg.backup_dir
    if not d.exists():
        return []
    return sorted(d.glob(f"{cfg.database.name}_*.sql"), key=lambda p: p.stat().st_mtime, reverse=True)


def restore(cfg: AppConfig, sql_file: Path, target_db: str | None = None) -> None:
    """กู้คืนไฟล์ .sql ลงฐานข้อมูล (ค่าเริ่มต้น = ฐานข้อมูลที่ใช้อยู่ — ข้อมูลปัจจุบันจะถูกแทนที่)"""
    mysql_exe = find_tool("mysql", cfg.backup.mysqldump_path)
    db_name = target_db or cfg.database.name
    create = [str(mysql_exe), *_conn_args(cfg), "-e",
              f"CREATE DATABASE IF NOT EXISTS `{db_name}` CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci"]
    proc = subprocess.run(create, capture_output=True, env=_env(cfg), creationflags=_NO_WINDOW, timeout=60)
    if proc.returncode != 0:
        raise AppError("สร้างฐานข้อมูลสำหรับกู้คืนไม่ได้\n" + proc.stderr.decode("utf-8", "replace")[:300])
    with open(sql_file, "rb") as fh:
        proc = subprocess.run([str(mysql_exe), *_conn_args(cfg), db_name], stdin=fh, capture_output=True,
                              env=_env(cfg), creationflags=_NO_WINDOW, timeout=1200)
    if proc.returncode != 0:
        err = proc.stderr.decode("utf-8", "replace")
        log.error("Restore failed: %s", err)
        raise AppError(f"กู้คืนข้อมูลไม่สำเร็จ\n{err.strip()[:300]}")
    log.info("Restored %s into %s", sql_file, db_name)


def _row_counts(cfg: AppConfig, db_name: str) -> dict[str, int]:
    import mysql.connector

    d = cfg.database
    conn = mysql.connector.connect(host=d.host, port=d.port, user=d.user, password=cfg.get_db_password(),
                                   database=db_name, charset="utf8mb4")
    try:
        cur = conn.cursor()
        out: dict[str, int] = {}
        for t in TABLES:
            cur.execute(f"SELECT COUNT(*) FROM `{t}`")
            out[t] = int(cur.fetchone()[0])  # type: ignore[index]
        return out
    finally:
        conn.close()


def verify_backup(cfg: AppConfig, sql_file: Path) -> dict[str, int]:
    """กู้คืนไฟล์ลงฐานข้อมูลชั่วคราว นับแถวทุกตาราง แล้วลบทิ้ง — คืนค่าจำนวนแถวที่กู้ได้"""
    import mysql.connector

    tmp_db = f"{cfg.database.name}_restore_test"
    d = cfg.database
    try:
        restore(cfg, sql_file, target_db=tmp_db)
        return _row_counts(cfg, tmp_db)
    finally:
        try:
            conn = mysql.connector.connect(host=d.host, port=d.port, user=d.user, password=cfg.get_db_password())
            conn.cursor().execute(f"DROP DATABASE IF EXISTS `{tmp_db}`")
            conn.close()
        except Exception:
            log.warning("cannot drop %s", tmp_db, exc_info=True)


def current_counts(cfg: AppConfig) -> dict[str, int]:
    return _row_counts(cfg, cfg.database.name)
