"""生成 PWA 图标（提交进仓库的是产物，这个脚本用于重生成）。

设计：深底 + 三根等高线（"波形"），与界面的 `--c-accent` 同色。
maskable 版把图形收在中心 80% 安全区内，避免被系统裁掉。
"""

from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw

BG = (10, 10, 11, 255)  # --c-bg
ACCENT = (59, 130, 246, 255)  # --c-accent
PUBLIC = Path(__file__).resolve().parents[1] / "web" / "public"

#: 三根柱子的 (相对宽度中心偏移, 高度占比, 圆角半径占比)
BARS = ((-0.16, 0.34), (0.0, 0.56), (0.16, 0.44))


def render(size: int, *, scale: float = 1.0, transparent_bg: bool = False) -> Image.Image:
    """`scale` 控制图形占画布的比例：maskable 用 0.72 留安全区。"""
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0) if transparent_bg else BG)
    draw = ImageDraw.Draw(img)
    bar_width = size * 0.11 * scale
    radius = bar_width / 2
    for offset, height in BARS:
        cx = size / 2 + offset * size * scale
        h = size * height * scale
        draw.rounded_rectangle(
            (cx - bar_width / 2, size / 2 - h / 2, cx + bar_width / 2, size / 2 + h / 2),
            radius=radius,
            fill=ACCENT,
        )
    return img


def main() -> None:
    PUBLIC.mkdir(parents=True, exist_ok=True)
    render(192).save(PUBLIC / "icon-192.png")
    render(512).save(PUBLIC / "icon-512.png")
    # maskable：图形缩小到 72%，整块深底保留（系统会自己裁形状）
    render(512, scale=0.72).save(PUBLIC / "icon-maskable-512.png")
    render(180).save(PUBLIC / "apple-touch-icon.png")
    print("icons written to", PUBLIC)


if __name__ == "__main__":
    main()
