# แผนพัฒนา Coffee POS (Tkinter + ttkbootstrap + MySQL)

## 0. สภาพเครื่องตอนนี้
- `D:\coffee` ว่าง → เริ่มจากศูนย์
- Python 3.15.2 (มี openpyxl, Pillow แล้ว)
- **ยังไม่มี MySQL** (ไม่มี service, ไม่มี `mysql`/`mysqldump` ใน PATH)
- ยังไม่มี ttkbootstrap, mysql-connector-python, PyInstaller, keyring

## 1. จุดที่ต้องปรับจาก spec เดิม
| ประเด็น | ปรับเป็น | เหตุผล |
|---|---|---|
| `orders.change` | `change_amount` | `CHANGE` เป็น reserved word ของ MySQL |
| `settings.key` | `setting_key` / `setting_value` | `KEY` เป็น reserved word |
| `products` ไม่มียอดคงเหลือ | เพิ่ม `stock_qty`, `track_stock` | กาแฟชงไม่ต้องตัดสต็อก แต่เบเกอรี่ต้องตัด |
| หน้าสต็อกไม่อยู่ในโครงสร้างโฟลเดอร์ | เพิ่ม `models/stock.py`, `ui/stock_screen.py` | |
| ไม่มีหน้า login | เพิ่ม `ui/login_window.py` | ต้องมีเพื่อแยกสิทธิ์ admin/พนักงาน |
| order ที่ "พักบิล" | เก็บใน `orders` status=`held` | ปิดแอปแล้วบิลพักไม่หาย |
| Python 3.15 | ใช้ 3.15 ได้ (ทดสอบแล้ว: ttkbootstrap 2.2, PyInstaller 6.22, Tk 9.0) | เดิมกังวลเรื่องความเข้ากันได้ ทดสอบแล้วผ่าน |
| รหัสผ่าน DB | Windows Credential Manager ผ่าน `keyring` | ไม่เก็บ password ใน config.ini |
| รหัสผ่านผู้ใช้ | PBKDF2-SHA256 (hashlib, มี salt) | ไม่ต้องพึ่ง lib เพิ่ม |
| ตารางเพิ่มเติม | `audit_log` (ใคร void บิล / ปรับสต็อก) | ใช้ตอนตรวจสอบย้อนหลัง |

## 2. สถาปัตยกรรม
```
coffee-pos/
├── main.py                 # จุดเริ่ม: logging → config → DB → login → main window
├── config.ini              # host/port/db/user, ข้อมูลร้าน (ไม่มี password)
├── requirements.txt
├── README.md
├── STAFF_GUIDE.md          # คู่มือพนักงาน 1 หน้า
├── app/
│   ├── config.py           # อ่าน/เขียน config.ini + keyring
│   ├── constants.py        # สี, font, padding, path, ข้อความ error ภาษาไทย
│   ├── database.py         # connection pool, reconnect+retry, transaction context manager, init schema
│   ├── schema.sql
│   ├── errors.py           # DBError/ValidationError → แปลงเป็นข้อความไทย
│   ├── models/             # category, product, product_option, order, payment, stock, user, setting
│   ├── services/           # cart (logic ตะกร้า ไม่ผูก UI), barcode buffer, sound
│   ├── ui/                 # login, main_window, order, product, stock, report, settings
│   │   └── widgets/        # product_card, cart_table, keypad, option_dialog, payment_dialog, status_bar
│   └── utils/              # formatting, receipt, backup, excel_io, logger
├── assets/ (icon.ico, images/, sounds/)
├── tests/                  # pytest: models + cart + backup restore
└── build/coffee-pos.spec   # PyInstaller --onedir
```
กฎ: UI → models/services เท่านั้น, models ไม่ import tkinter, งาน DB ที่ช้า (รายงาน/backup) รันใน thread แล้วส่งผลกลับด้วย `after()`

