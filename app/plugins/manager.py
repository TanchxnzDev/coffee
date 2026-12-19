"""ตัวจัดการปลั๊กอิน: โหลด, ตั้งค่า, เก็บคีย์, เปิด/ปิด, รับ event → สร้างงานเข้าคิว

ทำงานระดับแอป (เริ่มหลังต่อ DB ได้ หยุดตอนปิดโปรแกรม) — ไม่ขึ้นกับว่ามีคน login อยู่หรือไม่
"""
from __future__ import annotations

import base64
import importlib
import json
import logging
import threading
from datetime import date
from typing import Any

from app.config import AppConfig
from app.database import get_db
from app.plugins import formatters
from app.plugins.base import PermanentPluginError, Plugin, PluginError, to_json
from app.plugins.outbox import Outbox
from app.plugins.registry import BUILTIN_PLUGINS
from app.services.events import hub

log = logging.getLogger(__name__)

KEYRING_SERVICE = "coffee-pos-plugin"
_OBF_KEY = b"coffee-pos-plugin-local"


def _obf(text: str) -> str:
    raw = text.encode("utf-8")
    return base64.urlsafe_b64encode(bytes(b ^ _OBF_KEY[i % len(_OBF_KEY)] for i, b in enumerate(raw))).decode()


def _deobf(text: str) -> str:
    try:
        raw = base64.urlsafe_b64decode(text.encode())
        return bytes(b ^ _OBF_KEY[i % len(_OBF_KEY)] for i, b in enumerate(raw)).decode("utf-8")
    except Exception:
        return ""


