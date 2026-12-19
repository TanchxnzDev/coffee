"""ปลั๊กอิน AI: Claude (Anthropic) — ใช้ SDK ทางการ `anthropic` + Messages API + tool use"""
from __future__ import annotations

import logging
from typing import Any

from app.plugins.ai.base import MAX_TOOL_ROUNDS, AIPlugin, ChatResult, common_fields
from app.plugins.ai_tools import tool_result_text
from app.plugins.base import PermanentPluginError, PluginError, SettingField

log = logging.getLogger(__name__)


def _thai_error(exc: Exception) -> PluginError:
    import anthropic

    msg = str(getattr(exc, "message", "") or exc)
    if isinstance(exc, anthropic.AuthenticationError):
        return PermanentPluginError("API Key ของ Claude ไม่ถูกต้อง")
    if isinstance(exc, anthropic.PermissionDeniedError):
        return PermanentPluginError("คีย์นี้ไม่มีสิทธิ์ใช้โมเดลนี้")
    if isinstance(exc, anthropic.NotFoundError):
        return PermanentPluginError("ไม่พบโมเดลที่เลือก — กด \"ดึงรายชื่อโมเดล\" แล้วเลือกใหม่")
    if isinstance(exc, anthropic.RateLimitError):
        return PluginError("ใช้งานถี่เกินกำหนดของ Anthropic ลองใหม่อีกสักครู่")
    if isinstance(exc, anthropic.BadRequestError):
        if "credit" in msg.lower() or "billing" in msg.lower():
            return PermanentPluginError("เครดิต API ของ Anthropic หมด — เติมเครดิตที่ Claude Console (Billing)")
        return PermanentPluginError(f"คำขอไม่ถูกต้อง: {msg[:200]}")
    if isinstance(exc, anthropic.APITimeoutError):
        return PluginError("Claude ตอบช้าเกินไป (timeout) ลองใหม่อีกครั้ง")
    if isinstance(exc, anthropic.APIConnectionError):
        return PluginError("เชื่อมต่อ Anthropic ไม่ได้ — ตรวจสอบอินเทอร์เน็ต")
    if isinstance(exc, anthropic.APIStatusError) and getattr(exc, "status_code", 0) >= 500:
        return PluginError("ระบบของ Anthropic ขัดข้องชั่วคราว ลองใหม่อีกสักครู่")
    return PluginError(f"Claude ผิดพลาด: {msg[:200]}")


class ClaudePlugin(AIPlugin):
    id = "ai_claude"
    name = "AI — Claude"
    description = "ถามยอดขาย/สต็อกเป็นภาษาไทย และสรุปยอดปิดร้าน ด้วย Claude (ใช้ API Key ของคุณเอง)"
    default_model = "claude-opus-5-5"
    fields = [SettingField("api_key", "API Key", "secret", required=True, credential=True,
                           help="สร้างที่ Claude Console → API Keys")] + common_fields("claude-opus-5-5")
    guide = """วิธีขอ API Key ของ Claude
1. เข้า https://platform.claude.com แล้วสมัคร/เข้าสู่ระบบ (บัญชีนี้แยกจาก claude.ai)
2. เมนู Billing → เติมเครดิต (คิดเงินตามการใช้งานจริง)
3. เมนู API Keys → Create Key → คัดลอกคีย์ (ขึ้นต้นด้วย sk-ant-…)
4. วางคีย์ในช่อง API Key → กด "ดึงรายชื่อโมเดล" → เลือกโมเดล → กด "ทดสอบ"
5. ทดสอบผ่านแล้วติ๊ก "เปิดใช้"

หมายเหตุ: คีย์เก็บใน Windows Credential Manager ของเครื่องนี้เท่านั้น
ค่าใช้จ่ายเรียกเก็บจากบัญชี Anthropic ของคุณ — ตั้งเพดานใช้งานด้านล่างกันบิลบานปลายได้"""

    def _client(self) -> Any:
        import anthropic

        return anthropic.Anthropic(api_key=self.require("api_key"), timeout=60.0, max_retries=2)

    def list_models(self) -> list[tuple[str, str]]:
        try:
            return [(m.id, getattr(m, "display_name", "") or m.id) for m in self._client().models.list()]
        except PluginError:
            raise
        except Exception as exc:
            raise _thai_error(exc) from exc

    def _chat(self, system: str, question: str, tools: list[dict[str, Any]] | None) -> ChatResult:
        client = self._client()
        api_tools = [{"name": t["name"], "description": t["description"], "input_schema": t["schema"]}
                     for t in (tools or [])]
        messages: list[dict[str, Any]] = [{"role": "user", "content": question}]
        total_in = total_out = 0
        try:
            for _ in range(MAX_TOOL_ROUNDS):
                kwargs: dict[str, Any] = dict(model=self.model, max_tokens=16000, system=system, messages=messages)
                if api_tools:
                    kwargs["tools"] = api_tools
                resp = client.messages.create(**kwargs)
                total_in += resp.usage.input_tokens or 0
                total_out += resp.usage.output_tokens or 0
                if resp.stop_reason == "refusal":
                    return ChatResult("ขออภัย AI ปฏิเสธคำถามนี้", total_in, total_out)
                if resp.stop_reason != "tool_use":
                    text = "".join(b.text for b in resp.content if b.type == "text")
                    return ChatResult(text, total_in, total_out)
                # ส่งเนื้อหาเดิมกลับทั้งก้อน (รวม thinking/tool_use blocks) แล้วตอบผลเครื่องมือในข้อความเดียว
                messages.append({"role": "assistant", "content": resp.content})
                results = []
                for block in resp.content:
                    if block.type == "tool_use":
                        output = self.run_tool(block.name, block.input if isinstance(block.input, dict) else {})
                        results.append({"type": "tool_result", "tool_use_id": block.id,
                                        "content": tool_result_text(output), "is_error": "error" in output})
                messages.append({"role": "user", "content": results})
            return ChatResult("ขออภัย คำถามนี้ซับซ้อนเกินไป ลองถามให้แคบลง", total_in, total_out)
        except PluginError:
            raise
        except Exception as exc:
            raise _thai_error(exc) from exc
