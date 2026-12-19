"""เวลาแหล่งเดียว + วันทำการ (business day)

เวลา: ข้อมูลที่บันทึกลงฐานข้อมูลใช้ NOW() ของ MySQL เสมอ (หลายเครื่องนาฬิกาไม่ตรงกันก็ไม่เพี้ยน)
      ส่วนนาฬิกาบนหน้าจอใช้เวลาเครื่องได้

วันทำการ: ร้านที่เปิดเลยเที่ยงคืนตั้ง business_day_start เช่น "04:00"
      → บิล 01:30 วันที่ 20 นับเป็นยอดของวันที่ 19
      บิลเก็บ orders.business_date ตอนชำระ → เปลี่ยนเวลาตัดยอดทีหลัง บิลเก่าไม่เปลี่ยน
"""
from __future__ import annotations

import logging
import re
import time as _time
from datetime import date, datetime, time, timedelta

log = logging.getLogger(__name__)

SETTING_KEY = "business_day_start"
_cache: tuple[float, time] | None = None
_TIME_RE = re.compile(r"^([01]?\d|2[0-3]):([0-5]\d)$")


def db_now() -> datetime:
    """เวลาปัจจุบันจากฐานข้อมูล (DB หลุด → ใช้เวลาเครื่องแทน ไม่ให้หน้าจอพัง)"""
    try:
        from app.database import get_db

        value = get_db().scalar("SELECT NOW()")
        if isinstance(value, datetime):
            return value
    except Exception:
        log.debug("db_now fallback to local clock", exc_info=True)
    return datetime.now().replace(microsecond=0)


def parse_hhmm(text: str) -> time:
    m = _TIME_RE.match(str(text).strip())
    if not m:
        raise ValueError("รูปแบบเวลาต้องเป็น HH:MM เช่น 04:00")
    return time(int(m.group(1)), int(m.group(2)))


def business_day_start(refresh: bool = False) -> time:
    global _cache
    if not refresh and _cache and _time.monotonic() - _cache[0] < 30:
        return _cache[1]
    start = time(0, 0)
    try:
        from app.models import setting

        start = parse_hhmm(setting.get(SETTING_KEY, "00:00") or "00:00")
    except Exception:
        log.debug("business_day_start fallback 00:00", exc_info=True)
    _cache = (_time.monotonic(), start)
    return start


def set_business_day_start(text: str) -> time:
    from app.models import setting

    t = parse_hhmm(text)
    setting.set(SETTING_KEY, t.strftime("%H:%M"))
    business_day_start(refresh=True)
    return t


def business_date_of(moment: datetime, start: time | None = None) -> date:
    start = start or business_day_start()
    return moment.date() - timedelta(days=1) if moment.time() < start else moment.date()


def business_today() -> date:
    return business_date_of(db_now())


def business_range(first: date, last: date) -> tuple[datetime, datetime]:
    """ช่วงเวลาจริงของวันทำการ [first, last] — ใช้กับตารางที่มีแค่ created_at (เช่น stock_movements)"""
    start = business_day_start()
    return datetime.combine(first, start), datetime.combine(last + timedelta(days=1), start)