class PluginManager:
    def __init__(self, cfg: AppConfig, plugin_paths: list[str] | None = None) -> None:
        self.cfg = cfg
        self.plugins: dict[str, Plugin] = {}
        self._rows: dict[str, dict[str, Any]] = {}
        self._started: set[str] = set()
        self._unsub: Any = None
        self._lock = threading.RLock()
        self.outbox = Outbox(self._deliver)
        for path in plugin_paths if plugin_paths is not None else BUILTIN_PLUGINS:
            try:
                module_name, cls_name = path.split(":")
                cls = getattr(importlib.import_module(module_name), cls_name)
                plugin = cls(self)
                self.plugins[plugin.id] = plugin
            except Exception:
                log.exception("cannot load plugin %s", path)
        self.reload()

    # ================================================================ settings
    def reload(self) -> None:
        rows = get_db().query("SELECT * FROM plugin_settings")
        with self._lock:
            self._rows = {}
            for r in rows:
                try:
                    data = json.loads(r["settings_json"] or "{}")
                except ValueError:
                    data = {}
                self._rows[r["plugin_id"]] = {"enabled": bool(r["enabled"]), "tested_ok": bool(r["tested_ok"]),
                                              "settings": data}

    def _row(self, pid: str) -> dict[str, Any]:
        return self._rows.get(pid, {"enabled": False, "tested_ok": False, "settings": {}})

    def settings(self, pid: str) -> dict[str, Any]:
        return {k: v for k, v in self._row(pid)["settings"].items() if not k.startswith("_obf_")}

    def is_enabled(self, pid: str) -> bool:
        return self._row(pid)["enabled"]

    def is_tested(self, pid: str) -> bool:
        return self._row(pid)["tested_ok"]

    def _write(self, pid: str, *, enabled: bool | None = None, tested_ok: bool | None = None,
               settings: dict[str, Any] | None = None) -> None:
        with self._lock:
            row = dict(self._row(pid))
            if enabled is not None:
                row["enabled"] = enabled
            if tested_ok is not None:
                row["tested_ok"] = tested_ok
            if settings is not None:
                row["settings"] = settings
            get_db().execute(
                "INSERT INTO plugin_settings (plugin_id, enabled, tested_ok, settings_json) VALUES (%s,%s,%s,%s)"
                " ON DUPLICATE KEY UPDATE enabled=VALUES(enabled), tested_ok=VALUES(tested_ok),"
                " settings_json=VALUES(settings_json)",
                (pid, int(row["enabled"]), int(row["tested_ok"]), to_json(row["settings"])))
            self._rows[pid] = row

    # ------------------------------------------------------------ secrets (Windows Credential Manager)
    def get_secret(self, pid: str, key: str) -> str:
        try:
            import keyring

            value = keyring.get_password(KEYRING_SERVICE, f"{pid}.{key}")
            if value is not None:
                return value
        except Exception:
            log.debug("keyring unavailable", exc_info=True)
        obf = self._row(pid)["settings"].get(f"_obf_{key}")
        return _deobf(obf) if obf else ""

    def set_secret(self, pid: str, key: str, value: str) -> None:
        settings = dict(self._row(pid)["settings"])
        try:
            import keyring

            if value:
                keyring.set_password(KEYRING_SERVICE, f"{pid}.{key}", value)
            else:
                try:
                    keyring.delete_password(KEYRING_SERVICE, f"{pid}.{key}")
                except Exception:
                    pass
            settings.pop(f"_obf_{key}", None)
        except Exception:
            log.warning("keyring unavailable, storing obfuscated secret for %s.%s", pid, key)
            if value:
                settings[f"_obf_{key}"] = _obf(value)
            else:
                settings.pop(f"_obf_{key}", None)
        self._write(pid, settings=settings)

    def save(self, pid: str, values: dict[str, Any], secrets: dict[str, str | None]) -> bool:
        """บันทึกค่า (secrets: None = ใช้ค่าเดิม) คืน True ถ้าค่าที่เป็นข้อมูลเชื่อมต่อเปลี่ยน (ต้องทดสอบใหม่)"""
        plugin = self.plugins[pid]
        old = self.settings(pid)
        cred_keys = {f.key for f in plugin.fields if f.credential}
        changed = any(old.get(k) != values.get(k) for k in cred_keys if k in values)
        settings = dict(self._row(pid)["settings"])
        settings.update(values)
        self._write(pid, settings=settings)
        for key, value in secrets.items():
            if value is None:
                continue
            if value != self.get_secret(pid, key):
                changed = True
            self.set_secret(pid, key, value)
        if changed:
            was_enabled = self.is_enabled(pid)
            self._write(pid, tested_ok=False, enabled=False)
            if was_enabled:
                self._stop_plugin(pid)
        return changed

    # ================================================================ test / enable
    def test(self, pid: str) -> str:
        plugin = self.plugins[pid]
        try:
            message = plugin.test()
        except PluginError:
            self._write(pid, tested_ok=False)
            raise
        except Exception as exc:
            self._write(pid, tested_ok=False)
            log.exception("plugin test crashed: %s", pid)
            raise PluginError(f"ทดสอบไม่สำเร็จ: {type(exc).__name__}: {exc}") from exc
        self._write(pid, tested_ok=True)
        return message

    def set_enabled(self, pid: str, on: bool) -> str:
        plugin = self.plugins[pid]
        if on and not self.is_tested(pid):
            raise PluginError("กด \"ทดสอบ\" ให้ผ่านก่อน แล้วจึงเปิดใช้")
        note = ""
        if on and plugin.category == "ai":   # ใช้ AI ได้ทีละเจ้า
            for other in self.plugins.values():
                if other.category == "ai" and other.id != pid and self.is_enabled(other.id):
                    self._write(other.id, enabled=False)
                    self._stop_plugin(other.id)
                    note = f"\n(ปิด {other.name} ให้แล้ว — ใช้ AI ได้ทีละเจ้า)"
        self._write(pid, enabled=on)
        if on:
            self._start_plugin(pid)
        else:
            self._stop_plugin(pid)
        return f"{'เปิด' if on else 'ปิด'}ใช้ {plugin.name} แล้ว{note}"

    def run_action(self, pid: str, key: str) -> Any:
        return self.plugins[pid].run_action(key)

    # ================================================================ lifecycle
    def start(self) -> None:
        if self._unsub is None:
            self._unsub = hub.subscribe(self.on_event)
        self.outbox.start()
        for pid in self.plugins:
            if self.is_enabled(pid):
                self._start_plugin(pid)
        try:
            self.outbox.purge_old()
        except Exception:
            pass

    def stop(self) -> None:
        if self._unsub:
            self._unsub()
            self._unsub = None
        for pid in list(self._started):
            self._stop_plugin(pid)
        self.outbox.stop()

    def _start_plugin(self, pid: str) -> None:
        if pid in self._started:
            return
        try:
            self.plugins[pid].start()
            self._started.add(pid)
        except Exception:
            log.exception("plugin start failed: %s", pid)

    def _stop_plugin(self, pid: str) -> None:
        if pid not in self._started:
            return
        self._started.discard(pid)
        try:
            self.plugins[pid].stop()
        except Exception:
            log.exception("plugin stop failed: %s", pid)

    def active_ai(self) -> Plugin | None:
        return next((p for p in self.plugins.values() if p.category == "ai" and self.is_enabled(p.id)), None)

    def enabled_plugins(self) -> list[Plugin]:
        return [p for p in self.plugins.values() if self.is_enabled(p.id)]

    # ================================================================ events → outbox
    def on_event(self, event: str, payload: dict[str, Any]) -> None:
        targets = self.enabled_plugins()
        if not targets:
            return
        payload = dict(payload)
        if event in ("order.completed", "stock.changed"):
            self._check_low_stock()
        if event == "stock.changed":
            return
        if event in ("order.completed", "order.voided") and payload.get("user_id"):
            row = get_db().query_one("SELECT username FROM users WHERE id=%s", (payload["user_id"],))
            payload["username"] = row["username"] if row else ""
        if event == "day.closed":
            payload["summary"] = formatters.day_summary()
        self.dispatch(event, payload)

    def dispatch(self, event: str, payload: dict[str, Any]) -> int:
        count = 0
        for plugin in self.enabled_plugins():
            try:
                if not plugin.wants(event):
                    continue
                for job in plugin.build_jobs(event, payload):
                    self.outbox.enqueue(plugin.id, event, job)
                    count += 1
            except Exception:
                log.exception("plugin %s failed to build jobs for %s", plugin.id, event)
        return count

    def _check_low_stock(self) -> None:
        """แจ้ง stock.low วันละครั้งต่อสินค้า"""
        from app.models import product, setting

        low = product.low_stock()
        if not low:
            return
        today = date.today().isoformat()
        try:
            notified = json.loads(setting.get("plugin_low_notified", "{}") or "{}")
        except ValueError:
            notified = {}
        fresh = [p for p in low if notified.get(str(p.id)) != today]
        if not fresh:
            return
        for p in fresh:
            notified[str(p.id)] = today
        notified = {k: v for k, v in notified.items() if v == today}
        setting.set("plugin_low_notified", json.dumps(notified))
        self.dispatch("stock.low", {"items": [{"name": p.name, "qty": str(p.stock_qty), "min": str(p.min_stock)}
                                              for p in fresh]})

    def _deliver(self, pid: str, event: str, payload: dict[str, Any]) -> None:
        plugin = self.plugins.get(pid)
        if plugin is None:
            raise PermanentPluginError("ไม่พบปลั๊กอินนี้แล้ว")
        if not self.is_enabled(pid):
            raise PermanentPluginError("ปลั๊กอินถูกปิดใช้งาน")
        plugin.handle(event, payload)

    # ================================================================ status / AI usage
    def last_error(self, pid: str) -> str:
        row = get_db().query_one("SELECT status, last_error FROM plugin_outbox WHERE plugin_id=%s"
                                 " ORDER BY id DESC LIMIT 1", (pid,))
        return row["last_error"] or "" if row and row["status"] in ("failed", "dead") else ""

    def record_ai_usage(self, pid: str, model: str, purpose: str, input_tokens: int, output_tokens: int) -> None:
        try:
            get_db().execute("INSERT INTO ai_usage (plugin_id, model, purpose, input_tokens, output_tokens)"
                             " VALUES (%s,%s,%s,%s,%s)", (pid, model, purpose, int(input_tokens or 0),
                                                          int(output_tokens or 0)))
        except Exception:
            log.warning("cannot record AI usage", exc_info=True)

    def ai_usage(self, pid: str) -> dict[str, int]:
        today = date.today()
        month_start = today.replace(day=1)
        db = get_db()
        d = db.query_one("SELECT COUNT(*) AS calls, COALESCE(SUM(input_tokens),0) AS i, COALESCE(SUM(output_tokens),0)"
                         " AS o FROM ai_usage WHERE plugin_id=%s AND created_at >= %s", (pid, today)) or {}
        m = db.query_one("SELECT COUNT(*) AS calls, COALESCE(SUM(input_tokens),0) AS i, COALESCE(SUM(output_tokens),0)"
                         " AS o FROM ai_usage WHERE plugin_id=%s AND created_at >= %s", (pid, month_start)) or {}
        return {"day_calls": int(d.get("calls") or 0), "day_tokens": int(d.get("i") or 0) + int(d.get("o") or 0),
                "month_calls": int(m.get("calls") or 0), "month_input": int(m.get("i") or 0),
                "month_output": int(m.get("o") or 0),
                "month_tokens": int(m.get("i") or 0) + int(m.get("o") or 0)}


# ------------------------------------------------------------------ singleton
_manager: PluginManager | None = None


def init_manager(cfg: AppConfig) -> PluginManager:
    global _manager
    if _manager is not None:
        _manager.stop()
    _manager = PluginManager(cfg)
    return _manager


def get_manager() -> PluginManager | None:
    return _manager

