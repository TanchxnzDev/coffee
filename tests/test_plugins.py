"""Phase 3: ระบบปลั๊กอิน — ไม่ใช้คีย์/เน็ตจริง (จำลองการตอบกลับของแต่ละบริการ)"""
from __future__ import annotations

from datetime import date
from decimal import Decimal
from types import SimpleNamespace
from typing import Any

import pytest

from app.config import AppConfig
from app.models import order, product, report, stock
from app.models.payment import make_payment
from app.plugins import ai_tools, commands, formatters
from app.plugins.base import PermanentPluginError, PluginError
from app.plugins.manager import PluginManager
from app.services.cart import Cart, CartItem
from app.services.events import hub
from tests.fake_plugin import FakeChannel


@pytest.fixture(autouse=True)
def fake_keyring(monkeypatch):
    """ไม่แตะ Windows Credential Manager จริงของเครื่อง"""
    store: dict[tuple[str, str], str] = {}
    import keyring

    monkeypatch.setattr(keyring, "get_password", lambda s, u: store.get((s, u)))
    monkeypatch.setattr(keyring, "set_password", lambda s, u, p: store.__setitem__((s, u), p))
    monkeypatch.setattr(keyring, "delete_password", lambda s, u: store.pop((s, u), None))
    return store


@pytest.fixture()
def mgr(db, tmp_path):
    FakeChannel.sent = []
    FakeChannel.fail_mode = ""
    cfg = AppConfig(path=tmp_path / "config.ini")
    m = PluginManager(cfg, ["tests.fake_plugin:FakeChannel", "app.plugins.channels.telegram:TelegramPlugin",
                            "app.plugins.channels.line:LinePlugin", "app.plugins.ai.claude:ClaudePlugin",
                            "app.plugins.ai.openai_compat:OpenAIPlugin", "app.plugins.ai.gemini:GeminiPlugin"])
    yield m
    m.stop()


def _enable_fake(m: PluginManager) -> None:
    m.save("fake", {"events": ["day.closed", "order.voided", "stock.low"]}, {"token": "abc123456789"})
    assert m.test("fake") == "ok"
    m.set_enabled("fake", True)


def _sell(qty: int = 1) -> tuple[int, str]:
    p = product.find_by_barcode("8850000000011")
    cart = Cart()
    cart.add(CartItem(p.id, p.name, p.price, p.cost, quantity=qty))
    return order.save_order(cart, None, "completed", make_payment("cash", cart.total))


# ------------------------------------------------------------------ manager / settings
def test_secret_goes_to_keyring_not_db(mgr, fake_keyring, db):
    mgr.save("fake", {}, {"token": "super-secret-token"})
    assert mgr.get_secret("fake", "token") == "super-secret-token"
    raw = db.scalar("SELECT settings_json FROM plugin_settings WHERE plugin_id='fake'")
    assert "super-secret-token" not in (raw or "")


def test_enable_requires_test_and_credential_change_resets(mgr):
    mgr.save("fake", {}, {"token": "abc123456789"})
    with pytest.raises(PluginError):
        mgr.set_enabled("fake", True)
    mgr.test("fake")
    mgr.set_enabled("fake", True)
    assert mgr.is_enabled("fake")
    assert mgr.save("fake", {}, {"token": "new-token-123456"}) is True
    assert not mgr.is_enabled("fake") and not mgr.is_tested("fake")
    assert mgr.save("fake", {}, {"token": None}) is False   # เว้นว่าง = ใช้ค่าเดิม


def test_only_one_ai_enabled(mgr):
    for pid in ("ai_claude", "ai_openai"):
        mgr._write(pid, tested_ok=True)
    mgr.set_enabled("ai_claude", True)
    msg = mgr.set_enabled("ai_openai", True)
    assert "ทีละเจ้า" in msg and not mgr.is_enabled("ai_claude") and mgr.active_ai().id == "ai_openai"


# ------------------------------------------------------------------ events → outbox
def test_day_closed_flows_to_channel(mgr):
    _enable_fake(mgr)
    _sell(2)
    mgr.on_event("day.closed", {})
    assert mgr.outbox.process_due() == 1
    text = FakeChannel.sent[-1]
    assert "สรุปยอด" in text and "฿130.00" in text and "ครัวซองต์" in text


