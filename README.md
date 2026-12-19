# ☕ Coffee POS

ระบบขายหน้าร้านกาแฟแบบ Desktop สำหรับ Windows — ทำงาน offline บนเครื่องร้าน ใช้ MySQL/MariaDB
เชื่อม Telegram, LINE, Google Drive และ AI ได้ผ่านระบบปลั๊กอินที่ **ใช้คีย์ของร้านเอง (BYOK)**

**Python 3.11+ · Tkinter + ttkbootstrap · MySQL 8 / MariaDB (XAMPP) · PyInstaller · Windows 10/11**

![หน้าขาย](docs/screenshots/order.png)

| ชำระเงินด้วย QR พร้อมเพย์ | จอลูกค้า (จอที่ 2) |
|---|---|
| ![QR พร้อมเพย์](docs/screenshots/payment_qr.png) | ![จอลูกค้า](docs/screenshots/customer_display_qr.png) |

| ตรวจนับสต็อก | ปลั๊กอิน |
|---|---|
| ![ตรวจนับสต็อก](docs/screenshots/stock_count.png) | ![ปลั๊กอิน](docs/screenshots/plugins.png) |

---

## ความสามารถ

**ขายหน้าร้าน**
- การ์ดเมนูแยกหมวด, เลือกขนาด/ความหวาน/ท็อปปิ้ง, ค้นหา
- ปืนบาร์โค้ด (USB HID) — แยกการยิงปืนออกจากการพิมพ์มือด้วยความเร็ว, เสียงแจ้งผล 3 แบบ
- ชำระเงินสด / **QR พร้อมเพย์ (Thai QR, ฝังยอดเงิน)** / บัตร, ส่วนลด, เงินทอน
- ใบเสร็จ 58/80mm (ใบกำกับภาษีอย่างย่อสำหรับร้านจด VAT) + **ใบกำกับภาษีเต็มรูป A4 เป็น PDF** (ต้นฉบับ/สำเนา)
- พักบิล / เรียกบิล / ยกเลิกบิล, ใช้คีย์บอร์ดล้วนได้ (F2–F8)
- **จอลูกค้า** บนจอที่ 2: รายการที่สั่งแบบ real-time → QR ตัวใหญ่ → ขอบคุณ

**หลังร้าน**
- จัดการเมนู (รูป, บาร์โค้ด, ต้นทุน, ตัวเลือก), Import/Export Excel
- สต็อก: รับเข้า / เบิก / ปรับยอด, แจ้งเตือนใกล้หมด, stock card
- **ตรวจนับสต็อก** ตามรอบ (ทุกวัน / 7 วัน / เดือน) — ขายระหว่างนับได้โดยยอดไม่เพี้ยน
- รายงาน: ยอดขาย, กำไร (ใช้ต้นทุน ณ วันที่ขาย), Top 10, ช่องทางชำระ, รายการบิล, ความเคลื่อนไหวสต็อก

**ความปลอดภัยและความทนทาน**
- ผู้ใช้/สิทธิ์ (admin / พนักงาน), บังคับเปลี่ยนรหัสเริ่มต้น, รหัสผ่าน PBKDF2 600k, audit log (ค่าเก่า → ใหม่), ล็อกจออัตโนมัติ
- ตะกร้าบันทึกอัตโนมัติกันไฟดับ, วันทำการ (ตั้งเวลาตัดยอดได้), เวลาบันทึกจากฐานข้อมูลแหล่งเดียว
- รหัสผ่าน DB และคีย์ปลั๊กอินเก็บใน **Windows Credential Manager** (ไม่อยู่ในไฟล์)
- DB หลุดแล้วต่อใหม่เอง, บันทึกบิล + ตัดสต็อกใน transaction เดียว
- สำรองข้อมูลอัตโนมัติตอนปิดร้าน + **ทดสอบกู้คืนจริง** (กู้ลงฐานข้อมูลชั่วคราวแล้วนับแถว)
- อัปเกรดฐานข้อมูลอัตโนมัติ (schema migration), กันเครื่องเวอร์ชันเก่าเขียนทับฐานข้อมูลใหม่

