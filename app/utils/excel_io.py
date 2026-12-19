"""Import/Export Excel (openpyxl) สำหรับเมนูและรายงาน"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from app.errors import AppError, ValidationError
from app.models import category, product
from app.models.product import Product, ProductOption
from app.utils.formatting import D

PRODUCT_HEADERS = ["ชื่อเมนู", "หมวด", "ราคา", "ต้นทุน", "บาร์โค้ด", "เปิดขาย", "ตัดสต็อก",
                   "สต็อกขั้นต่ำ", "ขนาด", "ความหวาน", "ท็อปปิ้ง"]
_HEAD_FILL = PatternFill("solid", fgColor="78C2AD")


def _style_header(ws: Any, ncols: int) -> None:
    for c in range(1, ncols + 1):
        cell = ws.cell(row=1, column=c)
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = _HEAD_FILL
        cell.alignment = Alignment(horizontal="center")
    ws.freeze_panes = "A2"


def _autofit(ws: Any) -> None:
    for col in ws.columns:
        width = max((len(str(c.value)) if c.value is not None else 0) for c in col)
        ws.column_dimensions[get_column_letter(col[0].column)].width = min(max(10, width + 3), 50)


def _opts_to_text(opts: list[ProductOption], t: str) -> str:
    # รูปแบบ: S:0; M:10; L:20
    return "; ".join(f"{o.option_name}:{o.price_delta.normalize():f}" for o in opts if o.option_type == t)


def _text_to_opts(text: Any, t: str) -> list[ProductOption]:
    out: list[ProductOption] = []
    if not text:
        return out
    for part in str(text).split(";"):
        part = part.strip()
        if not part:
            continue
        name, _, delta = part.partition(":")
        try:
            out.append(ProductOption(None, t, name.strip(), D(delta.strip() or 0)))
        except Exception:
            raise ValidationError(f"รูปแบบตัวเลือก \"{part}\" ไม่ถูกต้อง (ตัวอย่าง: S:0; M:10)") from None
    return out


def export_products(path: Path) -> int:
    items = product.list_products(with_options=True)
    wb = Workbook()
    ws = wb.active
    ws.title = "เมนู"
    ws.append(PRODUCT_HEADERS)
    for p in items:
        ws.append([p.name, p.category_name, float(p.price), float(p.cost), p.barcode or "",
                   "ใช่" if p.is_active else "ไม่", "ใช่" if p.track_stock else "ไม่", float(p.min_stock),
                   _opts_to_text(p.options, "size"), _opts_to_text(p.options, "sweetness"),
                   _opts_to_text(p.options, "topping")])
    _style_header(ws, len(PRODUCT_HEADERS))
    _autofit(ws)
    _save(wb, path)
    return len(items)


def _yes(v: Any, default: bool) -> bool:
    if v is None or str(v).strip() == "":
        return default
    return str(v).strip().lower() in ("ใช่", "yes", "y", "1", "true", "เปิด")


@dataclass
class ImportResult:
    created: int = 0
    updated: int = 0
    errors: list[str] = field(default_factory=list)


def import_products(path: Path) -> ImportResult:
    """อัปเดตเมนูเดิม (จับคู่ด้วยบาร์โค้ด หรือ ชื่อ+หมวด) หรือเพิ่มใหม่ ไม่แตะยอดสต็อก"""
    try:
        wb = load_workbook(path, read_only=True, data_only=True)
    except Exception as exc:
        raise AppError(f"เปิดไฟล์ Excel ไม่ได้: {exc}") from exc
    ws = wb.worksheets[0]
    rows = list(ws.iter_rows(values_only=True))
    if not rows:
        raise AppError("ไฟล์ว่าง")
    header = [str(h).strip() if h else "" for h in rows[0]]
    missing = [h for h in PRODUCT_HEADERS[:3] if h not in header]
    if missing:
        raise AppError("หัวตารางไม่ถูกต้อง ต้องมีคอลัมน์: " + ", ".join(missing) + "\n(ลอง Export ก่อนเพื่อดูรูปแบบ)")
    idx = {h: header.index(h) for h in PRODUCT_HEADERS if h in header}
    existing = product.list_products(with_options=True)
    by_barcode = {p.barcode: p for p in existing if p.barcode}
    by_name = {(p.name, p.category_name): p for p in existing}

    result = ImportResult()
    for n, row in enumerate(rows[1:], start=2):
        def col(h: str) -> Any:
            i = idx.get(h)
            return row[i] if i is not None and i < len(row) else None

        name = str(col("ชื่อเมนู") or "").strip()
        if not name:
            continue
        try:
            cat_name = str(col("หมวด") or "อื่น ๆ").strip()
            barcode = str(col("บาร์โค้ด") or "").strip() or None
            if barcode and barcode.endswith(".0"):  # Excel แปลงตัวเลขเป็น float
                barcode = barcode[:-2]
            match = by_barcode.get(barcode) if barcode else None
            match = match or by_name.get((name, cat_name))
            p = Product(
                id=match.id if match else None,
                category_id=category.get_or_create(cat_name),
                name=name, price=D(col("ราคา") or 0), cost=D(col("ต้นทุน") or 0), barcode=barcode,
                image_path=match.image_path if match else None,
                is_active=_yes(col("เปิดขาย"), True), track_stock=_yes(col("ตัดสต็อก"), False),
                min_stock=D(col("สต็อกขั้นต่ำ") or 0),
            )
            if any(h in idx for h in ("ขนาด", "ความหวาน", "ท็อปปิ้ง")):
                p.options = (_text_to_opts(col("ขนาด"), "size") + _text_to_opts(col("ความหวาน"), "sweetness")
                             + _text_to_opts(col("ท็อปปิ้ง"), "topping"))
            elif match:
                p.options = match.options
            product.save(p)
            if match:
                result.updated += 1
            else:
                result.created += 1
        except Exception as exc:  # แถวเดียวพัง ไม่ให้ทั้งไฟล์พัง
            from app.errors import friendly_message
            result.errors.append(f"แถว {n} ({name}): {friendly_message(exc)}")
    return result


def export_table(path: Path, sheets: dict[str, tuple[list[str], list[list[Any]]]]) -> None:
    """export หลายชีต: {ชื่อชีต: (หัวตาราง, แถว)}"""
    wb = Workbook()
    wb.remove(wb.active)
    for title, (headers, data) in sheets.items():
        ws = wb.create_sheet(title[:31])
        ws.append(headers)
        for r in data:
            ws.append([_cell(v) for v in r])
        _style_header(ws, len(headers))
        _autofit(ws)
    _save(wb, path)


def _cell(v: Any) -> Any:
    if isinstance(v, Decimal):
        return float(v)
    if isinstance(v, (date, datetime)):
        return v
    return v


def _save(wb: Workbook, path: Path) -> None:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        wb.save(path)
    except PermissionError:
        raise AppError("บันทึกไฟล์ไม่ได้ — ไฟล์อาจเปิดค้างอยู่ใน Excel ให้ปิดก่อนแล้วลองใหม่") from None