def test_void_and_low_stock_events_via_hub(mgr):
    _enable_fake(mgr)
    unsub = hub.subscribe(mgr.on_event)
    try:
        oid, no = _sell(1)          # ครัวซองต์ไม่มีสต็อก (0 → -1) ต่ำกว่าขั้นต่ำ → stock.low
        order.void_order(oid, None, "ทดสอบ")
    finally:
        unsub()
    mgr.outbox.process_due()
    joined = "\n".join(FakeChannel.sent)
    assert "ยกเลิกบิล" in joined and no in joined and "ใกล้หมด" in joined
    # แจ้ง stock.low วันละครั้งต่อสินค้า
    before = len(FakeChannel.sent)
    mgr.on_event("stock.changed", {})
    assert mgr.outbox.process_due() == 0 and len(FakeChannel.sent) == before


def test_outbox_retry_and_dead(mgr, db):
    _enable_fake(mgr)
    FakeChannel.fail_mode = "temp"
    mgr.dispatch("order.voided", {"order_no": "X-1", "grand_total": "10", "reason": "r"})
    mgr.outbox.process_due()
    row = db.query_one("SELECT status, attempts, next_try_at FROM plugin_outbox ORDER BY id DESC LIMIT 1")
    assert row["status"] == "failed" and row["attempts"] == 1
    assert mgr.outbox.process_due() == 0          # ยังไม่ถึงเวลาลองใหม่
    FakeChannel.fail_mode = ""
    db.execute("UPDATE plugin_outbox SET next_try_at = NOW() - INTERVAL 1 SECOND")
    mgr.outbox.process_due()
    assert db.scalar("SELECT status FROM plugin_outbox ORDER BY id DESC LIMIT 1") == "sent"
    FakeChannel.fail_mode = "perm"
    mgr.dispatch("order.voided", {"order_no": "X-2", "grand_total": "10", "reason": "r"})
    mgr.outbox.process_due()
    assert db.scalar("SELECT status FROM plugin_outbox ORDER BY id DESC LIMIT 1") == "dead"


def test_outbox_survives_db_outage(mgr, monkeypatch):
    _enable_fake(mgr)
    from app.plugins import outbox as ob

    real = ob.get_db

    class Down:
        def execute(self, *a: Any, **k: Any) -> int:
            raise RuntimeError("db down")

    monkeypatch.setattr(ob, "get_db", lambda: Down())
    mgr.outbox.enqueue("fake", "system.db_down", {"text": "DB หลุด"})
    assert len(mgr.outbox._memory) == 1
    monkeypatch.setattr(ob, "get_db", real)
    mgr.outbox._flush_memory()
    assert not mgr.outbox._memory and mgr.outbox.process_due() == 1 and FakeChannel.sent[-1] == "DB หลุด"


def test_disabled_plugin_jobs_marked_dead(mgr, db):
    _enable_fake(mgr)
    mgr.dispatch("order.voided", {"order_no": "X-3", "grand_total": "1", "reason": "r"})
    mgr.set_enabled("fake", False)
    mgr.outbox.process_due()
    assert db.scalar("SELECT status FROM plugin_outbox ORDER BY id DESC LIMIT 1") == "dead"


# ------------------------------------------------------------------ chat commands / AI tools
def test_commands(mgr):
    _sell(1)
    assert "ยอดวันนี้" in commands.handle("/ยอด", mgr) and "฿65.00" in commands.handle("/today", mgr)
    assert "7 วัน" in commands.handle("/ยอด 7", mgr)
    assert "สต็อก" in commands.handle("/stock@MyBot", mgr)
    assert "ยังไม่ได้เปิดปลั๊กอิน AI" in commands.handle("/ถาม วันนี้ขายอะไร", mgr)
    assert commands.handle("สวัสดี", mgr) == ""
    assert "คำสั่ง" in commands.handle("/xyz", mgr)


def test_ai_tools_match_reports(db):
    _sell(3)
    today = str(date.today())
    s = ai_tools.run_tool("get_sales_summary", {"start": today, "end": today})
    assert s["bills"] == 1 and s["revenue"] == float(report.summary(date.today(), date.today())["revenue"])
    assert ai_tools.run_tool("get_top_products", {"start": today, "end": today})["top"][0]["qty"] == 3
    assert "error" in ai_tools.run_tool("get_bills", {"start": today, "end": today}, detail=False)
    assert ai_tools.run_tool("get_bills", {"start": today, "end": today}, detail=True)["bills"]
    assert "error" in ai_tools.run_tool("drop_table", {})


# ------------------------------------------------------------------ Telegram (จำลอง Bot API)
class FakeResp:
    def __init__(self, status: int, data: Any) -> None:
        self.status_code = status
        self._data = data
        self.text = str(data)

    def json(self) -> Any:
        return self._data


