"""รายชื่อปลั๊กอินที่มากับโปรแกรม (เพิ่มปลั๊กอินใหม่ = เพิ่มบรรทัดที่นี่)

ระบุเป็น "module:Class" เพื่อ import เฉพาะตอนใช้ (SDK ของ AI/Google หนัก ไม่โหลดถ้าไม่จำเป็น)
"""
from __future__ import annotations

BUILTIN_PLUGINS: list[str] = [
    "app.plugins.channels.telegram:TelegramPlugin",
    "app.plugins.channels.line:LinePlugin",
    "app.plugins.storage.google_drive:GoogleDrivePlugin",
    "app.plugins.ai.claude:ClaudePlugin",
    "app.plugins.ai.openai_compat:OpenAIPlugin",
    "app.plugins.ai.openai_compat:DeepSeekPlugin",
    "app.plugins.ai.gemini:GeminiPlugin",
    "app.plugins.ai.openai_compat:OllamaPlugin",
]
