"""ปลั๊กอิน AI ที่ใช้รูปแบบ OpenAI Chat Completions: ChatGPT, DeepSeek, Ollama (AI ในเครื่อง)

ใช้ SDK `openai` ตัวเดียว ต่างกันแค่ base_url / คีย์
Ollama: โมเดลที่ไม่รองรับเครื่องมือ → ระบบดึงข้อมูลสรุปใส่ prompt ให้แทน
"""
from __future__ import annotations

import json
import logging
from datetime import date, timedelta
from typing import Any

from app import timeutil
from app.plugins import ai_tools
from app.plugins.ai.base import MAX_TOOL_ROUNDS, AIPlugin, ChatResult, common_fields
from app.plugins.base import PermanentPluginError, PluginError, SettingField

log = logging.getLogger(__name__)


def _thai_error(exc: Exception, vendor: str) -> PluginError:
    import openai

    msg = str(getattr(exc, "message", "") or exc)
    low = msg.lower()
    if isinstance(exc, openai.AuthenticationError):
        return PermanentPluginError(f"API Key ของ {vendor} ไม่ถูกต้อง")
    if isinstance(exc, openai.PermissionDeniedError):
        return PermanentPluginError(f"คีย์นี้ไม่มีสิทธิ์ใช้โมเดลนี้ ({vendor})")
    if isinstance(exc, openai.NotFoundError):
        return PermanentPluginError("ไม่พบโมเดลที่เลือก — กด \"ดึงรายชื่อโมเดล\" แล้วเลือกใหม่")
    if isinstance(exc, openai.RateLimitError):
        if "quota" in low or "balance" in low or "insufficient" in low:
            return PermanentPluginError(f"เครดิต/โควต้า {vendor} หมด — เติมเงินในบัญชีผู้ให้บริการ")
        return PluginError(f"ใช้งานถี่เกินกำหนดของ {vendor} ลองใหม่อีกสักครู่")
    if isinstance(exc, openai.APITimeoutError):
        return PluginError(f"{vendor} ตอบช้าเกินไป (timeout) ลองใหม่อีกครั้ง")
    if isinstance(exc, openai.APIConnectionError):
        if vendor == "Ollama":
            return PluginError("เชื่อมต่อ Ollama ไม่ได้ — เปิดโปรแกรม Ollama แล้วหรือยัง? ตรวจ URL ด้วย")
        return PluginError(f"เชื่อมต่อ {vendor} ไม่ได้ — ตรวจสอบอินเทอร์เน็ต")
    if isinstance(exc, openai.APIStatusError):
        code = getattr(exc, "status_code", 0)
        if code == 402 or "balance" in low:
            return PermanentPluginError(f"ยอดเงินในบัญชี {vendor} ไม่พอ")
        if code >= 500:
            return PluginError(f"ระบบของ {vendor} ขัดข้องชั่วคราว ลองใหม่อีกสักครู่")
        return PermanentPluginError(f"{vendor} ผิดพลาด: {msg[:200]}")
    return PluginError(f"{vendor} ผิดพลาด: {msg[:200]}")


