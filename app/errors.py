"""Exception ของแอป + ตัวแปลง error เป็นข้อความภาษาไทยที่พนักงานเข้าใจ"""
from __future__ import annotations

import logging

from app import constants as C

log = logging.getLogger(__name__)


class AppError(Exception):
    """error ที่มีข้อความภาษาไทยพร้อมแสดงให้ผู้ใช้"""

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


class DBConnectionError(AppError):
    """ต่อฐานข้อมูลไม่ได้ / หลุด"""

    def __init__(self, message: str = C.MSG_DB_DOWN) -> None:
        super().__init__(message)


class ValidationError(AppError):
    """ข้อมูลที่กรอกไม่ถูกต้อง"""


class NotFoundError(AppError):
    """หาข้อมูลไม่เจอ"""


class PermissionDenied(AppError):
    """สิทธิ์ไม่พอ"""


def friendly_message(exc: BaseException) -> str:
    """แปลง exception ใด ๆ เป็นข้อความภาษาไทย (และ log รายละเอียดเต็มไว้)"""
    if isinstance(exc, AppError):
        return exc.message
    try:
        import mysql.connector.errors as me
        from mysql.connector import errorcode

        if isinstance(exc, me.IntegrityError):
            if exc.errno == errorcode.ER_DUP_ENTRY:
                return C.MSG_DUPLICATE
            if exc.errno in (errorcode.ER_ROW_IS_REFERENCED, errorcode.ER_ROW_IS_REFERENCED_2):
                return C.MSG_IN_USE
        if isinstance(exc, (me.OperationalError, me.InterfaceError)):
            return C.MSG_DB_LOST
    except ImportError:  # pragma: no cover
        pass
    log.exception("Unexpected error", exc_info=exc)
    return C.MSG_UNKNOWN
