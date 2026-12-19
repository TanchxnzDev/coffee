"""ปลั๊กอิน Google Drive / Sheets: ส่ง backup ขึ้น Drive ทุกครั้งที่สำรองข้อมูล + เพิ่มแถวสรุปยอดลง Google Sheet

ใช้ OAuth client ของลูกค้าเอง (Google Cloud project ของร้าน) — สิทธิ์ drive.file เท่านั้น
(เข้าถึงได้เฉพาะไฟล์ที่โปรแกรมสร้างเอง ไม่เห็นไฟล์อื่นใน Drive)
refresh token เก็บใน Windows Credential Manager
"""
from __future__ import annotations

import logging
from datetime import datetime
from pathlib import Path
from typing import Any

from app.plugins.base import ActionResult, PermanentPluginError, Plugin, PluginError, SettingField, event_field

log = logging.getLogger(__name__)

SCOPES = ["https://www.googleapis.com/auth/drive.file"]
TOKEN_URI = "https://oauth2.googleapis.com/token"
FOLDER_MIME = "application/vnd.google-apps.folder"
SHEET_HEADERS = ["วันที่", "บิล", "ชิ้น", "ยอดขายสุทธิ", "ส่วนลด", "ต้นทุน", "กำไรขั้นต้น", "เฉลี่ย/บิล",
                 "ยกเลิก", "เงินสด", "QR พร้อมเพย์", "บัตร", "ขายดีอันดับ 1"]


def _thai_error(exc: Exception) -> PluginError:
    msg = str(exc)
    low = msg.lower()
    status = getattr(getattr(exc, "resp", None), "status", None)
    if "invalid_grant" in low or "token has been expired or revoked" in low:
        return PermanentPluginError("การเชื่อมต่อ Google หมดอายุ/ถูกยกเลิก — กด \"เข้าสู่ระบบ Google\" ใหม่ "
                                    "(ถ้าเป็นทุก 7 วัน ให้ตั้ง OAuth consent เป็น In production)")
    if "invalid_client" in low:
        return PermanentPluginError("Client ID / Client Secret ไม่ถูกต้อง")
    if status == 403 and ("storage" in low or "quota" in low):
        return PermanentPluginError("พื้นที่ Google Drive เต็ม")
    if status == 403 and "has not been used" in low or "accessnotconfigured" in low:
        return PermanentPluginError("ยังไม่ได้เปิดใช้ Google Drive API / Google Sheets API ใน Google Cloud project")
    if status == 404:
        return PluginError("ไม่พบไฟล์/โฟลเดอร์บน Drive (อาจถูกลบ) ระบบจะสร้างใหม่ครั้งถัดไป")
    if status and int(status) >= 500:
        return PluginError("ระบบของ Google ขัดข้องชั่วคราว ลองใหม่อีกสักครู่")
    if any(k in low for k in ("timed out", "connection", "getaddrinfo", "unable to find the server")):
        return PluginError("เชื่อมต่อ Google ไม่ได้ — ตรวจสอบอินเทอร์เน็ต")
    return PluginError(f"Google ผิดพลาด: {msg[:200]}")


