"""คิวรอส่ง (Outbox) — งานทุกอย่างที่ต้องส่งออกนอกเครื่องผ่านที่นี่

- enqueue() บันทึกงานลงตาราง plugin_outbox (DB หลุด → เก็บในหน่วยความจำไว้ก่อน แล้วเขียนลง DB เมื่อกลับมา)
- worker thread เดียวหยิบงานที่ถึงเวลาไปให้ปลั๊กอินส่ง
- ล้มเหลว → ลองใหม่แบบเว้นระยะ 1, 5, 15, 60 นาที… สูงสุด MAX_ATTEMPTS ครั้ง แล้วเป็น dead
- ปิดโปรแกรมกลางคัน → งานค้างอยู่ใน DB เปิดใหม่ส่งต่อ (ไม่ส่งซ้ำงานที่ sent แล้ว)
"""
from __future__ import annotations

import json
import logging
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from app.database import get_db
from app.plugins.base import PermanentPluginError, PluginError, to_json

log = logging.getLogger(__name__)

MAX_ATTEMPTS = 10
BACKOFF_MINUTES = [1, 5, 15, 60]
POLL_SECONDS = 5


@dataclass
class OutboxJob:
    id: int
    plugin_id: str
    event: str
    payload: dict[str, Any]
    status: str
    attempts: int
    next_try_at: datetime
    last_error: str
    created_at: datetime
    sent_at: datetime | None

    @classmethod
    def from_row(cls, r: dict[str, Any]) -> "OutboxJob":
        try:
            payload = json.loads(r["payload_json"])
        except (ValueError, TypeError):
            payload = {}
        return cls(id=r["id"], plugin_id=r["plugin_id"], event=r["event"], payload=payload, status=r["status"],
                   attempts=r["attempts"], next_try_at=r["next_try_at"], last_error=r["last_error"] or "",
                   created_at=r["created_at"], sent_at=r["sent_at"])


def backoff(attempts: int) -> timedelta:
    return timedelta(minutes=BACKOFF_MINUTES[min(attempts, len(BACKOFF_MINUTES)) - 1])


class Outbox:
    def __init__(self, deliver: Callable[[str, str, dict[str, Any]], None]) -> None:
        """deliver(plugin_id, event, payload) — ส่งงาน 1 ชิ้น (raise = ล้มเหลว)"""
        self._deliver = deliver
        self._memory: list[tuple[str, str, str]] = []
        self._lock = threading.Lock()
        self._wake = threading.Event()
        self._stop = threading.Event()
        self._idle = threading.Event()
        self._thread: threading.Thread | None = None

    # ------------------------------------------------------------ enqueue
    def enqueue(self, plugin_id: str, event: str, payload: dict[str, Any]) -> None:
        data = to_json(payload)
        try:
            get_db().execute("INSERT INTO plugin_outbox (plugin_id, event, payload_json) VALUES (%s,%s,%s)",
                             (plugin_id, event, data))
        except Exception:
            log.warning("outbox: DB unavailable, keeping job in memory (%s %s)", plugin_id, event)
            with self._lock:
                self._memory.append((plugin_id, event, data))
        self._wake.set()

    def _flush_memory(self) -> None:
        with self._lock:
            pending, self._memory = self._memory, []
        for i, (pid, event, data) in enumerate(pending):
            try:
                get_db().execute("INSERT INTO plugin_outbox (plugin_id, event, payload_json) VALUES (%s,%s,%s)",
                                 (pid, event, data))
            except Exception:
                with self._lock:
                    self._memory[:0] = pending[i:]
                return

    # ------------------------------------------------------------ worker
    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="plugin-outbox", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        self._wake.set()

    def wake(self) -> None:
        self._wake.set()

    def _run(self) -> None:
        while not self._stop.is_set():
            try:
                self._flush_memory()
                processed = self.process_due()
            except Exception:
                log.warning("outbox loop error", exc_info=True)
                processed = 0
            if processed == 0:
                self._idle.set()
                self._wake.wait(POLL_SECONDS)
                self._wake.clear()
                self._idle.clear()

    def process_due(self, limit: int = 20) -> int:
        """ส่งงานที่ถึงเวลา คืนจำนวนงานที่ทำ (เรียกตรงได้ใน test)"""
        rows = get_db().query(
            "SELECT * FROM plugin_outbox WHERE status IN ('pending','failed') AND next_try_at <= NOW()"
            " ORDER BY id LIMIT %s", (limit,))
        for r in rows:
            if self._stop.is_set():
                break
            self._process(OutboxJob.from_row(r))
        return len(rows)

    def _process(self, job: OutboxJob) -> None:
        db = get_db()
        try:
            self._deliver(job.plugin_id, job.event, job.payload)
        except PermanentPluginError as exc:
            db.execute("UPDATE plugin_outbox SET status='dead', attempts=attempts+1, last_error=%s WHERE id=%s",
                       (exc.message[:500], job.id))
            log.warning("outbox job %s dead: %s", job.id, exc.message)
            return
        except Exception as exc:
            msg = exc.message if isinstance(exc, PluginError) else f"{type(exc).__name__}: {exc}"
            attempts = job.attempts + 1
            status = "dead" if attempts >= MAX_ATTEMPTS else "failed"
            db.execute("UPDATE plugin_outbox SET status=%s, attempts=%s,"
                       " next_try_at = NOW() + INTERVAL %s MINUTE, last_error=%s WHERE id=%s",
                       (status, attempts, int(backoff(attempts).total_seconds() // 60), msg[:500], job.id))
            log.info("outbox job %s failed (%s/%s): %s", job.id, attempts, MAX_ATTEMPTS, msg)
            return
        db.execute("UPDATE plugin_outbox SET status='sent', attempts=attempts+1, sent_at=NOW(), last_error=NULL"
                   " WHERE id=%s", (job.id,))

    def flush(self, timeout: float = 15.0) -> bool:
        """รอให้ส่งงานที่ถึงเวลาให้หมด (ใช้ตอนปิดร้าน) คืน True ถ้าหมดทันเวลา"""
        end = time.monotonic() + timeout
        self._wake.set()
        while time.monotonic() < end:
            try:
                due = get_db().scalar("SELECT COUNT(*) FROM plugin_outbox WHERE status='pending'"
                                      " AND next_try_at <= NOW()")
            except Exception:
                return False
            if not due and not self._memory:
                return True
            time.sleep(0.3)
        return False

    # ------------------------------------------------------------ query/admin
    def recent(self, plugin_id: str | None = None, limit: int = 100) -> list[OutboxJob]:
        sql = "SELECT * FROM plugin_outbox"
        params: list[Any] = []
        if plugin_id:
            sql += " WHERE plugin_id = %s"
            params.append(plugin_id)
        sql += " ORDER BY id DESC LIMIT %s"
        params.append(limit)
        return [OutboxJob.from_row(r) for r in get_db().query(sql, params)]

    def pending_count(self) -> int:
        try:
            return int(get_db().scalar("SELECT COUNT(*) FROM plugin_outbox WHERE status IN ('pending','failed')")
                       or 0) + len(self._memory)
        except Exception:
            return len(self._memory)

    def retry(self, job_id: int) -> None:
        get_db().execute("UPDATE plugin_outbox SET status='pending', next_try_at=NOW() WHERE id=%s AND status<>'sent'",
                         (job_id,))
        self._wake.set()

    def purge_old(self, days: int = 60) -> None:
        get_db().execute("DELETE FROM plugin_outbox WHERE status='sent' AND sent_at < NOW() - INTERVAL %s DAY",
                         (int(days),))
