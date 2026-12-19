from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest

from app.errors import ValidationError
from app.models import category, order, product, report, stock, user
from app.models.payment import make_payment, quick_cash_amounts
from app.models.product import Product
from app.services.cart import Cart, CartItem, ChosenOption


def _item(p: Product, qty: int = 1, opts: tuple[ChosenOption, ...] = ()) -> CartItem:
    return CartItem(product_id=p.id or 0, name=p.name, base_price=p.price, unit_cost=p.cost,
                    options=opts, quantity=qty, track_stock=p.track_stock)


def test_schema_is_idempotent(db):
    db.init_schema()  # รันซ้ำต้องไม่พัง
    assert db.scalar("SELECT COUNT(*) FROM categories") == 3


def test_thai_and_emoji_roundtrip(db):
    cat_id = category.get_or_create("เมนูพิเศษ 🎉")
    pid = product.save(Product(None, cat_id, "ช็อกโกแลตปั่น 🍫", Decimal("59")))
    assert product.get(pid).name == "ช็อกโกแลตปั่น 🍫"


def test_duplicate_barcode_rejected(db):
    cat_id = category.list_all()[0].id
    with pytest.raises(ValidationError):
        product.save(Product(None, cat_id, "ซ้ำ", Decimal("10"), barcode="8850000000011"))


def test_auth(db):
    assert user.authenticate("admin", "admin") is not None
    assert user.authenticate("admin", "wrong") is None


def test_cannot_demote_last_admin(db):
    admin = user.authenticate("admin", "admin")
    admin.role = "staff"
    with pytest.raises(ValidationError):
        user.save(admin)


def test_cart_merges_same_options():
    cart = Cart()
    opt = (ChosenOption("size", "L", Decimal("20")),)
    item = CartItem(1, "ลาเต้", Decimal("55"), Decimal("16"), opt)
    cart.add(item)
    _, merged = cart.add(CartItem(1, "ลาเต้", Decimal("55"), Decimal("16"), opt))
    assert merged and cart.count == 2 and cart.total == Decimal("150.00")
    cart.add(CartItem(1, "ลาเต้", Decimal("55"), Decimal("16")))
    assert len(cart.items) == 2


def test_payment_validation():
    with pytest.raises(ValidationError):
        make_payment("cash", Decimal("100"), Decimal("0"), Decimal("50"))
    p = make_payment("cash", Decimal("100"), Decimal("10"), Decimal("100"))
    assert p.grand_total == Decimal("90.00") and p.change == Decimal("10.00")
    assert make_payment("qr", Decimal("100")).change == 0
    assert quick_cash_amounts(Decimal("65"))[:3] == [Decimal("65.00"), Decimal("100"), Decimal("500")]


def test_sale_deducts_stock_and_void_restores(db):
    croissant = product.find_by_barcode("8850000000011")
    stock.receive(croissant.id, Decimal("10"), "รับของ", None)
    cart = Cart()
    cart.add(_item(croissant, 3))
    pay = make_payment("cash", cart.total, Decimal("0"), Decimal("500"))
    oid, no = order.save_order(cart, None, "completed", pay)
    assert no.endswith("-0001")
    assert product.get(croissant.id).stock_qty == Decimal("7.00")

    s = report.summary(date.today(), date.today())
    assert s["bills"] == 1 and s["revenue"] == Decimal("195.00") and s["profit"] == Decimal("120.00")
    assert report.top_products(date.today(), date.today())[0]["qty"] == 3

    order.void_order(oid, None, "ลูกค้าเปลี่ยนใจ")
    assert product.get(croissant.id).stock_qty == Decimal("10.00")
    assert report.summary(date.today(), date.today())["bills"] == 0
    types = [m.type for m in stock.movements(croissant.id)]
    assert types == ["void", "sell", "receive"]


def test_hold_and_resume(db):
    latte = [p for p in product.list_products(search="ลาเต้", with_options=True)][0]
    cart = Cart()
    size_l = next(o for o in latte.options if o.option_name == "L")
    cart.add(_item(latte, 2, (ChosenOption("size", "L", size_l.price_delta),)))
    oid, no = order.save_order(cart, None, "held")
    assert [o.order_no for o in order.list_held()] == [no]

    resumed = order.load_into_cart(oid)
    assert resumed.total == Decimal("150.00") and resumed.held_order_id == oid
    pay = make_payment("qr", resumed.total)
    oid2, no2 = order.save_order(resumed, None, "completed", pay)
    assert (oid2, no2) == (oid, no)
    assert order.list_held() == []


def test_stock_adjust_requires_reason(db):
    brownie = product.find_by_barcode("8850000000028")
    with pytest.raises(ValidationError):
        stock.adjust(brownie.id, Decimal("4"), "", None)
    assert stock.adjust(brownie.id, Decimal("4"), "นับสต็อก", None) == Decimal("4.00")
    assert any(p.id == brownie.id for p in product.low_stock())


def test_delete_sold_product_deactivates(db):
    cake = product.find_by_barcode("8850000000035")
    cart = Cart()
    cart.add(_item(cake))
    order.save_order(cart, None, "completed", make_payment("card", cart.total))
    assert product.delete(cake.id) == "deactivated"
    assert product.get(cake.id).is_active is False
