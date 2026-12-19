"""โหลดรูปเมนูเป็น thumbnail (Pillow) + cache เพื่อไม่ให้หน้าขายกระตุก"""
from __future__ import annotations

import logging
import shutil
import uuid
from pathlib import Path

from PIL import Image, ImageDraw, ImageTk

from app import constants as C

log = logging.getLogger(__name__)

_cache: dict[tuple[str, float, tuple[int, int]], ImageTk.PhotoImage] = {}
_placeholders: dict[tuple[str, tuple[int, int]], ImageTk.PhotoImage] = {}
PASTELS = ["#cdeee3", "#fde2c8", "#e3dcf7", "#d6ebfa", "#fbe0e6", "#e8f3cf", "#f6efc9"]


def resolve(image_path: str | None) -> Path | None:
    """image_path ใน DB เก็บเป็น path สัมพัทธ์จาก APP_DIR (ย้ายเครื่องได้)"""
    if not image_path:
        return None
    p = Path(image_path)
    if not p.is_absolute():
        p = C.APP_DIR / p
    return p if p.exists() else None


def thumbnail(image_path: str | None, size: tuple[int, int] = C.PRODUCT_THUMB_SIZE) -> ImageTk.PhotoImage | None:
    p = resolve(image_path)
    if p is None:
        return None
    key = (str(p), p.stat().st_mtime, size)
    if key in _cache:
        return _cache[key]
    try:
        with Image.open(p) as im:
            im = im.convert("RGBA")
            im.thumbnail(size, Image.Resampling.LANCZOS)
            canvas = Image.new("RGBA", size, (255, 255, 255, 0))
            canvas.paste(im, ((size[0] - im.width) // 2, (size[1] - im.height) // 2), im)
            photo = ImageTk.PhotoImage(canvas)
    except Exception:
        log.warning("cannot load image %s", p, exc_info=True)
        return None
    _cache[key] = photo
    return photo


def placeholder(seed: str, size: tuple[int, int] = C.PRODUCT_THUMB_SIZE) -> ImageTk.PhotoImage:
    color = PASTELS[sum(map(ord, seed)) % len(PASTELS)]
    key = (color, size)
    if key not in _placeholders:
        im = Image.new("RGBA", size, (0, 0, 0, 0))
        draw = ImageDraw.Draw(im)
        draw.rounded_rectangle((4, 4, size[0] - 4, size[1] - 4), radius=16, fill=color)
        # แก้วกาแฟแบบง่าย
        w, h = size
        draw.rounded_rectangle((w * .30, h * .35, w * .62, h * .72), radius=6, fill="#ffffff")
        draw.arc((w * .55, h * .42, w * .74, h * .62), 270, 90, fill="#ffffff", width=4)
        _placeholders[key] = ImageTk.PhotoImage(im)
    return _placeholders[key]


def import_image(src: str) -> str:
    """คัดลอกรูปที่เลือกเข้ามาเก็บใน images/products แล้วคืน path สัมพัทธ์"""
    C.PRODUCT_IMAGE_DIR.mkdir(parents=True, exist_ok=True)
    src_path = Path(src)
    with Image.open(src_path) as im:  # ตรวจว่าเป็นรูปจริง + ย่อให้เล็กลง
        im = im.convert("RGBA")
        im.thumbnail((400, 400), Image.Resampling.LANCZOS)
        dest = C.PRODUCT_IMAGE_DIR / f"{uuid.uuid4().hex[:12]}.png"
        im.save(dest, "PNG")
    try:
        return str(dest.relative_to(C.APP_DIR))
    except ValueError:
        return str(dest)


def copy_file(src: Path, dest: Path) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(src, dest)
