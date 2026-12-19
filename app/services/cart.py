"""ตะกร้าสินค้า (logic ล้วน ไม่ผูก UI และไม่แตะ DB) — ทดสอบด้วย pytest ได้ง่าย"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any

from app.errors import ValidationError
from app.utils.formatting import D


@dataclass(frozen=True)
class ChosenOption:
    option_type: str
    option_name: str
    price_delta: Decimal

    def to_dict(self) -> dict[str, Any]:
        return {"type": self.option_type, "name": self.option_name, "price_delta": str(self.price_delta)}


@dataclass
class CartItem:
    product_id: int
    name: str
    base_price: Decimal
    unit_cost: Decimal
    options: tuple[ChosenOption, ...] = ()
    quantity: int = 1
    track_stock: bool = False

    @property
    def unit_price(self) -> Decimal:
        return D(self.base_price + sum((o.price_delta for o in self.options), Decimal(0)))

    @property
    def subtotal(self) -> Decimal:
        return D(self.unit_price * self.quantity)

    @property
    def key(self) -> tuple[Any, ...]:
        """สินค้าเดียวกัน + ตัวเลือกเหมือนกัน = รวมเป็นบรรทัดเดียว"""
        return (self.product_id, tuple(sorted((o.option_type, o.option_name) for o in self.options)))

    @property
    def options_text(self) -> str:
        return ", ".join(o.option_name for o in self.options)

    @property
    def display_name(self) -> str:
        return f"{self.name} ({self.options_text})" if self.options else self.name

    def options_json(self) -> str:
        return json.dumps([o.to_dict() for o in self.options], ensure_ascii=False)


@dataclass
class Cart:
    items: list[CartItem] = field(default_factory=list)
    held_order_id: int | None = None      # ถ้าเรียกบิลพักกลับมา จะจำ id ไว้เพื่ออัปเดตบิลเดิม
    held_order_no: str | None = None

    def add(self, item: CartItem) -> tuple[int, bool]:
        """เพิ่มสินค้า คืนค่า (index, merged) — merged=True ถ้ามีอยู่แล้วและแค่เพิ่มจำนวน"""
        if item.quantity <= 0:
            raise ValidationError("จำนวนต้องมากกว่า 0")
        for i, existing in enumerate(self.items):
            if existing.key == item.key:
                existing.quantity += item.quantity
                return i, True
        self.items.append(item)
        return len(self.items) - 1, False

    def set_quantity(self, index: int, quantity: int) -> None:
        if quantity <= 0:
            self.remove(index)
        else:
            self.items[index].quantity = quantity

    def change_quantity(self, index: int, delta: int) -> None:
        self.set_quantity(index, self.items[index].quantity + delta)

    def remove(self, index: int) -> None:
        del self.items[index]

    def clear(self) -> None:
        self.items.clear()
        self.held_order_id = None
        self.held_order_no = None

    @property
    def total(self) -> Decimal:
        return D(sum((i.subtotal for i in self.items), Decimal(0)))

    @property
    def count(self) -> int:
        return sum(i.quantity for i in self.items)

    def is_empty(self) -> bool:
        return not self.items
