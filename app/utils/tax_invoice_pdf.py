"""ใบกำกับภาษีเต็มรูป A4 → PDF

สร้างเป็น HTML แล้วให้ Microsoft Edge (มีในทุกเครื่อง Windows 10/11) แปลงเป็น PDF แบบ headless
→ ภาษาไทยวางสระ/วรรณยุกต์ถูก, ข้อความใน PDF ค้นหา/คัดลอกได้, ไม่ต้องลงโปรแกรมเพิ่ม
ถ้าไม่มี Edge: บันทึก HTML ไว้ให้เปิดด้วยเบราว์เซอร์แล้วสั่งพิมพ์เป็น PDF เอง
"""
from __future__ import annotations

import base64
import html
import logging
import os
import subprocess
import time
from pathlib import Path
from typing import Any

from app import constants as C
from app.errors import AppError
from app.utils.formatting import money
from app.utils.thaitext import baht_text

log = logging.getLogger(__name__)

OUT_DIR = C.EXPORT_DIR / "tax_invoices"


def _e(v: Any) -> str:
    return html.escape(str(v or ""))


def _n(v: Any) -> str:
    return money(v, symbol=False)


CSS = """
@page { size: A4; margin: 14mm 14mm 12mm 14mm; }
* { box-sizing: border-box; }
body { font-family: "Leelawadee UI", "Leelawadee", Tahoma, sans-serif; font-size: 10.5pt; color: #111827;
       margin: 0; -webkit-print-color-adjust: exact; print-color-adjust: exact; }
.page { position: relative; min-height: 268mm; display: flex; flex-direction: column; }
.page + .page { break-before: page; }
.head { display: flex; justify-content: space-between; gap: 8mm; padding-bottom: 4mm;
        border-bottom: 1px solid #d1d5db; }
.seller { display: flex; gap: 4mm; max-width: 60%; }
.seller img { max-width: 22mm; max-height: 22mm; object-fit: contain; }
.seller .name { font-size: 15pt; font-weight: 700; letter-spacing: .5px; }
.seller .legal { font-weight: 700; margin-top: 1mm; }
.seller div { line-height: 1.45; }
.doc { text-align: right; }
.doc h1 { font-size: 19pt; margin: 0; letter-spacing: 1px; }
.doc .copy { font-size: 12pt; font-weight: 700; margin-top: 1mm; }
.doc .en { font-size: 7.5pt; letter-spacing: 1.5px; color: #6b7280; margin-bottom: 3mm; }
.meta { border-collapse: collapse; margin-left: auto; }
.meta td { padding: .6mm 0 .6mm 3mm; text-align: left; }
.meta td:first-child { font-weight: 700; color: #374151; }
.buyer { display: flex; margin: 5mm 0; border: 1px solid #e5e7eb; border-radius: 2mm; background: #f9fafb;
         padding: 3.5mm 4mm; gap: 6mm; }
.buyer > div { flex: 1; line-height: 1.5; }
.buyer > div + div { border-left: 1px solid #e5e7eb; padding-left: 6mm; }
.label { font-size: 8pt; color: #6b7280; }
.buyer .bname { font-size: 12pt; font-weight: 700; }
table.items { width: 100%; border-collapse: collapse; }
.items th { background: #f3f4f6; border-top: 1.5px solid #9ca3af; border-bottom: 1px solid #d1d5db;
            padding: 2.2mm 2mm; font-size: 9pt; text-align: right; }
.items td { padding: 2.2mm 2mm; border-bottom: 1px solid #f3f4f6; text-align: right; vertical-align: top; }
.items .l { text-align: left; }
.items .c { text-align: center; width: 9mm; }
.opt { color: #6b7280; font-size: 9pt; }
.sum { display: flex; gap: 6mm; margin-top: 4mm; }
.sum .left { flex: 1; }
.words { background: #f3f4f6; border-left: 3px solid #111827; padding: 3mm 4mm; font-weight: 700; border-radius: 1mm; }
.note { margin-top: 3mm; background: #fffbeb; border-left: 3px solid #f59e0b; padding: 2.5mm 4mm; font-size: 9pt;
        border-radius: 1mm; }
.totals { width: 46%; border-collapse: collapse; }
.totals td { padding: 1.3mm 2mm; text-align: right; }
.totals td:first-child { text-align: left; color: #374151; }
.totals tr.grand td { border-top: 2px solid #111827; background: #f3f4f6; font-weight: 700; font-size: 12pt;
                      padding: 3mm 2mm; }
.sign { display: flex; justify-content: space-between; margin-top: auto; padding-top: 18mm; gap: 10mm; }
.sign > div { width: 62mm; text-align: center; font-size: 9pt; color: #374151; }
.sign .line { border-top: 1px dashed #9ca3af; margin-bottom: 1.5mm; }
.foot { text-align: center; font-size: 7.5pt; letter-spacing: 1.5px; color: #9ca3af; margin-top: 6mm; }
.void { position: absolute; top: 95mm; left: 0; right: 0; text-align: center; font-size: 70pt; font-weight: 700;
        color: rgba(220, 38, 38, .16); transform: rotate(-24deg); pointer-events: none; }
"""


