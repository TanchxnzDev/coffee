"""สร้างไฟล์ assets (icon.ico + เสียง wav) — รันครั้งเดียวก่อนแพ็ค .exe

    python tools/make_assets.py
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from PIL import Image, ImageDraw  # noqa: E402

from app import constants as C  # noqa: E402
from app.services.sound import generate_assets  # noqa: E402


def make_icon(path: Path) -> None:
    size = 256
    im = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    d.rounded_rectangle((8, 8, 248, 248), radius=56, fill="#78c2ad")
    # แก้วกาแฟ
    d.rounded_rectangle((62, 96, 162, 196), radius=18, fill="#ffffff")
    d.arc((140, 112, 200, 172), 270, 90, fill="#ffffff", width=14)
    d.rectangle((70, 104, 154, 128), fill="#6f4e37")
    # ไอร้อน
    for x in (88, 112, 136):
        d.arc((x - 10, 46, x + 10, 86), 90, 270, fill="#ffffff", width=6)
    d.rounded_rectangle((48, 200, 186, 214), radius=7, fill="#ffffff")
    path.parent.mkdir(parents=True, exist_ok=True)
    im.save(path, sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])


if __name__ == "__main__":
    make_icon(C.ICON_PATH)
    generate_assets(C.SOUNDS_DIR)
    (C.ASSETS_DIR / "images").mkdir(parents=True, exist_ok=True)
    print("assets created in", C.ASSETS_DIR)