class _OpenAICompatPlugin(AIPlugin):
    vendor = "OpenAI"
    base_url: str | None = None

    def _base_url(self) -> str | None:
        return self.base_url

    def _api_key(self) -> str:
        return self.require("api_key")

    def _client(self) -> Any:
        import openai

        return openai.OpenAI(api_key=self._api_key(), base_url=self._base_url(), timeout=90.0, max_retries=2)

    def _filter_model(self, model_id: str) -> bool:
        return True

    def list_models(self) -> list[tuple[str, str]]:
        try:
            ids = sorted(m.id for m in self._client().models.list() if self._filter_model(m.id))
            return [(i, i) for i in ids]
        except PluginError:
            raise
        except Exception as exc:
            raise _thai_error(exc, self.vendor) from exc

    def _chat(self, system: str, question: str, tools: list[dict[str, Any]] | None) -> ChatResult:
        client = self._client()
        api_tools = [{"type": "function", "function": {"name": t["name"], "description": t["description"],
                                                       "parameters": t["schema"]}} for t in (tools or [])]
        messages: list[dict[str, Any]] = [{"role": "system", "content": system}, {"role": "user", "content": question}]
        total_in = total_out = 0
        try:
            for _ in range(MAX_TOOL_ROUNDS):
                kwargs: dict[str, Any] = dict(model=self.model, messages=messages)
                if api_tools:
                    kwargs["tools"] = api_tools
                try:
                    resp = client.chat.completions.create(**kwargs)
                except Exception as exc:
                    if api_tools and self._tools_unsupported(exc):
                        return self._chat_without_tools(system, question, total_in, total_out)
                    raise
                if resp.usage:
                    total_in += resp.usage.prompt_tokens or 0
                    total_out += resp.usage.completion_tokens or 0
                choice = resp.choices[0]
                msg = choice.message
                if not msg.tool_calls:
                    return ChatResult(msg.content or "", total_in, total_out)
                messages.append({"role": "assistant", "content": msg.content or "",
                                 "tool_calls": [{"id": c.id, "type": "function",
                                                 "function": {"name": c.function.name,
                                                              "arguments": c.function.arguments or "{}"}}
                                                for c in msg.tool_calls]})
                for call in msg.tool_calls:
                    try:
                        args = json.loads(call.function.arguments or "{}")
                    except ValueError:
                        args = {}
                    output = self.run_tool(call.function.name, args if isinstance(args, dict) else {})
                    messages.append({"role": "tool", "tool_call_id": call.id,
                                     "content": ai_tools.tool_result_text(output)})
            return ChatResult("ขออภัย คำถามนี้ซับซ้อนเกินไป ลองถามให้แคบลง", total_in, total_out)
        except PluginError:
            raise
        except Exception as exc:
            raise _thai_error(exc, self.vendor) from exc

    @staticmethod
    def _tools_unsupported(exc: Exception) -> bool:
        text = str(exc).lower()
        return "does not support tools" in text or "tool" in text and "not support" in text

    def _chat_without_tools(self, system: str, question: str, total_in: int, total_out: int) -> ChatResult:
        """โมเดลไม่รองรับเครื่องมือ: ดึงข้อมูลที่น่าจะใช้ใส่ไว้ใน prompt ให้เลย"""
        today = timeutil.business_today()
        context = {
            "วันนี้": ai_tools.run_tool("get_sales_summary", {"start": str(today), "end": str(today)}),
            "เมื่อวาน": ai_tools.run_tool("get_sales_summary", {"start": str(today - timedelta(days=1)),
                                                                "end": str(today - timedelta(days=1))}),
            "7วันล่าสุดรายวัน": ai_tools.run_tool("get_daily_sales", {"start": str(today - timedelta(days=6)),
                                                                      "end": str(today)}),
            "เดือนนี้": ai_tools.run_tool("get_sales_summary", {"start": str(today.replace(day=1)), "end": str(today)}),
            "ขายดีเดือนนี้": ai_tools.run_tool("get_top_products", {"start": str(today.replace(day=1)),
                                                                     "end": str(today), "limit": 10}),
            "สินค้าใกล้หมด": ai_tools.run_tool("get_low_stock", {}),
        }
        prompt = (f"{question}\n\nข้อมูลจากระบบ (JSON) ใช้ตอบได้เท่านั้น ถ้าไม่มีข้อมูลที่ถามให้บอกตรง ๆ:\n"
                  + json.dumps(context, ensure_ascii=False))
        resp = self._client().chat.completions.create(
            model=self.model, messages=[{"role": "system", "content": system}, {"role": "user", "content": prompt}])
        if resp.usage:
            total_in += resp.usage.prompt_tokens or 0
            total_out += resp.usage.completion_tokens or 0
        return ChatResult(resp.choices[0].message.content or "", total_in, total_out)