def _page(inv: Any, items: list[Any], logo_b64: str, copy_th: str, copy_en: str) -> str:
    s, b = inv.seller, inv.buyer
    rows = []
    for i, it in enumerate(items, 1):
        opt = f'<div class="opt">{_e(it.options_text)}</div>' if getattr(it, "options_text", "") else ""
        rows.append(f'<tr><td class="c">{i}</td><td class="l">{_e(it.product_name)}{opt}</td>'
                    f'<td>{it.quantity:,}</td><td>{_n(it.unit_price)}</td><td><b>{_n(it.subtotal)}</b></td></tr>')
    meta = [("เลขที่", inv.invoice_no), ("วันที่", f"{inv.invoice_date:%d/%m/%Y}"),
            ("อ้างอิงใบเสร็จ", inv.order_no)]
    if inv.reference:
        meta.append(("อ้างอิง", inv.reference))
    if inv.replaces_no:
        meta.append(("แทนใบเลขที่", inv.replaces_no))
    if inv.issued_by_name:
        meta.append(("ผู้ออก", inv.issued_by_name))
    meta_html = "".join(f"<tr><td>{_e(k)}</td><td>: {_e(v)}</td></tr>" for k, v in meta)
    logo = f'<img src="data:image/png;base64,{logo_b64}">' if logo_b64 else ""
    rate = f"{float(inv.vat_rate):g}"
    discount_rows = (f'<tr><td>ส่วนลด</td><td>{_n(inv.discount)} บาท</td></tr>'
                     f'<tr><td>จำนวนเงินหลังหักส่วนลด</td><td>{_n(inv.grand_total)} บาท</td></tr>'
                     if inv.discount else "")
    note = f'<div class="note"><b>หมายเหตุ:</b> {_e(inv.note)}</div>' if inv.note else ""
    void = '<div class="void">ยกเลิก</div>' if inv.status == "cancelled" else ""
    buyer_lines = "".join(f"<div>{_e(x)}</div>" for x in (b.address,) if x)
    return f"""
<section class="page">{void}
  <div class="head">
    <div class="seller">{logo}
      <div>
        <div class="name">{_e(s.get("name"))}</div>
        <div class="legal">{_e(s.get("legal_name"))} ({_e(s.get("branch"))})</div>
        <div>{_e(s.get("address"))}</div>
        <div>เลขประจำตัวผู้เสียภาษี {_e(s.get("tax_id"))}</div>
        {f'<div>โทร. {_e(s.get("phone"))}</div>' if s.get("phone") else ""}
      </div>
    </div>
    <div class="doc">
      <h1>ใบกำกับภาษี / ใบเสร็จรับเงิน</h1>
      <div class="copy">{_e(copy_th)}</div>
      <div class="en">TAX INVOICE / RECEIPT ({_e(copy_en)})</div>
      <table class="meta">{meta_html}</table>
    </div>
  </div>
  <div class="buyer">
    <div>
      <div class="label">ลูกค้า / ผู้ซื้อ</div>
      <div class="bname">{_e(b.name)} ({_e(b.branch)})</div>
      {buyer_lines}
      <div><b>เลขประจำตัวผู้เสียภาษี:</b> {_e(b.tax_id) or "-"}</div>
    </div>
    <div>
      <div><b>ชื่อผู้ติดต่อ:</b> {_e(b.contact) or "-"}</div>
      <div><b>เบอร์โทร:</b> {_e(b.phone) or "-"}</div>
      <div><b>อีเมล:</b> {_e(b.email) or "-"}</div>
    </div>
  </div>
  <table class="items">
    <thead><tr><th class="c">#</th><th class="l">รายละเอียด</th><th>จำนวน</th><th>ราคาต่อหน่วย</th>
    <th>มูลค่า</th></tr></thead>
    <tbody>{"".join(rows)}</tbody>
  </table>
  <div class="sum">
    <div class="left"><div class="words">({_e(baht_text(inv.grand_total))})</div>{note}</div>
    <table class="totals">
      <tr><td>รวมเป็นเงิน</td><td>{_n(inv.total)} บาท</td></tr>
      {discount_rows}
      <tr><td>ราคาไม่รวมภาษีมูลค่าเพิ่ม</td><td>{_n(inv.before_vat)} บาท</td></tr>
      <tr><td>ภาษีมูลค่าเพิ่ม {rate}%</td><td>{_n(inv.vat_amount)} บาท</td></tr>
      <tr class="grand"><td>จำนวนเงินรวมทั้งสิ้น</td><td>{_n(inv.grand_total)} บาท</td></tr>
    </table>
  </div>
  <div class="sign">
    <div><div class="line"></div>ผู้รับเงิน<br>วันที่ ..... / ..... / ..........</div>
    <div><div class="line"></div>ผู้มีอำนาจลงนาม<br>วันที่ ..... / ..... / ..........</div>
  </div>
  <div class="foot">{_e(s.get("footer") or "ขอบคุณที่ใช้บริการ")} · {_e(s.get("name"))}</div>
</section>"""


