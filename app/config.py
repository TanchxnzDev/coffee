"""อ่าน/เขียน config.ini และเก็บรหัสผ่านฐานข้อมูลใน Windows Credential Manager

- config.ini ไม่มีรหัสผ่าน DB (ไม่ hardcode / ไม่เก็บเป็น plain text)
- รหัสผ่านเก็บผ่าน keyring (Windows Credential Manager)
- ถ้า keyring ใช้ไม่ได้ (เครื่องแปลก ๆ) จะ fallback เป็นค่า obfuscate ใน config.ini
"""
from __future__ import annotations

import base64
import configparser
import logging
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path
from typing import Any

from app import constants as C

log = logging.getLogger(__name__)


@dataclass
class DatabaseConfig:
    host: str = "127.0.0.1"
    port: int = 3306
    name: str = "coffee_pos"
    user: str = "root"


@dataclass
class ShopConfig:
    name: str = "ร้านกาแฟของฉัน"
    address: str = ""
    phone: str = ""
    tax_id: str = ""
    currency: str = "฿"
    vat_enabled: bool = True
    vat_rate: float = 7.0
    receipt_footer: str = "ขอบคุณที่ใช้บริการ"
    promptpay_id: str = ""            # เบอร์มือถือ / เลขบัตรประชาชน / เลขนิติบุคคล / e-Wallet
    promptpay_name: str = ""          # ชื่อบัญชีที่แสดงให้ลูกค้าเห็น (ตรวจก่อนโอน)
    legal_name: str = ""              # ชื่อนิติบุคคล/ผู้ประกอบการตาม ภ.พ.20 (ว่าง = ใช้ชื่อร้าน)
    branch: str = "สำนักงานใหญ่"       # สำนักงานใหญ่ หรือ สาขาที่ 00001


@dataclass
class AppPrefs:
    sound_enabled: bool = True
    sound_volume: int = 80            # 0-100
    print_receipt: bool = False       # พิมพ์ใบเสร็จอัตโนมัติหลังชำระเงิน
    receipt_width: int = 32           # (เดิม) ตัวอักษรต่อบรรทัด — ใช้เดาขนาดกระดาษถ้ายังไม่ตั้ง paper_mm
    paper_mm: int = 0                 # กระดาษใบเสร็จ 58 หรือ 80 (0 = เดาจาก receipt_width)
    pos_reg_no: str = ""              # หมายเลขเครื่อง POS ที่สรรพากรอนุมัติ (ของเครื่องนี้)
    auto_lock_minutes: int = 15       # ล็อกหน้าจอเมื่อไม่ได้ใช้งาน (0 = ปิด)
    device_id: str = ""               # รหัสเครื่องนี้ (สร้างอัตโนมัติครั้งแรก) ใช้กับตาราง stations
    update_dir: str = ""              # โฟลเดอร์แชร์ในร้านที่วางตัวติดตั้งเวอร์ชันใหม่ (ว่าง = ไม่เช็ก)


@dataclass
class BackupConfig:
    auto_backup: bool = True          # backup อัตโนมัติตอนปิดแอป (วันละครั้ง)
    backup_dir: str = ""              # ว่าง = <APP_DIR>/backups
    keep_files: int = 30
    mysqldump_path: str = ""          # ว่าง = หาเอง (XAMPP / PATH)


@dataclass
class DisplayConfig:
    enabled: bool = False             # เปิดจอลูกค้าอัตโนมัติหลัง login
    monitor: int = -1                 # -1 = จอที่ไม่ใช่จอหลักจอแรก, 0,1,2 = เลือกเอง
    welcome_text: str = "ยินดีต้อนรับ"
    thanks_seconds: int = 5           # แสดง "ขอบคุณ" กี่วินาทีหลังจ่ายเงิน


