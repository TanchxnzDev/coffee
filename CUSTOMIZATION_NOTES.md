# Customization Notes — อะไรคือ core อะไรเฉพาะร้านกาแฟ

ใช้ตัดสินใจเวลาลูกค้าขอแก้: **core** = แก้แล้วทุกร้านได้ (ราคามาตรฐาน) • **ร้านกาแฟ** = ผูกกับธุรกิจกาแฟ
• **เฉพาะร้าน** = คิดค่าทำเพิ่ม และห้ามแก้ใน core

## Core (ใช้ได้กับร้านค้าปลีก/ร้านอาหารทั่วไป)

| ส่วน | ไฟล์ |
|---|---|
| ฐานข้อมูล, reconnect, migration | `app/database.py`, `app/migrations.py`, `app/schema.sql` |
| ตะกร้า, ชำระเงิน, บิล, void, พักบิล | `app/services/cart.py`, `app/models/payment.py`, `app/models/order.py` |
| QR พร้อมเพย์ | `app/services/promptpay.py` |
| สต็อก, ตรวจนับ, ความเคลื่อนไหว | `app/models/stock.py`, `app/models/stock_count.py` |
| รายงาน, Export Excel | `app/models/report.py`, `app/utils/excel_io.py` |
| ผู้ใช้/สิทธิ์, audit, ล็อกจอ, stations | `app/models/user.py`, `app/models/setting.py`, `app/ui/lock_screen.py`, `app/station.py` |
| Backup/restore, อัปเดต | `app/utils/backup.py`, `app/utils/updates.py` |
| จอลูกค้า, ปืนบาร์โค้ด, เสียง | `app/ui/customer_display.py`, `app/services/barcode.py`, `app/services/sound.py` |
| ระบบปลั๊กอินทั้งหมด | `app/plugins/` |

## ผูกกับร้านกาแฟ (ต้องเปลี่ยนถ้าทำ preset ธุรกิจอื่น)

| ส่วน | ตอนนี้ | ถ้าเป็นธุรกิจอื่น |
|---|---|---|
| ประเภทตัวเลือก | `size` / `sweetness` / `topping` (ENUM ใน DB + `constants.OPTION_TYPES`) | เช่น ร้านอาหาร: เผ็ด/ไข่ดาว/พิเศษ → ต้องทำให้ประเภทตัวเลือกเป็นข้อมูล ไม่ใช่ ENUM |
| ปุ่ม "ชุดตัวเลือกเครื่องดื่มมาตรฐาน" | `models/seed.py: drink_options()` | ย้ายเป็น preset JSON |
| เมนู/หมวดตัวอย่าง | `models/seed.py` (กาแฟ/ชา/เบเกอรี่) | preset JSON ต่อธุรกิจ |
| ยิงบาร์โค้ด = เลือกตัวเลือก "ไม่บวกราคา" อัตโนมัติ | `order_screen.handle_barcode` | ใช้ได้กับร้านส่วนใหญ่ |
| ข้อความ/ไอคอน ☕, prompt AI "ร้านกาแฟ" | `ui/*`, `plugins/ai/base.py: system_prompt()` | ดึงจากการตั้งค่า "ประเภทธุรกิจ" |
| จำนวนชิ้นเป็นจำนวนเต็มในบิล | `order_items.quantity INT` | ร้านขายตามน้ำหนักต้องเป็น DECIMAL |

## เฉพาะร้าน (ยังไม่มี — เมื่อมีให้ทำแบบนี้)

- **ห้ามแก้ไฟล์ core เพื่อร้านเดียว** — ไม่งั้นอัปเดตทับแล้วหาย หรือกระทบร้านอื่น
- ทางเลือกตามลำดับ:
  1. ตั้งค่าได้อยู่แล้วไหม (config.ini / หน้าตั้งค่า) → ใช้อันนั้น
  2. ทำเป็น **ปลั๊กอิน** (ฟัง event แล้วทำงานเพิ่ม เช่น ส่งยอดเข้าระบบบัญชีของร้าน) → `docs/PLUGINS.md`
  3. ถ้าหลายร้านขอเหมือนกัน → ยกเป็น feature ใน core พร้อมตัวเลือกเปิด/ปิด
- ยังไม่ทำ: feature flag, โฟลเดอร์ `custom/<ร้าน>/`, template ใบเสร็จ — **รอมีร้านที่ 2–3 ก่อน** แล้วค่อยดูว่าต้องการจริงแค่ไหน

## เผื่อไว้แล้ว (มีโครง แต่ยังไม่มีหน้าจอ)

| อะไร | อยู่ที่ |
|---|---|
| หลายสาขา | `branch_id` ใน orders / stock_movements / stock_counts / stations |
| หลายเครื่อง | ตาราง `stations`, `station_id` ใน orders / audit_log |
| จอลูกค้าบนแท็บเล็ต (Wi-Fi) | `services/display_bus.py` (เพิ่ม subscriber แบบ WebSocket) |
| ปลั๊กอินจากคนนอก | `plugins/registry.py` (ตอนนี้โหลดเฉพาะของเรา) |
| แอปมือถือ / API | logic อยู่ใน `models/` + `services/` ไม่ผูก UI |
| ESC/POS thermal / ลิ้นชัก | `utils/receipt.py` (ตอนนี้พิมพ์ผ่าน Windows printer) |

## ราคา (แนวคิด)

| งาน | คิดเงิน |
|---|---|
| แก้ bug ใน core | ฟรี (อยู่ใน support) |
| feature ใหม่ใน core ที่หลายร้านได้ประโยชน์ | ตกลงกัน / รวมในเวอร์ชันถัดไป |
| ปลั๊กอินเฉพาะร้าน / รายงานเฉพาะร้าน | คิดค่าทำ + ค่าดูแลต่อปี |
