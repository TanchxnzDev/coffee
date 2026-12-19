"""ค่าคงที่ทั้งหมดของแอป: path, สี, font, ขนาด, ข้อความ

รวมไว้ที่เดียวเพื่อให้ปรับหน้าตา/ข้อความได้โดยไม่ต้องไล่แก้หลายไฟล์
"""
from __future__ import annotations

import sys
from pathlib import Path

APP_NAME = "Coffee POS"
APP_VERSION = "1.2.2"
KEYRING_SERVICE = "coffee-pos"

# ---------------------------------------------------------------------------
# Path
#   APP_DIR  = โฟลเดอร์ที่เขียนไฟล์ได้ (config.ini, logs, backups, รูปสินค้า)
#              ตอนแพ็คเป็น .exe คือโฟลเดอร์ที่มี coffee-pos.exe
#   RES_DIR  = โฟลเดอร์ resource ที่แพ็คมากับแอป (schema.sql, assets)
#              ตอนแพ็คเป็น .exe คือ sys._MEIPASS (โฟลเดอร์ _internal)
# ---------------------------------------------------------------------------
if getattr(sys, "frozen", False):
    APP_DIR = Path(sys.executable).resolve().parent
    RES_DIR = Path(getattr(sys, "_MEIPASS", APP_DIR))
else:
    APP_DIR = Path(__file__).resolve().parent.parent
    RES_DIR = APP_DIR

CONFIG_PATH = APP_DIR / "config.ini"
SCHEMA_PATH = RES_DIR / "app" / "schema.sql"
ASSETS_DIR = RES_DIR / "assets"
SOUNDS_DIR = ASSETS_DIR / "sounds"
ICON_PATH = ASSETS_DIR / "icon.ico"

LOG_DIR = APP_DIR / "logs"
BACKUP_DIR_DEFAULT = APP_DIR / "backups"
PRODUCT_IMAGE_DIR = APP_DIR / "images" / "products"
RECEIPT_DIR = APP_DIR / "receipts"
EXPORT_DIR = APP_DIR / "exports"
CACHE_DIR = APP_DIR / "cache"

# ---------------------------------------------------------------------------
# หน้าตา
# ---------------------------------------------------------------------------
THEME = "minty-light"          # ttkbootstrap 2.x ใช้ชื่อธีมแบบ <ชื่อ>-light/-dark
FONT_CANDIDATES = ("Sarabun", "Leelawadee UI", "Tahoma", "Segoe UI")

FONT_SIZE_SMALL = 11
FONT_SIZE_BODY = 13
FONT_SIZE_LARGE = 16
FONT_SIZE_TITLE = 20
FONT_SIZE_HUGE = 28

PAD_S = 8
PAD_M = 16
PAD_L = 24

# bootstyle ที่ใช้ซ้ำ (ตาม spec: ขาย=success, ลบ=danger, ชำระ=warning)
STYLE_SELL = "success"
STYLE_DELETE = "danger"
STYLE_PAY = "warning"
STYLE_NEUTRAL = "light"
STYLE_INFO = "info"

COLOR_OK = "#2e9e5b"
COLOR_ERROR = "#d9534f"
COLOR_WARN = "#f0ad4e"
COLOR_MUTED = "#7a7a7a"
COLOR_CARD_BG = "#f4faf7"

PRODUCT_THUMB_SIZE = (96, 96)
CARD_WIDTH = 150                 # ความกว้างการ์ดเมนู (px) ใช้คำนวณจำนวนคอลัมน์

# ---------------------------------------------------------------------------
# ธุรกิจ
# ---------------------------------------------------------------------------
PAYMENT_METHODS: dict[str, str] = {"cash": "เงินสด", "qr": "QR พร้อมเพย์", "card": "บัตร"}
ORDER_STATUS: dict[str, str] = {"completed": "ชำระแล้ว", "voided": "ยกเลิก", "held": "พักบิล"}
OPTION_TYPES: dict[str, str] = {"size": "ขนาด", "sweetness": "ความหวาน", "topping": "ท็อปปิ้ง"}
STOCK_TYPES: dict[str, str] = {
    "receive": "รับเข้า", "use": "เบิกใช้", "adjust": "ปรับยอด",
    "sell": "ขาย", "void": "คืนจากยกเลิกบิล", "count": "ปรับจากตรวจนับ",
}
COUNT_FREQUENCIES: dict[str, str] = {"none": "ไม่กำหนด", "daily": "ทุกวัน", "weekly": "ทุก 7 วัน", "monthly": "ทุกเดือน"}
COUNT_PERIODS: dict[str, str] = {"due": "ถึงรอบวันนี้ (ทั้งหมด)", "daily": "รอบรายวัน", "weekly": "รอบ 7 วัน",
                                 "monthly": "รอบรายเดือน", "all": "สินค้าทุกรายการที่ตัดสต็อก"}