@dataclass
class AppConfig:
    database: DatabaseConfig = field(default_factory=DatabaseConfig)
    shop: ShopConfig = field(default_factory=ShopConfig)
    app: AppPrefs = field(default_factory=AppPrefs)
    backup: BackupConfig = field(default_factory=BackupConfig)
    display: DisplayConfig = field(default_factory=DisplayConfig)
    path: Path = C.CONFIG_PATH

    # ------------------------------------------------------------------ I/O
    @classmethod
    def load(cls, path: Path = C.CONFIG_PATH) -> "AppConfig":
        cfg = cls(path=path)
        parser = configparser.ConfigParser(interpolation=None)
        if path.exists():
            parser.read(path, encoding="utf-8-sig")
        for section_name in ("database", "shop", "app", "backup", "display"):
            section_obj = getattr(cfg, section_name)
            if not parser.has_section(section_name):
                continue
            for f in fields(section_obj):
                if not parser.has_option(section_name, f.name):
                    continue
                raw = parser.get(section_name, f.name)
                setattr(section_obj, f.name, _convert(raw, type(getattr(section_obj, f.name))))
        if not path.exists():
            cfg.save()  # เปิดครั้งแรก: สร้าง config.ini ตัวอย่างให้เลย
        return cfg

    def save(self) -> None:
        parser = configparser.ConfigParser(interpolation=None)
        old = configparser.ConfigParser(interpolation=None)
        if self.path.exists():
            old.read(self.path, encoding="utf-8-sig")
        for section_name in ("database", "shop", "app", "backup", "display"):
            data: dict[str, Any] = asdict(getattr(self, section_name))
            parser[section_name] = {k: _to_str(v) for k, v in data.items()}
        # เก็บ password_obf เดิมไว้ (กรณี fallback)
        if old.has_option("database", "password_obf"):
            parser["database"]["password_obf"] = old.get("database", "password_obf")
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with open(self.path, "w", encoding="utf-8") as fh:
            fh.write("; Coffee POS configuration\n; รหัสผ่านฐานข้อมูลเก็บใน Windows Credential Manager ไม่อยู่ในไฟล์นี้\n\n")
            parser.write(fh)

    # ------------------------------------------------------------ password
    def get_db_password(self) -> str:
        try:
            import keyring

            pw = keyring.get_password(C.KEYRING_SERVICE, self._keyring_user())
            if pw is not None:
                return pw
        except Exception:  # keyring backend ใช้ไม่ได้
            log.warning("keyring unavailable, falling back to obfuscated password", exc_info=True)
        parser = configparser.ConfigParser(interpolation=None)
        parser.read(self.path, encoding="utf-8-sig")
        obf = parser.get("database", "password_obf", fallback="")
        return _deobfuscate(obf) if obf else ""

    def set_db_password(self, password: str) -> None:
        try:
            import keyring

            keyring.set_password(C.KEYRING_SERVICE, self._keyring_user(), password)
            self._write_obf("")
            return
        except Exception:
            log.warning("keyring unavailable, storing obfuscated password", exc_info=True)
        self._write_obf(_obfuscate(password) if password else "")

    def _keyring_user(self) -> str:
        d = self.database
        return f"{d.user}@{d.host}:{d.port}/{d.name}"

    def _write_obf(self, value: str) -> None:
        parser = configparser.ConfigParser(interpolation=None)
        parser.read(self.path, encoding="utf-8-sig")
        if not parser.has_section("database"):
            parser.add_section("database")
        if value:
            parser["database"]["password_obf"] = value
        elif parser.has_option("database", "password_obf"):
            parser.remove_option("database", "password_obf")
        with open(self.path, "w", encoding="utf-8") as fh:
            parser.write(fh)

    # ---------------------------------------------------------- helpers
    @property
    def backup_dir(self) -> Path:
        return Path(self.backup.backup_dir) if self.backup.backup_dir else C.BACKUP_DIR_DEFAULT


def _convert(raw: str, typ: type) -> Any:
    if typ is bool:
        return raw.strip().lower() in ("1", "true", "yes", "on")
    if typ is int:
        return int(raw)
    if typ is float:
        return float(raw)
    return raw


def _to_str(v: Any) -> str:
    if isinstance(v, bool):
        return "true" if v else "false"
    return str(v)


_OBF_KEY = b"coffee-pos-local"


def _obfuscate(text: str) -> str:
    """ไม่ใช่การเข้ารหัสจริง แค่กันคนเปิดไฟล์แล้วเห็นรหัสผ่านตรง ๆ"""
    data = text.encode("utf-8")
    mixed = bytes(b ^ _OBF_KEY[i % len(_OBF_KEY)] for i, b in enumerate(data))
    return base64.urlsafe_b64encode(mixed).decode("ascii")


def _deobfuscate(text: str) -> str:
    try:
        mixed = base64.urlsafe_b64decode(text.encode("ascii"))
        return bytes(b ^ _OBF_KEY[i % len(_OBF_KEY)] for i, b in enumerate(mixed)).decode("utf-8")
    except Exception:
        return ""
