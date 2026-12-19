from __future__ import annotations

import json
import threading
from decimal import Decimal

import pytest

from app.config import ShopConfig
from app.errors import PermissionDenied, ValidationError
from app.models import order, product, tax_invoice
from app.models.tax_invoice import Buyer
from app.services.cart import Cart, CartItem
from app.models.payment import make_payment

SHOP = ShopConfig(name="ร้านทดสอบ", legal_name="บริษัท ทดสอบ จำกัด", tax_id="0105500000001", vat_enabled=True,
                  vat_rate=7.0, address="1 ถนนทดสอบ")


def _sale(qty: int = 1) -> int:
    p = product.find_by_barcode("8850000000011")
    cart = Cart()
    cart.add(CartItem(p.id, p.name, p.price, p.cost, quantity=qty))
    return order.save_order(cart, None, "completed", make_payment("cash", cart.total))[0]


def test_issue_numbers_amounts_and_snapshot(db):
    oid = _sale(2)
    inv = tax_invoice.issue(oid, Buyer("บริษัท ลูกค้า จำกัด", "1", "0105511111111", "2 ถนนลูกค้า"), None, SHOP,
                            reference="PO-1", note="ทดสอบ")
    assert inv.invoice_no.startswith("INV-") and inv.invoice_no.endswith("-0001")
    assert inv.buyer.branch == "สาขาที่ 00001"
    assert inv.vat_amount + inv.before_vat == inv.grand_total
    assert inv.seller["tax_id"] == "0105500000001" and inv.seller["legal_name"] == "บริษัท ทดสอบ จำกัด"
    # แก้ข้อมูลลูกค้า/ร้านภายหลัง → ใบเดิมไม่เปลี่ยน
    db.execute("UPDATE customers SET name='ชื่อใหม่'")
    SHOP2 = ShopConfig(**{**SHOP.__dict__, "legal_name": "บริษัทเปลี่ยนชื่อ"})
    again = tax_invoice.get(inv.id)
    assert again.buyer.name == "บริษัท ลูกค้า จำกัด" and again.seller["legal_name"] == "บริษัท ทดสอบ จำกัด"
    assert SHOP2.legal_name != again.seller["legal_name"]
    second = tax_invoice.issue(_sale(), Buyer("คุณเอ"), None, SHOP)
    assert second.invoice_no.endswith("-0002")


def test_one_active_invoice_per_order_and_reissue(db):
    oid = _sale()
    first = tax_invoice.issue(oid, Buyer("คุณบี"), None, SHOP)
    with pytest.raises(ValidationError, match="ออกใบกำกับภาษีแล้ว"):
        tax_invoice.issue(oid, Buyer("คุณบี"), None, SHOP)
    tax_invoice.cancel(first.id, None, "ชื่อผิด")
    new = tax_invoice.issue(oid, Buyer("คุณบี ถูกต้อง"), None, SHOP)
    assert new.invoice_no != first.invoice_no and new.replaces_no == first.invoice_no
    assert tax_invoice.active_for_order(oid).id == new.id


def test_void_blocked_until_invoice_cancelled(db):
    oid = _sale()
    inv = tax_invoice.issue(oid, Buyer("คุณซี"), None, SHOP)
    with pytest.raises(ValidationError, match="ยกเลิกใบกำกับภาษีก่อน"):
        order.void_order(oid, None, "ลูกค้าคืน")
    tax_invoice.cancel(inv.id, None, "ลูกค้าคืนของ")
    order.void_order(oid, None, "ลูกค้าคืน")
    with pytest.raises(ValidationError, match="เฉพาะบิลที่ชำระแล้ว"):
        tax_invoice.issue(oid, Buyer("คุณซี"), None, SHOP)


def test_rules(db):
    oid = _sale()
    with pytest.raises(ValidationError, match="จด VAT"):
        tax_invoice.issue(oid, Buyer("คุณดี"), None, ShopConfig(name="ร้าน", tax_id=""))
    with pytest.raises(ValidationError, match="13 หลัก"):
        tax_invoice.issue(oid, Buyer("คุณดี", tax_id="12345"), None, SHOP)
    with pytest.raises(ValidationError, match="ชื่อผู้ซื้อ"):
        tax_invoice.issue(oid, Buyer("  "), None, SHOP)
    staff = db.scalar("SELECT id FROM users WHERE role='staff' LIMIT 1")
    if staff is None:
        db.execute("INSERT INTO users (username, password_hash, full_name, role) VALUES ('st','x','st','staff')")
        staff = db.scalar("SELECT id FROM users WHERE username='st'")
    inv = tax_invoice.issue(oid, Buyer("คุณดี"), staff, SHOP)              # พนักงานออกได้
    with pytest.raises(PermissionDenied):
        tax_invoice.cancel(inv.id, staff, "ลอง")                          # แต่ยกเลิกไม่ได้
    acts = [r["action"] for r in db.query("SELECT action FROM audit_log WHERE action LIKE 'tax_invoice%%'")]
    assert "tax_invoice_issued" in acts


def test_customer_remembered_and_searchable(db):
    tax_invoice.issue(_sale(), Buyer("บริษัท จำได้ จำกัด", "", "0105522222222", phone="0800000000"), None, SHOP)
    tax_invoice.issue(_sale(), Buyer("บริษัท จำได้ จำกัด (ใหม่)", "", "0105522222222"), None, SHOP)
    found = tax_invoice.search_customers("0105522222222")
    assert len(found) == 1 and found[0]["name"] == "บริษัท จำได้ จำกัด (ใหม่)"


def test_numbers_unique_under_concurrency(db_cfg):
    from app import database

    oids = [_sale() for _ in range(4)]          # pool ของ test มี 5 การเชื่อมต่อ
    nums: list[str] = []
    errors: list[BaseException] = []

    def worker(oid: int) -> None:
        try:
            nums.append(tax_invoice.issue(oid, Buyer("พร้อมกัน"), None, SHOP).invoice_no)
        except BaseException as exc:      # noqa: BLE001
            errors.append(exc)

    threads = [threading.Thread(target=worker, args=(o,)) for o in oids]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert not errors, [repr(e.__cause__ or e.__context__) for e in errors]
    assert len(set(nums)) == 4
    seqs = sorted(int(n.rsplit("-", 1)[1]) for n in nums)
    assert seqs == list(range(seqs[0], seqs[0] + 4))


def test_pdf_html_and_edge(db, tmp_path):
    from app.utils import tax_invoice_pdf as P

    oid = _sale(2)
    inv = tax_invoice.issue(oid, Buyer("บริษัท <ทดสอบ> & ลูก", tax_id="0105533333333", email="a@b.c"), None, SHOP,
                            note="หมายเหตุ")
    items = order.get_order(oid).items
    html = P.build_html(inv, items)
    assert "ต้นฉบับ" in html and "สำเนา" in html and inv.invoice_no in html
    assert "&lt;ทดสอบ&gt; &amp; ลูก" in html                      # escape ข้อความจากผู้ใช้
    assert "บาทถ้วน" in html or "สตางค์" in html
    assert "ต้นฉบับ" not in P.build_html(inv, items, reprint=True)
    if P.find_edge() is None:
        pytest.skip("ไม่มี Microsoft Edge")
    pdf = P.make_pdf(inv, items, None, out_dir=tmp_path)
    assert pdf.read_bytes()[:4] == b"%PDF" and not pdf.with_suffix(".html").exists()