COUNT_STATUS: dict[str, str] = {"draft": "กำลังนับ", "completed": "ยืนยันแล้ว", "cancelled": "ยกเลิก"}
ROLES: dict[str, str] = {"admin": "ผู้ดูแล", "staff": "พนักงาน"}

# บาร์โค้ด: ปืนสแกน (HID) พิมพ์เร็วมาก ช่วงห่างระหว่างตัวอักษรไม่เกินค่านี้ถือว่าเป็นการสแกน
BARCODE_MAX_INTERVAL_MS = 60
BARCODE_MIN_LENGTH = 4

DB_STATUS_POLL_MS = 5000

# ---------------------------------------------------------------------------
# ข้อความที่พนักงานเห็น (ภาษาไทย ไม่ใช่ traceback)
# ---------------------------------------------------------------------------
MSG_DB_DOWN = "เชื่อมต่อฐานข้อมูลไม่ได้\nตรวจสอบว่าเปิด XAMPP (MySQL) แล้ว แล้วลองใหม่อีกครั้ง"
MSG_DB_LOST = "การเชื่อมต่อฐานข้อมูลหลุด ระบบกำลังลองเชื่อมต่อใหม่\nหากยังไม่ได้ ให้ตรวจสอบ XAMPP / ไฟ / สายแลน"
MSG_UNKNOWN = "เกิดข้อผิดพลาดที่ไม่คาดคิด ระบบบันทึกรายละเอียดไว้ในไฟล์ log แล้ว\nกรุณาแจ้งผู้ดูแลระบบ"
MSG_DUPLICATE = "ข้อมูลซ้ำกับที่มีอยู่แล้ว"
MSG_IN_USE = "ลบไม่ได้ เพราะข้อมูลนี้ถูกใช้งานอยู่ (เช่น มีประวัติการขาย)"

# ชื่อการกระทำใน audit_log สำหรับแสดงผล (action ที่ไม่มีในนี้แสดงตามรหัส)
AUDIT_ACTIONS: dict[str, str] = {
    "login": "เข้าสู่ระบบ", "logout": "ออกจากระบบ", "login_failed": "เข้าสู่ระบบไม่สำเร็จ",
    "password_changed": "เปลี่ยนรหัสผ่าน", "reset_password": "ตั้งรหัสผ่านให้ผู้อื่น",
    "lock": "ล็อกหน้าจอ", "lock_auto": "ล็อกหน้าจอ (อัตโนมัติ)", "unlock": "ปลดล็อก", "unlock_failed": "ปลดล็อกไม่สำเร็จ",
    "void_order": "ยกเลิกบิล (void)", "cart_restored": "กู้คืนตะกร้า",
    "product_created": "เพิ่มเมนู", "product_updated": "แก้ไขเมนู", "product_deleted": "ลบเมนู",
    "product_deactivated": "ปิดขายเมนู", "tax_invoice_issued": "ออกใบกำกับภาษี", "tax_invoice_cancelled": "ยกเลิกใบกำกับภาษี",
    "category_created": "เพิ่มหมวด", "category_updated": "แก้ไขหมวด",
    "category_deleted": "ลบหมวด", "user_created": "เพิ่มผู้ใช้", "user_updated": "แก้ไขผู้ใช้",
    "stock_adjust": "ปรับยอดสต็อก", "stock_count_complete": "ยืนยันใบตรวจนับ", "stock_count_cancel": "ยกเลิกใบตรวจนับ",
    "setting_changed": "เปลี่ยนการตั้งค่า", "restore": "กู้คืนข้อมูล",
}
