"""ชั้นเชื่อมต่อฐานข้อมูล MySQL/MariaDB

หน้าที่:
- สร้าง database + ตารางเองตอนเปิดครั้งแรก (จาก schema.sql)
- connection pool + ping ก่อนใช้ทุกครั้ง → DB รีสตาร์ท/ไฟตก แล้วกลับมาใช้ต่อได้
- query/execute ธรรมดาจะ retry ให้ 1 ครั้งถ้าการเชื่อมต่อหลุด
- transaction() ไม่ retry อัตโนมัติ (กันบันทึกบิลซ้ำ) แต่ rollback ให้เสมอ

models ทุกตัวเรียกผ่าน get_db() เท่านั้น — UI ห้ามเรียก SQL ตรง
"""
from __future__ import annotations

import logging
import re
import threading
import time
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from pathlib import Path
from typing import Any, TypeVar

import mysql.connector
from mysql.connector import errors as myerr
from mysql.connector.pooling import MySQLConnectionPool

from app import constants as C
from app.config import DatabaseConfig
from app.errors import DBConnectionError

log = logging.getLogger(__name__)

T = TypeVar("T")
Params = Sequence[Any] | dict[str, Any] | None

# errno ที่หมายถึง "การเชื่อมต่อมีปัญหา" (ไม่ใช่ SQL ผิด)
_CONN_ERRNOS = {2002, 2003, 2005, 2006, 2013, 2027, 2048, 2055, 1040, 1053, 1927}
_IDENT_RE = re.compile(r"^[A-Za-z0-9_]+$")


def is_connection_error(exc: BaseException) -> bool:
    if isinstance(exc, myerr.PoolError):
        return True
    if isinstance(exc, myerr.InterfaceError):
        return True
    if isinstance(exc, myerr.OperationalError):
        return exc.errno in _CONN_ERRNOS or exc.errno is None
    return False