class OpenAIPlugin(_OpenAICompatPlugin):
    id = "ai_openai"
    name = "AI — ChatGPT (OpenAI)"
    vendor = "OpenAI"
    description = "ถามยอดขาย/สต็อก และสรุปยอดปิดร้าน ด้วย ChatGPT (ใช้ API Key ของคุณเอง)"
    fields = [SettingField("api_key", "API Key", "secret", required=True, credential=True,
                           help="สร้างที่ platform.openai.com → API keys")] + common_fields()
    guide = """วิธีขอ API Key ของ OpenAI (ChatGPT)
1. เข้า https://platform.openai.com แล้วเข้าสู่ระบบ (แยกจากแพ็กเกจ ChatGPT Plus)
2. Settings → Billing → เติมเครดิต
3. API keys → Create new secret key → คัดลอก (ขึ้นต้นด้วย sk-…)
4. วางคีย์ → กด "ดึงรายชื่อโมเดล" → เลือกโมเดล → กด "ทดสอบ" → ผ่านแล้วติ๊ก "เปิดใช้" """

    def _filter_model(self, model_id: str) -> bool:
        m = model_id.lower()
        skip = ("embedding", "whisper", "tts", "dall-e", "image", "audio", "realtime", "moderation", "transcribe",
                "search", "davinci", "babbage")
        return m.startswith(("gpt", "o", "chatgpt")) and not any(s in m for s in skip)


class DeepSeekPlugin(_OpenAICompatPlugin):
    id = "ai_deepseek"
    name = "AI — DeepSeek"
    vendor = "DeepSeek"
    base_url = "https://api.deepseek.com"
    description = "ถามยอดขาย/สต็อก และสรุปยอดปิดร้าน ด้วย DeepSeek (ใช้ API Key ของคุณเอง)"
    fields = [SettingField("api_key", "API Key", "secret", required=True, credential=True,
                           help="สร้างที่ platform.deepseek.com → API keys")] + common_fields()
    guide = """วิธีขอ API Key ของ DeepSeek
1. เข้า https://platform.deepseek.com แล้วสมัคร/เข้าสู่ระบบ
2. Top up → เติมเงิน
3. API keys → Create new API key → คัดลอก
4. วางคีย์ → กด "ดึงรายชื่อโมเดล" → เลือกโมเดล → กด "ทดสอบ" → ผ่านแล้วติ๊ก "เปิดใช้"

หมายเหตุ: ข้อมูลที่ถามจะถูกส่งไปประมวลผลที่เซิร์ฟเวอร์ของ DeepSeek"""


class OllamaPlugin(_OpenAICompatPlugin):
    id = "ai_ollama"
    name = "AI ในเครื่อง — Ollama"
    vendor = "Ollama"
    icon = "🖥"
    description = "AI ที่รันในเครื่องร้านเอง ข้อมูลไม่ออกนอกร้าน ไม่เสียค่า API (ต้องติดตั้ง Ollama)"
    fields = [SettingField("url", "URL ของ Ollama", "text", default="http://localhost:11434", credential=True,
                           help="เครื่องนี้ = http://localhost:11434 หรือ IP เครื่องอื่นในร้าน")] + common_fields()
    guide = """วิธีใช้ AI ในเครื่อง (Ollama)
1. ดาวน์โหลดและติดตั้ง Ollama จาก https://ollama.com
2. เปิด Command Prompt แล้วดาวน์โหลดโมเดล เช่น  ollama pull qwen2.5:7b
   (ควรลองหลายโมเดลว่าตัวไหนตอบภาษาไทยได้ดีบนเครื่องของคุณ)
3. กลับมาที่นี่ → กด "ดึงรายชื่อโมเดล" → เลือก → กด "ทดสอบ" → ผ่านแล้วติ๊ก "เปิดใช้"

ข้อควรรู้
• ต้องใช้เครื่องที่แรงพอ (RAM 16GB ขึ้นไป / มีการ์ดจอจะเร็วขึ้นมาก) เครื่องหน้าร้านทั่วไปอาจตอบช้า
• ติดตั้ง Ollama บนเครื่องอื่นที่แรงกว่าในร้านได้ แล้วใส่ URL เป็น http://<IP เครื่องนั้น>:11434
• ข้อมูลไม่ถูกส่งออกนอกเครื่อง และไม่มีค่าใช้จ่ายรายครั้ง"""

    def _base_url(self) -> str:
        url = str(self.setting("url") or "http://localhost:11434").rstrip("/")
        return url if url.endswith("/v1") else url + "/v1"

    def _api_key(self) -> str:
        return "ollama"  # Ollama ไม่ใช้คีย์ แต่ SDK ต้องมีค่า

    def _check_limits(self) -> None:
        return  # ในเครื่อง ไม่มีค่าใช้จ่าย
