"""ส่วนกลางของปลั๊กอิน AI ทุกเจ้า: เพดานใช้งาน, prompt, สรุปยอดปิดร้าน, ทดสอบ, ดึงรายชื่อโมเดล

ตัวแปลงแต่ละเจ้าเขียนแค่ 2 อย่าง:
  list_models() -> [(id, ชื่อแสดง)]
  _chat(system, question, tools) -> ChatResult      (รวม loop เรียกเครื่องมือของเจ้านั้น)
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import date
from typing import Any

from app import timeutil
from app.plugins import ai_tools
from app.plugins.base import ActionResult, PermanentPluginError, Plugin, PluginError, SettingField

MAX_TOOL_ROUNDS = 6


@dataclass
class ChatResult:
    text: str
    input_tokens: int = 0
    output_tokens: int = 0


def common_fields(default_model: str = "") -> list[SettingField]:
    return [
        SettingField("model", "โมเดล", "choice", default=default_model, credential=True,
                     help="กด \"ดึงรายชื่อโมเดล\" หลังใส่คีย์"),
        SettingField("summarize_day", "สรุปยอดปิดร้านด้วย AI", "bool", default=True,
                     help="แนบบทสรุปจาก AI ไปกับข้อความสรุปยอด (Telegram/LINE)"),
        SettingField("detail", "ส่งรายละเอียดบิลให้ AI ได้", "bool", default=False,
                     help="ปิด = AI เห็นเฉพาะยอดสรุป (แนะนำ)"),
        SettingField("max_calls_per_day", "จำกัดจำนวนครั้ง/วัน", "int", default=50),
        SettingField("max_tokens_per_month", "จำกัด token/เดือน", "int", default=2_000_000,
                     help="กันค่าใช้จ่ายบานปลาย (ดูยอดใช้ได้ที่แท็บการใช้งาน AI)"),
    ]


class AIPlugin(Plugin):
    category = "ai"
    icon = "🤖"
    actions = [("load_models", "ดึงรายชื่อโมเดล")]
    default_model = ""

    # ------------------------------------------------------------ ต้อง override
    def list_models(self) -> list[tuple[str, str]]:
        raise NotImplementedError

    def _chat(self, system: str, question: str, tools: list[dict[str, Any]] | None) -> ChatResult:
        raise NotImplementedError

    # ------------------------------------------------------------ ส่วนกลาง
    @property
    def model(self) -> str:
        return str(self.setting("model") or self.default_model)

    @property
    def detail(self) -> bool:
        return bool(self.setting("detail"))

    def system_prompt(self) -> str:
        shop = self.manager.cfg.shop
        today = timeutil.business_today()
        return (
            f"คุณคือผู้ช่วยวิเคราะห์ข้อมูลของร้าน \"{shop.name}\" (ร้านกาแฟ) ใช้ระบบ POS ของร้าน\n"
            f"วันนี้คือ {today.isoformat()} (ปี ค.ศ.) สกุลเงิน {shop.currency} (บาท)\n"
            "กติกา:\n"
            "- ตอบเป็นภาษาไทย กระชับ เข้าใจง่าย เหมาะอ่านบนมือถือ (ไม่ใช้ตาราง markdown)\n"
            "- ตัวเลขทุกตัวต้องมาจากเครื่องมือที่ให้ไว้เท่านั้น ห้ามเดา ถ้าไม่มีข้อมูลให้บอกตรง ๆ\n"
            "- ช่วงวันที่ที่ผู้ใช้พูดถึง (วันนี้, เมื่อวาน, สัปดาห์นี้, เดือนนี้) ให้แปลงเป็นวันที่จริงก่อนเรียกเครื่องมือ\n"
            "- คุณอ่านข้อมูลได้อย่างเดียว แก้ไขข้อมูลในระบบไม่ได้"
        )

    def _check_limits(self) -> None:
        usage = self.manager.ai_usage(self.id)
        max_calls = int(self.setting("max_calls_per_day") or 0)
        max_tokens = int(self.setting("max_tokens_per_month") or 0)
        if max_calls and usage["day_calls"] >= max_calls:
            raise PluginError(f"ใช้ AI ครบ {max_calls} ครั้งของวันนี้แล้ว (ปรับได้ที่หน้าปลั๊กอิน)")
        if max_tokens and usage["month_tokens"] >= max_tokens:
            raise PluginError(f"ใช้ AI ครบเพดาน {max_tokens:,} token ของเดือนนี้แล้ว (ปรับได้ที่หน้าปลั๊กอิน)")

    def ask(self, question: str, purpose: str = "chat", use_tools: bool = True) -> str:
        if not self.model:
            raise PermanentPluginError("ยังไม่ได้เลือกโมเดล — กด \"ดึงรายชื่อโมเดล\" ที่หน้าปลั๊กอิน")
        self._check_limits()
        tools = ai_tools.tools_for(self.detail) if use_tools else None
        result = self._chat(self.system_prompt(), question, tools)
        self.manager.record_ai_usage(self.id, self.model, purpose, result.input_tokens, result.output_tokens)
        text = (result.text or "").strip()
        return text or "(AI ไม่ได้ตอบข้อความกลับมา)"

    def summarize_day(self, summary: dict[str, Any]) -> str:
        prompt = ("นี่คือสรุปยอดขายวันนี้ของร้าน (JSON):\n" + json.dumps(summary, ensure_ascii=False) +
                  "\n\nเขียนบทสรุปสั้น ๆ 3-5 บรรทัดสำหรับเจ้าของร้าน: ภาพรวมวันนี้, จุดที่น่าสนใจ, "
                  "สิ่งที่ควรทำพรุ่งนี้ (เช่น สั่งของที่ใกล้หมด) ถ้าต้องการเทียบกับวันก่อนให้ใช้เครื่องมือได้")
        return self.ask(prompt, purpose="day_summary")

    def run_tool(self, name: str, args: dict[str, Any] | None) -> dict[str, Any]:
        return ai_tools.run_tool(name, args, detail=self.detail)

    # ------------------------------------------------------------ test / actions
    def run_action(self, key: str) -> ActionResult:
        if key != "load_models":
            return super().run_action(key)
        models = self.list_models()
        if not models:
            raise PluginError("ไม่พบโมเดลที่ใช้ได้กับคีย์นี้")
        current = self.model
        values = {} if current in {m for m, _ in models} else {"model": self._pick_default(models)}
        return ActionResult(f"พบ {len(models)} โมเดล", values=values, choices={"model": models})

    def _pick_default(self, models: list[tuple[str, str]]) -> str:
        ids = [m for m, _ in models]
        return self.default_model if self.default_model in ids else ids[0]

    def test(self) -> str:
        models = self.list_models()           # ตรวจคีย์ไปในตัว
        ids = [m for m, _ in models]
        if not self.model or (ids and self.model not in ids):
            if not ids:
                raise PluginError("คีย์ใช้ได้ แต่ไม่พบโมเดลที่ใช้ได้")
            chosen = self._pick_default(models)
            settings = self.manager.settings(self.id)
            settings["model"] = chosen
            self.manager.save(self.id, settings, {})
        answer = self.ask("ยอดขายวันนี้เท่าไร ตอบสั้น ๆ 1-2 บรรทัด", purpose="test")
        return f"เชื่อมต่อสำเร็จ — โมเดล {self.model}\n\nคำตอบทดสอบ:\n{answer[:400]}"

    # AI ไม่ได้รับ event โดยตรง (ช่องทางแชตเป็นคนเรียก ask/summarize_day)
    def wants(self, event: str) -> bool:
        return False

    def handle(self, event: str, job: dict[str, Any]) -> None:
        raise PermanentPluginError("ปลั๊กอิน AI ไม่รับงานจากคิว")