def test_telegram_test_and_errors(mgr, monkeypatch):
    import httpx

    calls: list[tuple[str, dict]] = []

    def fake_post(url: str, json: dict | None = None, timeout: float = 0) -> FakeResp:
        method = url.rsplit("/", 1)[-1]
        calls.append((method, json or {}))
        if "/botBAD/" in url:
            return FakeResp(401, {"ok": False, "error_code": 401, "description": "Unauthorized"})
        if method == "getMe":
            return FakeResp(200, {"ok": True, "result": {"username": "shop_bot"}})
        if method == "getUpdates":
            return FakeResp(200, {"ok": True, "result": [{"update_id": 5, "message": {
                "chat": {"id": 777, "first_name": "เจ้าของ"}, "text": "hi"}}]})
        return FakeResp(200, {"ok": True, "result": {}})

    monkeypatch.setattr(httpx, "post", fake_post)
    tg = mgr.plugins["telegram"]
    mgr.save("telegram", {"chat_ids": ""}, {"token": "BAD"})
    with pytest.raises(PermanentPluginError, match="Token ไม่ถูกต้อง"):
        mgr.test("telegram")
    mgr.save("telegram", {"chat_ids": ""}, {"token": "123:GOOD"})
    with pytest.raises(PermanentPluginError, match="Chat ID"):
        mgr.test("telegram")
    res = tg.run_action("find_chat")
    assert res.values["chat_ids"] == "777"
    mgr.save("telegram", {"chat_ids": "777"}, {})
    assert "shop_bot" in mgr.test("telegram")
    assert calls[-1][0] == "sendMessage" and calls[-1][1]["chat_id"] == 777

    # คำสั่งจากแชตที่ไม่ได้อนุญาต → ไม่ตอบข้อมูล
    sent: list[tuple[int, str]] = []
    monkeypatch.setattr(tg, "send_text", lambda text, ids=None: sent.append((ids[0], text)))
    tg._handle_update({"message": {"chat": {"id": 999}, "text": "/ยอด"}})
    assert "ยังไม่ได้รับอนุญาต" in sent[-1][1] and "฿" not in sent[-1][1]
    tg._handle_update({"message": {"chat": {"id": 777}, "text": "/ยอด"}})
    assert sent[-1][0] == 777 and "ยอดวันนี้" in sent[-1][1]


# ------------------------------------------------------------------ LINE (จำลอง Messaging API)
def test_line_push_and_quota(mgr, monkeypatch):
    import httpx

    calls: list[tuple[str, str, dict | None]] = []
    mode = {"quota": False}

    def fake_request(method: str, url: str, headers: dict, json: dict | None = None, timeout: float = 0) -> FakeResp:
        calls.append((method, url, json))
        if mode["quota"] and url.endswith("/push"):
            return FakeResp(429, {"message": "You have reached your monthly limit."})
        if url.endswith("/info"):
            return FakeResp(200, {"displayName": "ร้านกาแฟ"})
        return FakeResp(200, {})

    monkeypatch.setattr(httpx, "request", fake_request)
    mgr.save("line", {"target_type": "push", "target_ids": "U123"}, {"token": "tok-1234567890"})
    assert "ร้านกาแฟ" in mgr.test("line")
    assert calls[-1][2]["to"] == "U123"
    mode["quota"] = True
    with pytest.raises(PluginError, match="โควต้า"):
        mgr.plugins["line"].send_text("x")


# ------------------------------------------------------------------ AI adapters (จำลอง SDK)
def _claude_resp(stop: str, content: list[Any]) -> Any:
    return SimpleNamespace(stop_reason=stop, content=content, usage=SimpleNamespace(input_tokens=100, output_tokens=20))


def test_claude_tool_loop_and_usage(mgr, monkeypatch, db):
    _sell(2)
    plugin = mgr.plugins["ai_claude"]
    mgr.save("ai_claude", {"model": "claude-opus-5-5"}, {"api_key": "sk-ant-test"})
    today = str(date.today())
    seen: list[dict] = []

    class Messages:
        def create(self, **kw: Any) -> Any:
            seen.append(kw)
            if len(seen) == 1:
                return _claude_resp("tool_use", [SimpleNamespace(type="tool_use", id="t1", name="get_sales_summary",
                                                                  input={"start": today, "end": today})])
            result = kw["messages"][-1]["content"][0]
            assert result["type"] == "tool_result" and '"bills": 1' in result["content"]
            return _claude_resp("end_turn", [SimpleNamespace(type="text", text="วันนี้ขายได้ 130 บาท")])

    monkeypatch.setattr(plugin, "_client", lambda: SimpleNamespace(messages=Messages()))
    assert plugin.ask("วันนี้ขายได้เท่าไร") == "วันนี้ขายได้ 130 บาท"
    assert seen[0]["tools"][0]["name"] == "get_sales_summary" and "tool_choice" not in seen[0]
    assert mgr.ai_usage("ai_claude")["month_tokens"] == 240

    # เพดานต่อวัน
    mgr.save("ai_claude", {"max_calls_per_day": 1}, {})
    with pytest.raises(PluginError, match="ครบ 1 ครั้ง"):
        plugin.ask("อีกครั้ง")