def build_html(inv: Any, items: list[Any], logo_png: bytes | None = None, reprint: bool = False) -> str:
    logo_b64 = base64.b64encode(logo_png).decode() if logo_png else ""
    pages = ([("สำเนา (พิมพ์ซ้ำ)", "COPY")] if reprint else [("ต้นฉบับ", "ORIGINAL"), ("สำเนา", "COPY")])
    body = "".join(_page(inv, items, logo_b64, th, en) for th, en in pages)
    return (f'<!DOCTYPE html><html lang="th"><head><meta charset="utf-8"><title>{_e(inv.invoice_no)}</title>'
            f"<style>{CSS}</style></head><body>{body}</body></html>")


def find_edge() -> str | None:
    for base in (os.environ.get("ProgramFiles(x86)"), os.environ.get("ProgramFiles"), os.environ.get("LOCALAPPDATA")):
        if base:
            p = Path(base) / "Microsoft" / "Edge" / "Application" / "msedge.exe"
            if p.exists():
                return str(p)
    return None


def to_pdf(html_text: str, out_pdf: Path, timeout: int = 60) -> Path:
    """คืน path ของ PDF — ถ้าไม่มี Edge จะ raise AppError พร้อมบอกไฟล์ HTML ที่บันทึกไว้แทน"""
    out_pdf.parent.mkdir(parents=True, exist_ok=True)
    src = out_pdf.with_suffix(".html")
    src.write_text(html_text, encoding="utf-8")
    edge = find_edge()
    if not edge:
        raise AppError(f"ไม่พบ Microsoft Edge สำหรับสร้าง PDF\nบันทึกเป็นไฟล์ HTML แทนแล้ว: {src}\n"
                       "เปิดด้วยเบราว์เซอร์แล้วสั่งพิมพ์ → บันทึกเป็น PDF")
    if out_pdf.exists():
        out_pdf.unlink()
    profile = C.APP_DIR / "cache" / "edge-pdf"           # โปรไฟล์แยก ไม่ยุ่งกับ Edge ที่ผู้ใช้เปิดอยู่
    cmd = [edge, "--headless=new", "--disable-gpu", "--no-first-run", "--no-default-browser-check",
           "--disable-extensions", f"--user-data-dir={profile}", "--no-pdf-header-footer",
           "--print-to-pdf-no-header", f"--print-to-pdf={out_pdf}", src.resolve().as_uri()]
    try:
        subprocess.run(cmd, timeout=timeout, capture_output=True,
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except subprocess.TimeoutExpired as exc:
        raise AppError("สร้าง PDF ใช้เวลานานเกินไป ลองใหม่อีกครั้ง") from exc
    for _ in range(20):                                    # Edge เขียนไฟล์เสร็จช้ากว่าที่ process จบเล็กน้อย
        if out_pdf.exists() and out_pdf.stat().st_size > 0:
            break
        time.sleep(0.1)
    else:
        raise AppError(f"สร้าง PDF ไม่สำเร็จ — ไฟล์ HTML อยู่ที่ {src}")
    try:
        src.unlink()
    except OSError:
        pass
    return out_pdf


def make_pdf(inv: Any, items: list[Any], logo_png: bytes | None, reprint: bool = False,
             out_dir: Path | None = None) -> Path:
    name = f"{inv.invoice_no}{'-copy' if reprint else ''}{'-cancelled' if inv.status == 'cancelled' else ''}.pdf"
    return to_pdf(build_html(inv, items, logo_png, reprint), (out_dir or OUT_DIR) / name)