class Database:
    def __init__(self, cfg: DatabaseConfig, password: str, pool_size: int = 5) -> None:
        if not _IDENT_RE.match(cfg.name):
            raise ValueError("ชื่อฐานข้อมูลใช้ได้เฉพาะ A-Z, 0-9 และ _")
        self.cfg = cfg
        self._password = password
        self._pool_size = pool_size
        self._pool: MySQLConnectionPool | None = None
        self._lock = threading.Lock()
        self.last_ok: bool = False

    # ------------------------------------------------------------------ setup
    def _base_kwargs(self) -> dict[str, Any]:
        return dict(
            host=self.cfg.host,
            port=int(self.cfg.port),
            user=self.cfg.user,
            password=self._password,
            charset="utf8mb4",
            collation="utf8mb4_unicode_ci",
            connection_timeout=5,
            autocommit=False,
        )

    def connect(self) -> None:
        """สร้าง database (ถ้ายังไม่มี) แล้วเปิด pool"""
        try:
            raw = mysql.connector.connect(**self._base_kwargs())
            try:
                cur = raw.cursor()
                cur.execute(
                    f"CREATE DATABASE IF NOT EXISTS `{self.cfg.name}` "
                    "CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci"
                )
                raw.commit()
            finally:
                raw.close()
            with self._lock:
                self._pool = MySQLConnectionPool(
                    pool_name=f"pos_{id(self)}",
                    pool_size=self._pool_size,
                    pool_reset_session=True,
                    database=self.cfg.name,
                    **self._base_kwargs(),
                )
            self.last_ok = True
            log.info("Connected to %s@%s:%s/%s", self.cfg.user, self.cfg.host, self.cfg.port, self.cfg.name)
        except myerr.ProgrammingError as exc:
            self.last_ok = False
            log.error("DB login failed: %s", exc)
            if exc.errno == 1045:
                raise DBConnectionError("ชื่อผู้ใช้หรือรหัสผ่านฐานข้อมูลไม่ถูกต้อง\nแก้ได้ที่หน้าตั้งค่าฐานข้อมูล") from exc
            raise DBConnectionError() from exc
        except myerr.Error as exc:
            self.last_ok = False
            log.error("DB connect failed: %s", exc)
            raise DBConnectionError() from exc

    def _reset_pool(self) -> None:
        with self._lock:
            self._pool = None

    def _get_conn(self) -> Any:
        if self._pool is None:
            self.connect()
        assert self._pool is not None
        conn = self._pool.get_connection()
        try:
            conn.ping(reconnect=True, attempts=2, delay=1)
        except Exception:
            conn.close()
            raise
        return conn

    # ------------------------------------------------------------ core runner
    def _run(self, fn: Callable[[Any], T], retry: bool = True) -> T:
        attempts = 2 if retry else 1
        last_exc: BaseException | None = None
        for attempt in range(attempts):
            try:
                conn = self._get_conn()
            except DBConnectionError as exc:
                last_exc = exc
                self._reset_pool()
                time.sleep(0.5)
                continue
            except myerr.Error as exc:
                if not is_connection_error(exc):
                    raise
                last_exc = exc
                log.warning("DB connection problem (attempt %s): %s", attempt + 1, exc)
                self._reset_pool()
                time.sleep(0.5)
                continue
            try:
                result = fn(conn)
                self.last_ok = True
                return result
            except myerr.Error as exc:
                try:
                    conn.rollback()
                except Exception:
                    pass
                if is_connection_error(exc):
                    last_exc = exc
                    log.warning("DB connection lost (attempt %s): %s", attempt + 1, exc)
                    self._reset_pool()
                    continue
                raise
            finally:
                try:
                    conn.close()  # คืน connection เข้า pool
                except Exception:
                    pass
        self.last_ok = False
        if isinstance(last_exc, DBConnectionError):
            raise last_exc
        raise DBConnectionError(C.MSG_DB_LOST) from last_exc

    # ------------------------------------------------------------- public API
    def query(self, sql: str, params: Params = None) -> list[dict[str, Any]]:
        def fn(conn: Any) -> list[dict[str, Any]]:
            cur = conn.cursor(dictionary=True)
            cur.execute(sql, params or ())
            rows = cur.fetchall()
            cur.close()
            conn.commit()  # ปิด snapshot เพื่อให้รอบหน้าเห็นข้อมูลใหม่
            return rows

        return self._run(fn)

    def query_one(self, sql: str, params: Params = None) -> dict[str, Any] | None:
        rows = self.query(sql, params)
        return rows[0] if rows else None

    def scalar(self, sql: str, params: Params = None) -> Any:
        row = self.query_one(sql, params)
        return next(iter(row.values())) if row else None

    def execute(self, sql: str, params: Params = None) -> int:
        """INSERT/UPDATE/DELETE คำสั่งเดียว คืนค่า lastrowid (ถ้ามี) หรือ rowcount"""

        def fn(conn: Any) -> int:
            cur = conn.cursor()
            cur.execute(sql, params or ())
            conn.commit()
            result = cur.lastrowid or cur.rowcount
            cur.close()
            return int(result or 0)

        return self._run(fn)

    @contextmanager
    def transaction(self) -> Iterator[Any]:
        """ใช้กับงานหลายคำสั่งที่ต้องสำเร็จพร้อมกัน เช่น บันทึกบิล + ตัดสต็อก

        with db.transaction() as cur:
            cur.execute(...)
        """
        try:
            conn = self._get_conn()
        except myerr.Error as exc:
            self._reset_pool()
            self.last_ok = False
            raise DBConnectionError(C.MSG_DB_LOST) from exc
        cur = conn.cursor(dictionary=True)
        try:
            conn.start_transaction()
            yield cur
            conn.commit()
            self.last_ok = True
        except myerr.Error as exc:
            try:
                conn.rollback()
            except Exception:
                pass
            if is_connection_error(exc):
                self._reset_pool()
                self.last_ok = False
                raise DBConnectionError(C.MSG_DB_LOST) from exc
            raise
        except BaseException:
            try:
                conn.rollback()
            except Exception:
                pass
            raise
        finally:
            try:
                cur.close()
                conn.close()
            except Exception:
                pass

    def ping(self) -> bool:
        """ใช้กับแถบสถานะ: ต่อได้ไหม (ไม่ throw)"""
        def fn(conn: Any) -> bool:
            cur = conn.cursor()
            cur.execute("SELECT 1")
            cur.fetchall()  # ต้องอ่านผลให้หมด ไม่งั้น connection ที่คืน pool จะค้าง "Unread result"
            cur.close()
            return True

        try:
            self._run(fn, retry=False)
            self.last_ok = True
        except Exception:
            self.last_ok = False
        return self.last_ok

    # ------------------------------------------------------------- schema
    def init_schema(self, schema_path: Path = C.SCHEMA_PATH) -> None:
        sql_text = schema_path.read_text(encoding="utf-8")
        statements = split_sql(sql_text)

        def fn(conn: Any) -> int:
            from app import migrations

            cur = conn.cursor()
            for stmt in statements:
                cur.execute(stmt)
            conn.commit()
            cur.close()
            return migrations.run(conn)  # อัปเกรดตารางเดิมของร้าน (เพิ่มคอลัมน์ ฯลฯ)

        version = self._run(fn)
        log.info("Schema ready (%d statements, v%s)", len(statements), version)


def split_sql(sql_text: str) -> list[str]:
    """แยก schema.sql เป็นคำสั่ง (ตัด comment แบบ -- ออก, แยกด้วย ;)"""
    lines = [ln for ln in sql_text.splitlines() if not ln.strip().startswith("--")]
    return [s.strip() for s in "\n".join(lines).split(";") if s.strip()]


# ----------------------------------------------------------------- singleton
_db: Database | None = None


def init_db(cfg: DatabaseConfig, password: str) -> Database:
    global _db
    _db = Database(cfg, password)
    _db.connect()
    return _db


def get_db() -> Database:
    if _db is None:
        raise DBConnectionError()
    return _db