## 3. ลำดับการพัฒนา (แต่ละเฟสจบแล้วต้องรันทดสอบได้)
1. **Foundation** — config, constants, logger, database (reconnect), schema.sql, errors
   ✔ เปิดแอปแล้วสร้าง DB/ตารางเอง, ถอด MySQL service แล้วแอปแจ้งเตือนไทย ไม่ crash
2. **เมนูสินค้า** — models category/product/options + product_screen (CRUD, รูป, barcode, ค้นหา, import/export Excel)
   ✔ เพิ่ม/แก้/ลบเมนูภาษาไทย+emoji ได้, export แล้ว import กลับได้ข้อมูลเท่าเดิม
3. **Login + Main window** — users, สิทธิ์, เมนูนำทาง, status bar DB
4. **หน้าขาย** — การ์ดเมนูตามหมวด, dialog ตัวเลือก S/M/L/ความหวาน/ท็อปปิ้ง, ตะกร้า, ช่องสแกน (HID), เสียง 3 แบบ, ชำระเงิน (เงินสด/QR/บัตร + เงินทอน + keypad), ยกเลิก/พักบิล/เรียกบิลคืน, คีย์ลัด (F1–F12), auto-focus ช่องสแกน
   ✔ ขายครบ flow ด้วยคีย์บอร์ดล้วน, บันทึก order+items+ตัดสต็อกใน transaction เดียว
5. **สต็อก** — รับเข้า/เบิก/ปรับยอด, แจ้งเตือนใกล้หมด, stock card
6. **รายงาน** — วัน/สัปดาห์/เดือน, Top 10, กำไร (ใช้ต้นทุน ณ วันขายที่ snapshot ไว้ใน order_items), export Excel
7. **ตั้งค่า + backup + ผู้ใช้** — ข้อมูลร้าน, DB, เสียง, backup mysqldump ตอนปิดแอป/ปิดร้าน + เก็บ 30 ไฟล์ล่าสุด, ปุ่มกู้คืน (ทดสอบ restore จริง)
8. **ใบเสร็จ** — ตามประเภทเครื่องพิมพ์ที่เลือก (ดูข้อ 4)
9. **แพ็ค .exe** — PyInstaller onedir, รวม assets/schema, ทดสอบบนเครื่องไม่มี Python (Windows Sandbox)
10. **เอกสาร** — README, STAFF_GUIDE, requirements.txt

## 4. เรื่องที่ต้องตัดสินใจ (มีค่าเริ่มต้นให้แล้ว)
- **MySQL**: ติดตั้ง MySQL 8 Community (แนะนำ) หรือใช้ XAMPP/MariaDB — ต้องมี `mysqldump` สำหรับ backup
- **เครื่องพิมพ์ใบเสร็จ**: ค่าเริ่มต้น = บันทึกใบเสร็จเป็นไฟล์/พิมพ์ผ่านเครื่องพิมพ์ Windows ทั่วไป; ถ้ามีเครื่อง thermal 58/80mm (ESC/POS) จะทำ driver เพิ่ม
- **VAT**: ค่าเริ่มต้น = ราคารวม VAT แล้ว, ใบเสร็จแสดง VAT 7% แยกได้ (เปิด/ปิดในตั้งค่า)
- **เลขบิล**: `YYMMDD-0001` รีเซ็ตทุกวัน
- **QR พร้อมเพย์**: MVP = แค่บันทึกว่าจ่ายแบบ QR; สร้าง QR พร้อมเพย์จากเบอร์ร้านเป็นของเสริมทีหลัง

## 5. เผื่ออนาคต
- `branch_id` ในตารางหลัก (ค่าเริ่ม 1) → multi-branch ไม่ต้องแก้ schema ใหญ่
- business logic อยู่ใน models/services → ต่อ REST API (FastAPI) ให้ mobile ผ่าน Wi-Fi ได้
- รายงานคืนค่าเป็น dict/list ล้วน → ส่งให้ AI สรุปยอดได้ตรงๆ