class GoogleDrivePlugin(Plugin):
    id = "google_drive"
    name = "Google Drive / Sheets"
    category = "storage"
    icon = "☁️"
    description = "ส่งไฟล์สำรองข้อมูลขึ้น Google Drive ของคุณอัตโนมัติ + บันทึกยอดรายวันลง Google Sheet"
    fields = [
        SettingField("client_id", "Client ID", "text", required=True, credential=True,
                     help="จาก Google Cloud Console → Credentials → OAuth client ID (Desktop app)"),
        SettingField("client_secret", "Client Secret", "secret", required=True, credential=True),
        SettingField("account", "บัญชีที่เชื่อมต่อ", "text", help="ระบบเติมให้หลังเข้าสู่ระบบ Google"),
        SettingField("folder_name", "ชื่อโฟลเดอร์บน Drive", "text", default="Coffee POS Backup"),
        SettingField("keep_files", "เก็บ backup บน Drive ล่าสุด (ไฟล์)", "int", default=30),
        event_field(["backup.completed", "day.closed"], ["backup.completed", "day.closed"]),
    ]
    actions = [("login", "เข้าสู่ระบบ Google")]
    guide = """วิธีตั้งค่า Google Drive (ทำครั้งเดียว ประมาณ 10 นาที)
1. เข้า https://console.cloud.google.com → สร้าง Project ใหม่ (เช่น "Coffee POS")
2. APIs & Services → Library → เปิดใช้ "Google Drive API" และ "Google Sheets API"
3. APIs & Services → OAuth consent screen (Google Auth Platform)
   • User type: External → กรอกชื่อแอป + อีเมล
   • Audience/Publishing status: กด "Publish app" ให้เป็น In production
     (ถ้าค้างไว้ที่ Testing Google จะตัดการเชื่อมต่อทุก 7 วัน)
4. Credentials → Create credentials → OAuth client ID → Application type: Desktop app → Create
5. คัดลอก Client ID และ Client Secret มาวางที่นี่ → กด "บันทึก"
6. กด "เข้าสู่ระบบ Google" → เบราว์เซอร์เปิดขึ้น → เลือกบัญชี → อนุญาต
   (Google อาจเตือนว่า "แอปยังไม่ได้รับการยืนยัน" เพราะเป็นแอปของคุณเอง → Advanced → Go to … )
7. กด "ทดสอบ" → ผ่านแล้วติ๊ก "เปิดใช้"

โปรแกรมขอสิทธิ์แค่ "ไฟล์ที่แอปนี้สร้าง" — มองไม่เห็นไฟล์อื่นใน Drive ของคุณ
ข้อมูลเข้าสู่ระบบเก็บใน Windows Credential Manager ของเครื่องนี้เท่านั้น"""

    # ------------------------------------------------------------ auth
    def _client_config(self) -> dict[str, Any]:
        return {"installed": {"client_id": str(self.require("client_id")).strip(),
                              "client_secret": str(self.require("client_secret")).strip(),
                              "auth_uri": "https://accounts.google.com/o/oauth2/auth", "token_uri": TOKEN_URI,
                              "redirect_uris": ["http://localhost"]}}

    def _creds(self) -> Any:
        from google.oauth2.credentials import Credentials

        refresh = self.manager.get_secret(self.id, "refresh_token")
        if not refresh:
            raise PermanentPluginError("ยังไม่ได้เข้าสู่ระบบ Google — กด \"เข้าสู่ระบบ Google\"")
        cfg = self._client_config()["installed"]
        return Credentials(None, refresh_token=refresh, token_uri=TOKEN_URI, client_id=cfg["client_id"],
                           client_secret=cfg["client_secret"], scopes=SCOPES)

    def _service(self, name: str, version: str) -> Any:
        from googleapiclient.discovery import build

        try:
            return build(name, version, credentials=self._creds(), cache_discovery=False)
        except PluginError:
            raise
        except Exception as exc:
            raise _thai_error(exc) from exc

    def run_action(self, key: str) -> ActionResult:
        if key != "login":
            return super().run_action(key)
        from google_auth_oauthlib.flow import InstalledAppFlow

        flow = InstalledAppFlow.from_client_config(self._client_config(), SCOPES)
        try:
            creds = flow.run_local_server(port=0, open_browser=True, timeout_seconds=300,
                                          authorization_prompt_message="",
                                          success_message="เชื่อมต่อ Coffee POS กับ Google แล้ว ปิดหน้านี้ได้เลย",
                                          prompt="consent", access_type="offline")
        except Exception as exc:
            raise _thai_error(exc) from exc
        if not creds or not creds.refresh_token:
            raise PluginError("Google ไม่ส่ง refresh token กลับมา — ลองกดเข้าสู่ระบบใหม่อีกครั้ง")
        self.manager.set_secret(self.id, "refresh_token", creds.refresh_token)
        account = ""
        try:
            from googleapiclient.discovery import build

            about = build("drive", "v3", credentials=creds, cache_discovery=False).about().get(
                fields="user(emailAddress)").execute()
            account = about.get("user", {}).get("emailAddress", "")
        except Exception:
            log.info("cannot read Google account email", exc_info=True)
        return ActionResult(f"เชื่อมต่อ Google แล้ว {account}\nกด \"บันทึก\" แล้ว \"ทดสอบ\"", values={"account": account})

    # ------------------------------------------------------------ Drive helpers
    def _folder_id(self, drive: Any) -> str:
        fid = self.manager.settings(self.id).get("folder_id")
        if fid:
            try:
                f = drive.files().get(fileId=fid, fields="id,trashed").execute()
                if not f.get("trashed"):
                    return str(fid)
            except Exception:
                pass
        name = str(self.setting("folder_name") or "Coffee POS Backup")
        folder = drive.files().create(body={"name": name, "mimeType": FOLDER_MIME}, fields="id").execute()
        self._remember("folder_id", folder["id"])
        return str(folder["id"])

    def _remember(self, key: str, value: Any) -> None:
        settings = self.manager.settings(self.id)
        settings[key] = value
        self.manager.save(self.id, settings, {})

    def upload(self, path: Path) -> str:
        from googleapiclient.http import MediaFileUpload

        drive = self._service("drive", "v3")
        try:
            folder = self._folder_id(drive)
            media = MediaFileUpload(str(path), mimetype="application/sql", resumable=True)
            f = drive.files().create(body={"name": path.name, "parents": [folder]}, media_body=media,
                                     fields="id").execute()
            self._prune(drive, folder)
            return str(f["id"])
        except PluginError:
            raise
        except Exception as exc:
            raise _thai_error(exc) from exc

    def _prune(self, drive: Any, folder: str) -> None:
        keep = max(1, int(self.setting("keep_files") or 30))
        res = drive.files().list(q=f"'{folder}' in parents and trashed=false and name contains '.sql'",
                                 orderBy="createdTime desc", fields="files(id,name)", pageSize=200).execute()
        for old in res.get("files", [])[keep:]:
            try:
                drive.files().delete(fileId=old["id"]).execute()
            except Exception:
                log.info("cannot delete old backup %s on Drive", old.get("name"))

    def append_day(self, summary: dict[str, Any]) -> None:
        sheets = self._service("sheets", "v4")
        try:
            sid = self.manager.settings(self.id).get("sheet_id")
            if not sid:
                book = sheets.spreadsheets().create(body={
                    "properties": {"title": f"Coffee POS — ยอดขายรายวัน ({self.manager.cfg.shop.name})"},
                    "sheets": [{"properties": {"title": "ยอดรายวัน"}}]}, fields="spreadsheetId").execute()
                sid = book["spreadsheetId"]
                self._remember("sheet_id", sid)
                sheets.spreadsheets().values().update(spreadsheetId=sid, range="ยอดรายวัน!A1",
                                                      valueInputOption="RAW", body={"values": [SHEET_HEADERS]}).execute()
            pay = {p["method"]: float(p["revenue"]) for p in summary.get("payment", [])}
            top = summary.get("top") or []
            row = [summary["date"], summary["bills"], summary["items"], float(summary["revenue"]),
                   float(summary["discount"]), float(summary["cost"]), float(summary["profit"]),
                   float(summary["avg_bill"]), summary["voided"], pay.get("cash", 0), pay.get("qr", 0),
                   pay.get("card", 0), f"{top[0]['name']} ×{top[0]['qty']}" if top else ""]
            sheets.spreadsheets().values().append(spreadsheetId=sid, range="ยอดรายวัน!A1", valueInputOption="RAW",
                                                  insertDataOption="INSERT_ROWS", body={"values": [row]}).execute()
        except PluginError:
            raise
        except Exception as exc:
            raise _thai_error(exc) from exc

    # ------------------------------------------------------------ plugin API
    def test(self) -> str:
        from googleapiclient.http import MediaInMemoryUpload

        drive = self._service("drive", "v3")
        try:
            folder = self._folder_id(drive)
            media = MediaInMemoryUpload(f"Coffee POS test {datetime.now():%Y-%m-%d %H:%M:%S}".encode(),
                                        mimetype="text/plain")
            f = drive.files().create(body={"name": "coffee-pos-test.txt", "parents": [folder]}, media_body=media,
                                     fields="id").execute()
            drive.files().delete(fileId=f["id"]).execute()
        except PluginError:
            raise
        except Exception as exc:
            raise _thai_error(exc) from exc
        name = self.setting("folder_name") or "Coffee POS Backup"
        return f"อัปโหลดไฟล์ทดสอบเข้าโฟลเดอร์ \"{name}\" บน Google Drive แล้วลบทิ้งเรียบร้อย — เชื่อมต่อได้"

    def build_jobs(self, event: str, payload: dict[str, Any]) -> list[dict[str, Any]]:
        if event == "backup.completed":
            return [{"path": payload.get("path", "")}]
        if event == "day.closed":
            return [{"summary": payload["summary"]}]
        return []

    def handle(self, event: str, job: dict[str, Any]) -> None:
        if event == "backup.completed":
            path = Path(job.get("path", ""))
            if not path.exists():
                raise PermanentPluginError(f"ไม่พบไฟล์ backup {path.name} ในเครื่องแล้ว")
            self.upload(path)
        elif event == "day.closed":
            self.append_day(job["summary"])


