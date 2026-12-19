"""ปลั๊กอิน AI: Gemini (Google) — ใช้ SDK ทางการ `google-genai` + function calling แบบควบคุมเอง"""
from __future__ import annotations

import logging
from typing import Any

from app.plugins.ai.base import MAX_TOOL_ROUNDS, AIPlugin, ChatResult, common_fields
from app.plugins.base import PermanentPluginError, PluginError, SettingField

log = logging.getLogger(__name__)


def _thai_error(exc: Exception) -> PluginError:
    msg = str(exc)
    low = msg.lower()
    code = getattr(exc, "code", None) or getattr(exc, "status_code", None)
    if code in (401, 403) or "api key not valid" in low or "api_key_invalid" in low or "permission" in low:
        return PermanentPluginError("API Key ของ Gemini ไม่ถูกต้อง หรือยังไม่ได้เปิดใช้ Gemini API")
    if code == 404 or "not found" in low:
        return PermanentPluginError("ไม่พบโมเดลที่เลือก — กด \"ดึงรายชื่อโมเดล\" แล้วเลือกใหม่")
    if code == 429 or "quota" in low or "resource_exhausted" in low:
        return PluginError("เกินโควต้าการใช้งาน Gemini ลองใหม่ภายหลัง หรือเปิด billing ใน Google AI Studio")
    if code and int(code) >= 500:
        return PluginError("ระบบของ Google ขัดข้องชั่วคราว ลองใหม่อีกสักครู่")
    if "connect" in low or "timed out" in low or "getaddrinfo" in low:
        return PluginError("เชื่อมต่อ Google ไม่ได้ — ตรวจสอบอินเทอร์เน็ต")
    return PluginError(f"Gemini ผิดพลาด: {msg[:200]}")


class GeminiPlugin(AIPlugin):
    id = "ai_gemini"
    name = "AI — Gemini (Google)"
    description = "ถามยอดขาย/สต็อก และสรุปยอดปิดร้าน ด้วย Gemini (ใช้ API Key ของคุณเอง)"
    fields = [SettingField("api_key", "API Key", "secret", required=True, credential=True,
                           help="สร้างที่ Google AI Studio → Get API key")] + common_fields()
    guide = """วิธีขอ API Key ของ Gemini
1. เข้า https://aistudio.google.com แล้วเข้าสู่ระบบด้วยบัญชี Google
2. กด Get API key → Create API key → คัดลอก
3. (ถ้าใช้เยอะ) เปิด billing ของ project ใน Google Cloud เพื่อเพิ่มโควต้า
4. วางคีย์ → กด "ดึงรายชื่อโมเดล" → เลือกโมเดล → กด "ทดสอบ" → ผ่านแล้วติ๊ก "เปิดใช้" """

    def _client(self) -> Any:
        from google import genai

        return genai.Client(api_key=self.require("api_key"))

    def list_models(self) -> list[tuple[str, str]]:
        try:
            out = []
            for m in self._client().models.list():
                actions = m.supported_actions or []
                name = (m.name or "").removeprefix("models/")
                if "generateContent" in actions and "gemini" in name and "embedding" not in name:
                    out.append((name, m.display_name or name))
            return sorted(out)
        except PluginError:
            raise
        except Exception as exc:
            raise _thai_error(exc) from exc

    def _chat(self, system: str, question: str, tools: list[dict[str, Any]] | None) -> ChatResult:
        from google.genai import types

        client = self._client()
        decls = [types.FunctionDeclaration(name=t["name"], description=t["description"],
                                           parameters_json_schema=t["schema"]) for t in (tools or [])]
        config = types.GenerateContentConfig(
            system_instruction=system,
            tools=[types.Tool(function_declarations=decls)] if decls else None,
            automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
        )
        contents: list[Any] = [types.Content(role="user", parts=[types.Part(text=question)])]
        total_in = total_out = 0
        try:
            for _ in range(MAX_TOOL_ROUNDS):
                resp = client.models.generate_content(model=self.model, contents=contents, config=config)
                um = resp.usage_metadata
                if um:
                    total_in += um.prompt_token_count or 0
                    total_out += (um.candidates_token_count or 0) + (um.thoughts_token_count or 0)
                calls = resp.function_calls or []
                if not calls:
                    return ChatResult(resp.text or "", total_in, total_out)
                if resp.candidates and resp.candidates[0].content:
                    contents.append(resp.candidates[0].content)   # รวม thought_signature ที่ต้องส่งคืน
                parts = []
                for call in calls:
                    output = self.run_tool(call.name or "", dict(call.args or {}))
                    parts.append(types.Part.from_function_response(name=call.name or "", response=output))
                contents.append(types.Content(role="user", parts=parts))
            return ChatResult("ขออภัย คำถามนี้ซับซ้อนเกินไป ลองถามให้แคบลง", total_in, total_out)
        except PluginError:
            raise
        except Exception as exc:
            raise _thai_error(exc) from exc