**ปลั๊กอิน (BYOK)** — ร้านใส่คีย์ของตัวเอง กด "ทดสอบ" แล้วใช้ได้เลย ข้อมูลไม่ผ่านเซิร์ฟเวอร์กลาง

| ปลั๊กอิน | ทำอะไร |
|---|---|
| Telegram | แจ้งเตือน (ปิดร้าน, void บิล, สต็อกใกล้หมด…) + พิมพ์ `/ยอด` `/สต็อก` `/ถาม` จากมือถือ |
| LINE | แจ้งเตือนผ่าน LINE Official Account |
| Google Drive / Sheets | ส่ง backup ขึ้น Drive + บันทึกยอดรายวันลง Sheet |
| AI: Claude / ChatGPT / DeepSeek / Gemini | ถามยอดขายเป็นภาษาไทย, สรุปยอดปิดร้าน (อ่านข้อมูลอย่างเดียว, มีเพดานใช้งาน) |
| AI ในเครื่อง: Ollama | เหมือนข้างบน ข้อมูลไม่ออกนอกร้าน |

---

## ติดตั้งที่ร้าน (ไม่ต้องมี Python)

1. ติดตั้ง [XAMPP](https://www.apachefriends.org) → Start MySQL (ตั้ง Autostart ไว้)
2. ดับเบิลคลิก **`CoffeePOS-Setup-1.3.0.exe`** → ถัดไป → ติดตั้ง (หน้าจอภาษาไทย ไม่ต้องสิทธิ์ admin)
3. เปิด Coffee POS จากไอคอนบนเดสก์ท็อป → เข้าสู่ระบบ admin / admin → ระบบบังคับตั้งรหัสใหม่ทันที

- ติดตั้งที่ `%LOCALAPPDATA%\Programs\CoffeePOS` • ถอนการติดตั้งได้ที่ Settings → Apps
- ติดตั้งทับเวอร์ชันเดิมได้ ข้อมูลร้าน (config, backups, รูปเมนู, log) ไม่หาย • ถอนการติดตั้งก็ไม่ลบข้อมูลร้าน
- รองรับ Windows 10/11 64-bit • ขั้นตอนเต็มดู [docs/DELIVERY_CHECKLIST.md](docs/DELIVERY_CHECKLIST.md)

## เริ่มใช้งาน (สำหรับนักพัฒนา)

1. ติดตั้ง [XAMPP](https://www.apachefriends.org) แล้ว **Start MySQL** (หรือ MySQL 8.x)
2. ติดตั้ง Python 3.11 ขึ้นไป (ทดสอบกับ 3.15)

```powershell
git clone https://github.com/TanchxnzDev/coffee.git
cd coffee
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe main.py
```

เปิดครั้งแรกโปรแกรมจะสร้าง `config.ini`, ฐานข้อมูล `coffee_pos`, เมนูตัวอย่าง และผู้ใช้ **admin / admin**
→ ระบบ **บังคับตั้งรหัสผ่านใหม่** ก่อนเข้าใช้งาน

ค่าเริ่มต้นตรงกับ XAMPP (`127.0.0.1:3306`, `root`, ไม่มีรหัสผ่าน) — ต่อไม่ได้จะมีหน้าต่างตั้งค่าฐานข้อมูลขึ้นมาเอง
ตัวอย่างการตั้งค่าทั้งหมด: [config.example.ini](config.example.ini)

## ทดสอบ

```powershell
.\.venv\Scripts\python.exe -m pytest -q
```

- 116 tests — ใช้ฐานข้อมูลแยก `coffee_pos_test` (ลบสร้างใหม่ทุกรอบ) ไม่แตะข้อมูลจริง
- ปลั๊กอินทดสอบด้วยการจำลองการตอบกลับของแต่ละบริการ ไม่ใช้คีย์จริง
- MySQL ไม่ใช่ root/ไม่มีรหัส → ตั้ง env `POS_TEST_USER`, `POS_TEST_PASSWORD`, `POS_TEST_HOST`, `POS_TEST_PORT`
- Smoke test หน้าจอ (เปิดหน้าต่างจริง): `.\.venv\Scripts\python.exe tools\ui_smoke.py <โฟลเดอร์เก็บภาพ>`
- ตรวจ layout จอเล็ก (ไม่แสดงหน้าต่าง): `.\.venv\Scripts\python.exe tools\layout_check.py 697 1366` — DPI 125%: `... 990 1920 1.25`

## Build / ตัวติดตั้ง

```powershell
powershell -ExecutionPolicy Bypass -File tools\build_release.ps1 -Notes "สิ่งที่เปลี่ยนในเวอร์ชันนี้"
```

test → PyInstaller (onedir) → `coffee-pos.exe --selfcheck` → ตัวติดตั้ง Inno Setup → `latest.json`
(ต้องมี [Inno Setup 6](https://jrsoftware.org/isdl.php): `winget install JRSoftware.InnoSetup --scope user`)
ผลลัพธ์อยู่ที่ `dist\installer\` — ติดตั้งที่ `%LOCALAPPDATA%\Programs\CoffeePOS` (ไม่ต้องสิทธิ์ admin) อัปเดตทับแล้วข้อมูลร้านไม่หาย

- `coffee-pos.exe --selfcheck` ตรวจว่าแพ็ค library ครบ (ผลที่ `logs\selfcheck.txt`) — ใช้ทุกครั้งก่อนส่งมอบ
- **อัปเดตร้าน:** วางตัวติดตั้ง + `latest.json` ในโฟลเดอร์แชร์ แล้วตั้งที่ ตั้งค่า → ฐานข้อมูล → อัปเดตโปรแกรม
  ทุกเครื่องจะถามให้อัปเดตตอนเปิด (สำรองข้อมูลให้ก่อนเสมอ)
- build ด้วย PyInstaller ตรง ๆ: `.\.venv\Scripts\pyinstaller.exe build\coffee-pos.spec --noconfirm`
  ⚠️ PyInstaller ลบโฟลเดอร์ปลายทางทั้งหมด — ห้าม build ทับโฟลเดอร์ที่ร้านใช้งานจริง

## เอกสาร

| ไฟล์ | สำหรับ |
|---|---|
| [STAFF_GUIDE.md](STAFF_GUIDE.md) | คู่มือพนักงาน 1 หน้า (คีย์ลัด, QR, ปิดร้าน) |
| [docs/DELIVERY_CHECKLIST.md](docs/DELIVERY_CHECKLIST.md) | checklist ติดตั้ง/ส่งมอบที่ร้าน |
| [docs/MULTI_STATION.md](docs/MULTI_STATION.md) | ใช้หลายเครื่องต่อฐานข้อมูลเดียว (ตั้ง user DB, firewall) |
| [docs/PLUGINS.md](docs/PLUGINS.md) | สถาปัตยกรรมปลั๊กอิน + วิธีเพิ่มปลั๊กอินใหม่ |
| [CUSTOMIZATION_NOTES.md](CUSTOMIZATION_NOTES.md) | อะไรคือ core อะไรเฉพาะร้านกาแฟ อะไรเผื่อไว้ |
| [HOMEWORK_WEAKNESSES.md](HOMEWORK_WEAKNESSES.md) | ข้อเสียของเดสก์ท็อปแอป + สถานะการแก้ |
| [CHANGELOG.md](CHANGELOG.md) | ประวัติเวอร์ชัน |
| `PLAN*.md` | แผนพัฒนาแต่ละเฟส (บันทึกการตัดสินใจ) |

## โครงสร้างโปรเจกต์

```
main.py                   จุดเริ่ม: log → config → DB/migration → ตรวจเวอร์ชัน → ปลั๊กอิน → login
app/
  constants.py            path, สี, font, ข้อความภาษาไทย, APP_VERSION
  config.py               config.ini + Windows Credential Manager
  database.py             connection pool, reconnect, transaction
  migrations.py           อัปเกรดฐานข้อมูลเดิม (schema v1 → v4)
  timeutil.py             เวลาจากฐานข้อมูล + วันทำการ (business day)
  schema.sql              โครงสร้างตารางทั้งหมด
  station.py              เครื่อง/จุดขาย + ตรวจเวอร์ชันโปรแกรม vs ฐานข้อมูล
  models/                 category, product, order, payment, stock, stock_count, report, user, setting, seed
  services/               cart, barcode, sound, promptpay, display_bus, events
  plugins/                manager, outbox, commands, ai_tools, formatters
    channels/ ai/ storage/   Telegram, LINE / Claude, OpenAI-compat, Gemini / Google Drive
  ui/                     main_window + หน้าจอทุกหน้า, customer_display, lock_screen
    widgets/              product_card, cart_table, keypad, option_dialog, payment_dialog
  utils/                  formatting, receipt, backup, excel_io, images, logger, monitors, updates
assets/                   icon, เสียง (สร้างด้วย tools/make_assets.py)
build/                    coffee-pos.spec (PyInstaller), installer.iss (Inno Setup)
tests/                    pytest
tools/                    make_assets.py, ui_smoke.py, layout_check.py, build_release.ps1
```

**หลักการ:** UI เรียก `models` เท่านั้น (ไม่มี SQL ใน UI) · `models` ไม่ import tkinter · เงินใช้ `Decimal` ทุกที่ ·
ตัวหลักประกาศ event ส่วนปลั๊กอินเลือกฟังเอง · งานที่ต้องต่อเน็ตทำผ่านคิวเบื้องหลัง ไม่ทำให้หน้าขายสะดุด

## สถานะ

ใช้งานได้ครบตาม MVP + Phase 2–3 และทดสอบอัตโนมัติแล้ว **แต่ยังไม่ได้ใช้จริงในร้าน** สิ่งที่ยังต้องทำก่อนขาย
(ทดสอบบนเครื่องสะอาด, ปืนบาร์โค้ด/เครื่องพิมพ์จริง, ร้านนำร่อง) อยู่ใน [HOMEWORK_WEAKNESSES.md](HOMEWORK_WEAKNESSES.md)

## แก้ปัญหาเบื้องต้น

| อาการ | ทางแก้ |
|---|---|
| "เชื่อมต่อฐานข้อมูลไม่ได้" | เปิด XAMPP → Start MySQL → "บันทึกและเชื่อมต่อ" |
| แถบล่าง "ขาดการเชื่อมต่อ" | ระบบลองใหม่ทุก 5 วินาที ตะกร้ายังอยู่ — ตรวจ XAMPP / ไฟ / LAN |
| "ต้องอัปเดตโปรแกรม" ตอนเปิด | ฐานข้อมูลถูกอัปเกรดโดยเครื่องที่ใหม่กว่า → อัปเดตเครื่องนี้ |
| "ไม่พบโปรแกรม mysqldump" | ตั้งค่า → สำรองข้อมูล → เลือก `C:\xampp\mysql\bin\mysqldump.exe` |
| พิมพ์ใบเสร็จไม่ออก | ตั้งเครื่องพิมพ์ใบเสร็จเป็น Default printer ของ Windows และเลือกขนาดกระดาษที่ ตั้งค่า → ข้อมูลร้าน |
| สร้าง PDF ใบกำกับภาษีไม่ได้ | ต้องมี Microsoft Edge (มีใน Windows 10/11) — ดูผลที่ `logs\\selfcheck.txt` |
| ปลั๊กอินขึ้น 🔴 | แท็บ "ประวัติการส่ง" บอกสาเหตุเป็นภาษาไทย → แก้แล้วกด "ส่งใหม่" |
| Google Drive หลุดทุก 7 วัน | Google Cloud → OAuth consent screen → Publish app (In production) |
| config.ini เสีย | โปรแกรมเก็บไฟล์เดิมเป็น `config.ini.broken-…` แล้วใช้ค่าเริ่มต้นให้เอง |
| ส่ง log ให้ผู้พัฒนา | ไฟล์ `logs\coffee-pos.log` ข้าง `coffee-pos.exe` |
