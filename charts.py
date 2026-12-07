"""轻量统计图表：用 Pillow 画横向条形图，随推送一并发出。

best-effort 设计：未安装 Pillow 或找不到中文字体时自动降级（返回 None / 用英文标签），
绝不影响正常推送。
"""
from __future__ import annotations

import logging
import struct

log = logging.getLogger("charts")

# 常见中文字体位置（Linux 服务器 / 桌面机），按顺序探测
_CJK_FONTS = [
    "/usr/share/fonts/truetype/noto/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/noto-cjk/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/truetype/wqy/wqy-microhei.ttc",
    "/usr/share/fonts/wqy-microhei/wqy-microhei.ttc",
    "/usr/share/fonts/truetype/droid/DroidSansFallbackFull.ttf",
    "C:/Windows/Fonts/msyh.ttc",
    "/System/Library/Fonts/PingFang.ttc",
]


def _load_font(size: int = 16):
    try:
        from PIL import ImageFont
    except ImportError:
        return None
    for path in _CJK_FONTS:
        try:
            return ImageFont.truetype(path, size)
        except OSError:
            continue
    try:
        return ImageFont.load_default(size=size)
    except TypeError:
        return ImageFont.load_default()


def has_support() -> bool:
    """当前环境能否画图（未安装 Pillow 则为 False）。"""
    try:
        import PIL  # noqa: F401
        return True
    except ImportError:
        return False


def render_bar_chart(title: str, rows: list[tuple[str, int]], *, color="#2563eb") -> bytes | None:
    """画横向条形图，返回 PNG bytes；无法绘制时返回 None。

    rows: [(标签, 数量)]。标签可用中文（有 CJK 字体时）或英文。
    """
    if not has_support() or not rows:
        return None
    try:
        from PIL import Image, ImageDraw

        font = _load_font(16)
        title_font = _load_font(20)
        label_w = 150  # 标签区宽度
        bar_max = 320
        row_h = 34
        pad = 20
        title_h = 44

        max_val = max((v for _, v in rows), default=1) or 1

        # 解析颜色
        r = int(color[1:3], 16); g = int(color[3:5], 16); b = int(color[5:7], 16)

        width = pad + label_w + bar_max + 50
        height = title_h + pad + row_h * len(rows) + pad
        img = Image.new("RGB", (width, height), "#ffffff")
        draw = ImageDraw.Draw(img)

        draw.text((pad, 10), title, fill="#111111", font=title_font)

        y = title_h + pad
        for label, val in rows:
            draw.text((pad, y + 6), str(label)[:10], fill="#333333", font=font)
            bar_w = int(bar_max * val / max_val) if val > 0 else 0
            if bar_w > 0:
                draw.rectangle([pad + label_w, y + 4, pad + label_w + bar_w, y + row_h - 8],
                               fill=(r, g, b))
            draw.text((pad + label_w + bar_w + 8, y + 6), str(val), fill="#111111", font=font)
            y += row_h

        import io
        buf = io.BytesIO()
        img.save(buf, format="PNG")
        return buf.getvalue()
    except Exception as exc:  # noqa: BLE001  图表失败不影响推送
        log.warning("图表生成失败：%s", exc)
        return None
