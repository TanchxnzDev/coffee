"""ใบเสร็จ: เลือกเนื้อหาตามบิล/การตั้งค่าร้าน แล้วสั่งพิมพ์ผ่านไดรเวอร์ Windows (ดู receipt_layout / winprint)"""
from __future__ import annotations

import logging
from typing import Any

from app.config import AppConfig, AppPrefs
from app.utils import receipt_layout

log = logging.getLogger(__name__)


def paper_mm(prefs: AppPrefs) -> int:
    if prefs.paper_mm in (58, 80):
        return prefs.paper_mm
    return 80 if prefs.receipt_width >= 42 else 58      # ค่าจากเวอร์ชันเก่า (ตัวอักษรต่อบรรทัด)


def blocks_for(order: Any, cfg: AppConfig, reprint: bool = False) -> list[receipt_layout.Block]:
    inv_no = ""
    try:
        from app.models import tax_invoice

        inv = tax_invoice.active_for_order(order.id)
        inv_no = inv.invoice_no if inv else ""
    except Exception:
        log.warning("tax invoice lookup failed", exc_info=True)
    return receipt_layout.receipt_blocks(order, cfg.shop, pos_reg_no=cfg.app.pos_reg_no, reprint=reprint,
                                         tax_invoice_no=inv_no, small=paper_mm(cfg.app) == 58)


def print_order(order: Any, cfg: AppConfig, reprint: bool = False) -> None:
    """เรียกจาก thread พื้นหลังได้ (ไม่แตะ Tk)"""
    from app.utils import winprint

    winprint.print_receipt(blocks_for(order, cfg, reprint), f"ใบเสร็จ {order.order_no}",
                           paper_mm=paper_mm(cfg.app))
