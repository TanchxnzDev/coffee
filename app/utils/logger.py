"""ตั้งค่า log ลงไฟล์ logs/coffee-pos.log (หมุนไฟล์ทุกวัน เก็บ 30 วัน)

ใช้ debug ตอนลูกค้าแจ้งปัญหา: ขอไฟล์ในโฟลเดอร์ logs มาดูได้เลย
"""
from __future__ import annotations

import logging
import sys
import threading
from logging.handlers import TimedRotatingFileHandler

from app import constants as C


def setup_logging(level: int = logging.INFO) -> None:
    C.LOG_DIR.mkdir(parents=True, exist_ok=True)
    fmt = logging.Formatter("%(asctime)s [%(levelname)s] %(name)s: %(message)s")

    file_handler = TimedRotatingFileHandler(
        C.LOG_DIR / "coffee-pos.log", when="midnight", backupCount=30, encoding="utf-8"
    )
    file_handler.setFormatter(fmt)

    root = logging.getLogger()
    root.setLevel(level)
    root.handlers.clear()
    root.addHandler(file_handler)
    if sys.stderr is not None:  # ตอนเป็น .exe แบบ windowed ไม่มี stderr
        console = logging.StreamHandler()
        console.setFormatter(fmt)
        root.addHandler(console)

    logging.getLogger("PIL").setLevel(logging.WARNING)

    # error ที่หลุดมาไม่มีใครจับ → log ไว้ ไม่หายเงียบ
    def _excepthook(exc_type, exc, tb):  # type: ignore[no-untyped-def]
        logging.getLogger("uncaught").critical("Uncaught exception", exc_info=(exc_type, exc, tb))

    sys.excepthook = _excepthook
    threading.excepthook = lambda args: logging.getLogger("uncaught").critical(
        "Uncaught thread exception", exc_info=(args.exc_type, args.exc_value, args.exc_traceback)
    )
