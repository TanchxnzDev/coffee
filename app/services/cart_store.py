"""บันทึกตะกร้าที่ยังไม่ชำระลงไฟล์ทุกครั้งที่เปลี่ยน — ไฟดับ/โปรแกรมค้าง/ปิดกลางคัน เปิดใหม่กู้คืนได้

- เก็บที่ cache/open_cart.json ของเครื่องนั้น (ไม่เขียน DB ทุกครั้งที่กดเพิ่มสินค้า — ช้าและไม่จำเป็น)
- เขียนแบบ atomic: เขียนไฟล์ชั่วคราว → os.replace (ไฟดับกลางคันไฟล์เดิมไม่เสีย)
- ตะกร้าว่าง → ลบไฟล์ (ชำระ/พักบิล/ยกเลิกบิล แล้วไม่มีอะไรค้าง)
"""
from __future__ import annotations

import json
import logging
import os
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

from app import constants as C
from app.services.cart import Cart, CartItem, ChosenOption

log = logging.getLogger(__name__)
FILE = "open_cart.json"


@dataclass
class SavedCart:
    cart: Cart
    saved_at: datetime
    username: str


def _path(folder: Path | None = None) -> Path:
    return (folder or C.CACHE_DIR) / FILE


def cart_to_dict(cart: Cart) -> dict[str, Any]:
    return {
        "held_order_id": cart.held_order_id, "held_order_no": cart.held_order_no,
        "items": [{"product_id": i.product_id, "name": i.name, "base_price": str(i.base_price),
                   "unit_cost": str(i.unit_cost), "quantity": i.quantity, "track_stock": i.track_stock,
                   "options": [{"type": o.option_type, "name": o.option_name, "price_delta": str(o.price_delta)}
                               for o in i.options]} for i in cart.items],
    }


def cart_from_dict(data: dict[str, Any]) -> Cart:
    cart = Cart(held_order_id=data.get("held_order_id"), held_order_no=data.get("held_order_no"))
    for i in data.get("items", []):
        cart.items.append(CartItem(
            product_id=int(i["product_id"]), name=str(i["name"]), base_price=Decimal(i["base_price"]),
            unit_cost=Decimal(i["unit_cost"]), quantity=int(i["quantity"]), track_stock=bool(i.get("track_stock")),
            options=tuple(ChosenOption(o["type"], o["name"], Decimal(o["price_delta"])) for o in i.get("options", []))))
    return cart


def save(cart: Cart, username: str = "", folder: Path | None = None) -> None:
    path = _path(folder)
    try:
        if cart.is_empty():
            path.unlink(missing_ok=True)
            return
        path.parent.mkdir(parents=True, exist_ok=True)
        data = {"saved_at": datetime.now().isoformat(timespec="seconds"), "username": username, **cart_to_dict(cart)}
        tmp = path.with_suffix(".tmp")
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(data, fh, ensure_ascii=False)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
    except OSError:
        log.warning("cannot autosave cart", exc_info=True)   # บันทึกไม่ได้ ห้ามทำให้ขายไม่ได้


def load(folder: Path | None = None) -> SavedCart | None:
    path = _path(folder)
    if not path.exists():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        cart = cart_from_dict(data)
        if cart.is_empty():
            return None
        return SavedCart(cart, datetime.fromisoformat(data.get("saved_at", "")), str(data.get("username", "")))
    except (OSError, ValueError, KeyError, TypeError, ArithmeticError):
        log.warning("open_cart.json is corrupted — moved aside", exc_info=True)
        try:
            path.replace(path.with_suffix(".bad"))
        except OSError:
            pass
        return None


def clear(folder: Path | None = None) -> None:
    try:
        _path(folder).unlink(missing_ok=True)
    except OSError:
        pass
