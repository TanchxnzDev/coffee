# -*- mode: python ; coding: utf-8 -*-
# PyInstaller spec — แพ็คแบบ onedir (เปิดเร็วกว่า onefile เพราะไม่ต้องแตกไฟล์ทุกครั้ง)
#
#   cd <โฟลเดอร์โปรเจกต์>
#   .venv\Scripts\pyinstaller build\coffee-pos.spec --noconfirm
#
# ผลลัพธ์: dist\coffee-pos\coffee-pos.exe  (คัดลอกทั้งโฟลเดอร์ coffee-pos ไปเครื่องร้าน)
from pathlib import Path

from PyInstaller.utils.hooks import collect_data_files, collect_submodules

ROOT = Path(SPECPATH).parent  # noqa: F821 (SPECPATH มาจาก PyInstaller)
import sys  # noqa: E402

sys.path.insert(0, str(ROOT))  # ให้ collect_submodules("app") เห็นแพ็กเกจของโปรเจกต์
from app.plugins.registry import BUILTIN_PLUGINS  # noqa: E402

hiddenimports = (
    collect_submodules("mysql.connector")          # plugin รหัสผ่าน + locale โหลดแบบ dynamic
    + collect_submodules("keyring.backends")       # Windows Credential Manager
    + collect_submodules("app")                    # หน้าจอถูก import ตอนเปิดใช้ (lazy)
    + [p.split(":")[0] for p in BUILTIN_PLUGINS]   # ปลั๊กอินโหลดด้วย importlib (ระบุชัด กันหลุด)
    + ["app.plugins.channels", "app.plugins.ai", "app.plugins.storage", "app.plugins.channels.base",
       "app.plugins.ai.base", "app.ui.plugin_screen", "app.ui.stock_count_screen", "app.ui.customer_display"]
    + collect_submodules("qrcode")                 # QR พร้อมเพย์ (image factory โหลดแบบ dynamic)
    + ["anthropic", "openai", "google.genai", "googleapiclient.discovery", "googleapiclient.http",
       "google_auth_oauthlib.flow", "google.oauth2.credentials", "httpx"]  # SDK ของปลั๊กอิน (import ตอนใช้)
)
datas = [
    (str(ROOT / "app" / "schema.sql"), "app"),
    (str(ROOT / "assets"), "assets"),
] + collect_data_files("ttkbootstrap") + collect_data_files("mysql.connector")

# Google API: ใช้แค่ Drive + Sheets (ไฟล์ discovery ทั้งชุดใหญ่หลายสิบ MB — เอามาแค่ 2 ไฟล์)
import googleapiclient  # noqa: E402

_gdocs = Path(googleapiclient.__file__).parent / "discovery_cache" / "documents"
datas += [(str(_gdocs / n), "googleapiclient/discovery_cache/documents") for n in ("drive.v3.json", "sheets.v4.json")]
datas += collect_data_files("certifi")

a = Analysis(
    [str(ROOT / "main.py")],
    pathex=[str(ROOT)],
    binaries=[],
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    runtime_hooks=[],
    excludes=["pytest", "pydoc", "tkinter.test"],
    noarchive=False,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="coffee-pos",
    icon=str(ROOT / "assets" / "icon.ico"),
    console=False,          # ไม่เปิดหน้าต่างดำ
    debug=False,
    strip=False,
    upx=False,              # upx ทำให้ antivirus บางตัวเตือน
)
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    name="coffee-pos",
)

# cryptography (ใช้โดย Google auth) ลิงก์กับ python3t.dll (stable ABI ที่ส่งต่อไป python315.dll)
# PyInstaller ตัดไฟล์นี้ทิ้งเอง → คัดลอกเข้าไปหลัง build (ไม่มีไฟล์นี้ = ปลั๊กอิน Google Drive ใช้ไม่ได้)
import ctypes  # noqa: E402
import os  # noqa: E402
import shutil  # noqa: E402

_buf = ctypes.create_unicode_buffer(1024)
ctypes.windll.kernel32.GetModuleFileNameW(ctypes.c_void_p(sys.dllhandle), _buf, 1024)  # ที่อยู่ของ python3xx.dll
_ver = f"{sys.version_info.major}.{sys.version_info.minor}"
_candidates = [Path(_buf.value).parent, Path(sys.base_prefix), Path(sys._base_executable).parent,
               Path(os.environ.get("LOCALAPPDATA", "")) / "Python" / f"pythoncore-{_ver}-64"]
for _name in ("python3t.dll",):
    _src = next((d / _name for d in _candidates if (d / _name).exists()), None)
    if _src:
        shutil.copy2(_src, Path(DISTPATH) / "coffee-pos" / "_internal" / _name)  # noqa: F821
        print(f"copied {_src}")
    else:
        print(f"WARNING: {_name} not found in {_candidates} — Google Drive plugin may not work in the exe")

# hook ของ googleapiclient แพ็คไฟล์ discovery มาทุก API (หลายร้อยไฟล์) — เก็บไว้แค่ Drive + Sheets
_docs_out = Path(DISTPATH) / "coffee-pos" / "_internal" / "googleapiclient" / "discovery_cache" / "documents"  # noqa: F821
if _docs_out.is_dir():
    _keep = {"drive.v3.json", "sheets.v4.json"}
    _removed = [f.unlink() for f in _docs_out.glob("*.json") if f.name not in _keep]
    print(f"trimmed {len(_removed)} unused Google discovery documents")