def test_claude_refusal(mgr, monkeypatch):
    plugin = mgr.plugins["ai_claude"]
    mgr.save("ai_claude", {"model": "claude-opus-5-5"}, {"api_key": "k"})
    monkeypatch.setattr(plugin, "_client", lambda: SimpleNamespace(messages=SimpleNamespace(
        create=lambda **kw: _claude_resp("refusal", []))))
    assert "ปฏิเสธ" in plugin.ask("x")


def test_openai_compat_tool_loop(mgr, monkeypatch):
    _sell(1)
    plugin = mgr.plugins["ai_openai"]
    mgr.save("ai_openai", {"model": "gpt-test"}, {"api_key": "sk-test"})
    today = str(date.today())
    step = {"n": 0}

    def create(**kw: Any) -> Any:
        step["n"] += 1
        usage = SimpleNamespace(prompt_tokens=50, completion_tokens=10)
        if step["n"] == 1:
            call = SimpleNamespace(id="c1", function=SimpleNamespace(
                name="get_top_products", arguments='{"start": "%s", "end": "%s"}' % (today, today)))
            return SimpleNamespace(usage=usage, choices=[SimpleNamespace(message=SimpleNamespace(
                content=None, tool_calls=[call]))])
        assert kw["messages"][-1]["role"] == "tool" and "ครัวซองต์" in kw["messages"][-1]["content"]
        return SimpleNamespace(usage=usage, choices=[SimpleNamespace(message=SimpleNamespace(
            content="ขายดีคือครัวซองต์", tool_calls=None))])

    monkeypatch.setattr(plugin, "_client", lambda: SimpleNamespace(chat=SimpleNamespace(
        completions=SimpleNamespace(create=create))))
    assert plugin.ask("อะไรขายดี") == "ขายดีคือครัวซองต์"


def test_gemini_function_calling(mgr, monkeypatch):
    _sell(1)
    plugin = mgr.plugins["ai_gemini"]
    mgr.save("ai_gemini", {"model": "gemini-test"}, {"api_key": "g-test"})
    step = {"n": 0}

    def generate_content(model: str, contents: list, config: Any) -> Any:
        step["n"] += 1
        um = SimpleNamespace(prompt_token_count=30, candidates_token_count=5, thoughts_token_count=0)
        if step["n"] == 1:
            return SimpleNamespace(usage_metadata=um, text=None, candidates=[],
                                   function_calls=[SimpleNamespace(name="get_low_stock", args={})])
        assert contents[-1].parts[0].function_response.name == "get_low_stock"
        return SimpleNamespace(usage_metadata=um, text="มีสินค้าใกล้หมด 1 รายการ", candidates=[], function_calls=None)

    monkeypatch.setattr(plugin, "_client", lambda: SimpleNamespace(models=SimpleNamespace(
        generate_content=generate_content)))
    assert plugin.ask("อะไรใกล้หมด") == "มีสินค้าใกล้หมด 1 รายการ"


def test_day_summary_with_ai(mgr, monkeypatch):
    _enable_fake(mgr)
    ai = mgr.plugins["ai_claude"]
    mgr._write("ai_claude", tested_ok=True)
    mgr.set_enabled("ai_claude", True)
    monkeypatch.setattr(ai, "summarize_day", lambda s: "วันนี้ขายดีกว่าปกติ")
    _sell(1)
    mgr.on_event("day.closed", {})
    mgr.outbox.process_due()
    assert "🤖 AI สรุป" in FakeChannel.sent[-1] and "วันนี้ขายดีกว่าปกติ" in FakeChannel.sent[-1]


def test_formatters_split_and_texts():
    from app.plugins.channels.base import split_text

    parts = split_text("\n".join(f"บรรทัด {i}" for i in range(2000)), 4000)
    assert len(parts) > 1 and all(len(p) <= 4000 for p in parts)
    assert "ฐานข้อมูล" in formatters.format_event("system.db_down", {"minutes": 6}, "ร้าน")
    _ = Decimal, stock
