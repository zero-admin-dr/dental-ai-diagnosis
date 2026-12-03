#!/usr/bin/env python3
r"""
歯科AIラボ（@zero_admin_dr）汎用メディアビルダー

- 本編サムネイル（1280x720・make_ep2_thumbnail.py 品質継承）
- ショート動画 上部見出し PNG（1080x420・build_ep2_shorts.py 品質継承）
- ショート動画 縦型合成（1080x1920・上部 y=160〜580 / スライド y=656〜1264 / 下部字幕 MarginV=360）
- カスタム stage HTML 未配置時の自動フォールバック 1920x1080 スライド HTML 生成
"""

from __future__ import annotations

import html
import json
import math
import subprocess
import sys
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageFilter, ImageFont

from core_utils import (
    check_ffmpeg,
    probe_duration,
    split_text_to_sentences,
    srt_to_ass,
)

# ============================================================
# 共通カラーパレット & フォント（ep2 / shorts 完全継承）
# ============================================================
THUMB_WIDTH, THUMB_HEIGHT = 1280, 720
THUMB_SS = 2

BG_TOP_LEFT = (18, 22, 26)        # #12161A
BG_BOT_RIGHT = (27, 34, 42)       # #1B222A
EMERALD = (16, 185, 129)          # #10B981
EMERALD_BRIGHT = (52, 211, 153)   # #34D399
AMBER = (245, 158, 11)            # #F59E0B
AMBER_BRIGHT = (251, 191, 36)     # #FBBF24
WHITE = (255, 255, 255)
SLATE_BG = (34, 43, 54)
SLATE_BORDER = (86, 102, 122)
SLATE_TEXT = (196, 208, 222)
SLATE_MUTED = (132, 148, 168)

# ショート動画セーフゾーン仕様（build_ep2_shorts.py と完全一致）
SHORTS_WIDTH = 1080
SHORTS_HEIGHT = 1920
SHORTS_BG_HEX = "#1E2229"
SHORTS_BG_RGB = (30, 34, 41)
SHORTS_SUB_RGB = (16, 185, 129)   # #10B981
SHORTS_MAIN_RGB = (255, 255, 255) # #FFFFFF
SHORTS_HEADER_WIDTH = 1080
SHORTS_HEADER_HEIGHT = 420
SHORTS_HEADER_Y = 160             # y=160〜580
SHORTS_VIDEO_WIDTH = 1080
SHORTS_VIDEO_HEIGHT = 608
SHORTS_VIDEO_Y = 656              # y=656〜1264
SHORTS_SUBTITLE_MARGIN_V = 360
SHORTS_SUBTITLE_FONT_SIZE = 50

FONT_HEAVY_CANDIDATES = [
    r"C:\Windows\Fonts\NotoSansJP-VF.ttf",
    r"C:\Windows\Fonts\BIZ-UDGothicB.ttc",
    r"C:\Windows\Fonts\meiryob.ttc",
    r"C:\Windows\Fonts\YuGothB.ttc",
]

FONT_BOLD_CANDIDATES = [
    r"C:\Windows\Fonts\BIZ-UDGothicB.ttc",
    r"C:\Windows\Fonts\meiryob.ttc",
    r"C:\Windows\Fonts\YuGothB.ttc",
    r"C:\Windows\Fonts\msgothic.ttc",
]


def load_heavy_font(size: int, weight: int = 900) -> ImageFont.FreeTypeFont:
    for fp in FONT_HEAVY_CANDIDATES:
        if Path(fp).exists():
            try:
                font = ImageFont.truetype(fp, size=size)
                if fp.lower().endswith("-vf.ttf"):
                    try:
                        font.set_variation_by_axes([weight])
                    except Exception:
                        pass
                return font
            except OSError:
                continue
    return ImageFont.load_default()


def load_bold_font(size: int) -> ImageFont.FreeTypeFont:
    for fp in FONT_BOLD_CANDIDATES:
        if Path(fp).exists():
            try:
                return ImageFont.truetype(fp, size=size)
            except OSError:
                continue
    return ImageFont.load_default()


def fit_font(
    draw: ImageDraw.ImageDraw,
    text: str,
    max_size: int,
    max_width: int,
    min_size: int = 28,
    heavy: bool = False,
    weight: int = 900,
) -> ImageFont.FreeTypeFont:
    """指定幅に収まる最大フォントサイズを自動決定する。"""
    for sz in range(max_size, min_size - 1, -2):
        font = load_heavy_font(sz, weight=weight) if heavy else load_bold_font(sz)
        bbox = draw.textbbox((0, 0), text, font=font)
        if (bbox[2] - bbox[0]) <= max_width:
            return font
    return load_heavy_font(min_size, weight=weight) if heavy else load_bold_font(min_size)


# ============================================================
# 本編サムネイル生成（1280x720・make_ep2_thumbnail.py 汎用化）
# ============================================================
def _create_gradient_background(w: int, h: int) -> Image.Image:
    img = Image.new("RGBA", (w, h))
    px = img.load()
    for y in range(h):
        ty = y / (h - 1)
        for x in range(w):
            tx = x / (w - 1)
            t = 0.55 * tx + 0.45 * ty
            r = int(BG_TOP_LEFT[0] + (BG_BOT_RIGHT[0] - BG_TOP_LEFT[0]) * t)
            g = int(BG_TOP_LEFT[1] + (BG_BOT_RIGHT[1] - BG_TOP_LEFT[1]) * t)
            b = int(BG_TOP_LEFT[2] + (BG_BOT_RIGHT[2] - BG_TOP_LEFT[2]) * t)
            px[x, y] = (r, g, b, 255)
    return img


def _add_radial_glow(
    base: Image.Image,
    cx: int,
    cy: int,
    rx: int,
    ry: int,
    rgb: tuple[int, int, int],
    alpha: int,
    blur: int,
) -> None:
    layer = Image.new("RGBA", base.size, (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    d.ellipse((cx - rx, cy - ry, cx + rx, cy + ry), fill=(*rgb, alpha))
    layer = layer.filter(ImageFilter.GaussianBlur(blur))
    base.alpha_composite(layer)


def _draw_dashed_polyline(
    draw: ImageDraw.ImageDraw,
    points: list[tuple[float, float]],
    color: tuple[int, int, int, int],
    width: int,
    dash_len: float = 22.0,
    gap_len: float = 14.0,
) -> None:
    for (x1, y1), (x2, y2) in zip(points, points[1:]):
        dist = math.hypot(x2 - x1, y2 - y1)
        if dist <= 0:
            continue
        dx, dy = (x2 - x1) / dist, (y2 - y1) / dist
        pos = 0.0
        while pos < dist:
            end = min(pos + dash_len, dist)
            draw.line(
                [(x1 + dx * pos, y1 + dy * pos), (x1 + dx * end, y1 + dy * end)],
                fill=color,
                width=width,
            )
            pos += dash_len + gap_len


def _draw_arrow_head(
    draw: ImageDraw.ImageDraw,
    tip: tuple[float, float],
    direction: tuple[float, float],
    size: float,
    color: tuple[int, int, int, int],
) -> None:
    dx, dy = direction
    norm = math.hypot(dx, dy) or 1.0
    ux, uy = dx / norm, dy / norm
    px, py = -uy, ux
    tx, ty = tip
    base_x, base_y = tx - ux * size, ty - uy * size
    pts = [
        (tx, ty),
        (base_x + px * size * 0.58, base_y + py * size * 0.58),
        (base_x - px * size * 0.58, base_y - py * size * 0.58),
    ]
    draw.polygon(pts, fill=color)


def _draw_server_icon(draw: ImageDraw.ImageDraw, cx: int, cy: int, scale: int) -> None:
    bw = 86 * scale
    bh = 22 * scale
    gap = 10 * scale
    start_y = cy - (bh * 3 + gap * 2) // 2
    for i in range(3):
        y0 = start_y + i * (bh + gap)
        x0 = cx - bw // 2
        draw.rounded_rectangle(
            (x0, y0, x0 + bw, y0 + bh),
            radius=6 * scale,
            fill=(46, 58, 73, 255),
            outline=(122, 140, 162, 255),
            width=2 * scale,
        )
        dot_r = 3 * scale
        draw.ellipse(
            (x0 + 10 * scale, y0 + bh // 2 - dot_r, x0 + 10 * scale + dot_r * 2, y0 + bh // 2 + dot_r),
            fill=(148, 163, 184, 255),
        )
        draw.line(
            [(x0 + 26 * scale, y0 + bh // 2), (x0 + bw - 14 * scale, y0 + bh // 2)],
            fill=(108, 124, 144, 255),
            width=3 * scale,
        )


def _draw_ai_core_icon(draw: ImageDraw.ImageDraw, cx: int, cy: int, scale: int) -> None:
    outer = 42 * scale
    inner = 24 * scale
    pin_len = 14 * scale
    for offset in (-20, 0, 20):
        ox = offset * scale
        draw.line([(cx + ox, cy - outer - pin_len), (cx + ox, cy - outer)], fill=(*EMERALD_BRIGHT, 220), width=3 * scale)
        draw.line([(cx + ox, cy + outer), (cx + ox, cy + outer + pin_len)], fill=(*EMERALD_BRIGHT, 220), width=3 * scale)
        draw.line([(cx - outer - pin_len, cy + ox), (cx - outer, cy + ox)], fill=(*EMERALD_BRIGHT, 220), width=3 * scale)
        draw.line([(cx + outer, cy + ox), (cx + outer + pin_len, cy + ox)], fill=(*AMBER_BRIGHT, 220), width=3 * scale)
    draw.rounded_rectangle(
        (cx - outer, cy - outer, cx + outer, cy + outer),
        radius=12 * scale,
        fill=(14, 34, 32, 255),
        outline=(*EMERALD_BRIGHT, 255),
        width=3 * scale,
    )
    draw.rounded_rectangle(
        (cx - inner, cy - inner, cx + inner, cy + inner),
        radius=7 * scale,
        fill=(24, 52, 46, 255),
        outline=(*AMBER_BRIGHT, 255),
        width=3 * scale,
    )
    r = 8 * scale
    draw.ellipse((cx - r, cy - r, cx + r, cy + r), fill=(*EMERALD_BRIGHT, 255))


def _draw_text_with_shadow(
    base: Image.Image,
    pos: tuple[int, int],
    text: str,
    font: ImageFont.FreeTypeFont,
    fill: tuple[int, int, int],
    shadow_offset: tuple[int, int] = (0, 8),
    shadow_alpha: int = 195,
    shadow_blur: int = 14,
    stroke_width: int = 3,
    stroke_fill: tuple[int, int, int] = (10, 14, 18),
) -> tuple[int, int, int, int]:
    shadow_layer = Image.new("RGBA", base.size, (0, 0, 0, 0))
    sd = ImageDraw.Draw(shadow_layer)
    sx, sy = pos[0] + shadow_offset[0], pos[1] + shadow_offset[1]
    sd.text(
        (sx, sy),
        text,
        font=font,
        fill=(0, 0, 0, shadow_alpha),
        stroke_width=stroke_width + 2,
        stroke_fill=(0, 0, 0, shadow_alpha),
    )
    shadow_layer = shadow_layer.filter(ImageFilter.GaussianBlur(shadow_blur))
    base.alpha_composite(shadow_layer)

    text_layer = Image.new("RGBA", base.size, (0, 0, 0, 0))
    td = ImageDraw.Draw(text_layer)
    td.text(pos, text, font=font, fill=(*fill, 255), stroke_width=stroke_width, stroke_fill=(*stroke_fill, 255))
    bbox = td.textbbox(pos, text, font=font, stroke_width=stroke_width)
    base.alpha_composite(text_layer)
    return bbox


def build_thumbnail_image(thumbnail_cfg: dict[str, Any]) -> Image.Image:
    """
    episode_config.json の thumbnail 設定から 1280x720 サムネイル画像を生成する。

    対応キー:
      - sub_copy: 上段アンバーコピー（例: "買い替え不要"）
      - main_copy: 下段メインコピー（例: "裏側でAI直結"）
      - highlight_text (任意): main_copy のうちエメラルド強調する部分文字列
      - node_a_tag / node_a_title / node_a_sub (任意): 右上カード文言
      - node_b_tag / node_b_title / badge_text (任意): 右下AIカード文言
    """
    sub_copy = str(thumbnail_cfg.get("sub_copy", "")).strip()
    main_copy = str(thumbnail_cfg.get("main_copy", "")).strip()
    highlight_text = str(thumbnail_cfg.get("highlight_text", "")).strip()

    node_a_tag = str(thumbnail_cfg.get("node_a_tag", "CLINIC DATA"))
    node_a_title = str(thumbnail_cfg.get("node_a_title", "院内ルール"))
    node_a_sub = str(thumbnail_cfg.get("node_a_sub", "料金表・保証規定"))

    node_b_tag = str(thumbnail_cfg.get("node_b_tag", "AI ENGINE"))
    node_b_title = str(thumbnail_cfg.get("node_b_title", "AI CORE"))
    badge_text = str(thumbnail_cfg.get("badge_text", "標準化・自動化"))

    canvas = _create_gradient_background(THUMB_WIDTH, THUMB_HEIGHT)
    _add_radial_glow(canvas, cx=970, cy=460, rx=310, ry=250, rgb=EMERALD, alpha=68, blur=95)
    _add_radial_glow(canvas, cx=1090, cy=360, rx=220, ry=190, rgb=AMBER, alpha=38, blur=85)
    _add_radial_glow(canvas, cx=260, cy=250, rx=340, ry=240, rgb=AMBER, alpha=20, blur=100)

    ss = THUMB_SS
    w2, h2 = THUMB_WIDTH * ss, THUMB_HEIGHT * ss
    diagram_hi = Image.new("RGBA", (w2, h2), (0, 0, 0, 0))
    glow_hi = Image.new("RGBA", (w2, h2), (0, 0, 0, 0))
    dd = ImageDraw.Draw(diagram_hi)
    gd = ImageDraw.Draw(glow_hi)

    grid_step = 40 * ss
    for gx in range(520 * ss, w2, grid_step):
        alpha = 18 if gx >= 640 * ss else 9
        dd.line([(gx, 0), (gx, h2)], fill=(148, 163, 184, alpha), width=1 * ss)
    for gy in range(0, h2, grid_step):
        dd.line([(520 * ss, gy), (w2, gy)], fill=(148, 163, 184, 14), width=1 * ss)

    bg_circuit_1 = [(610 * ss, 175 * ss), (835 * ss, 175 * ss)]
    bg_circuit_2 = [(1180 * ss, 175 * ss), (1235 * ss, 175 * ss), (1235 * ss, 380 * ss)]
    _draw_dashed_polyline(dd, bg_circuit_1, (100, 116, 139, 95), width=2 * ss, dash_len=14 * ss, gap_len=12 * ss)
    _draw_dashed_polyline(dd, bg_circuit_2, (*EMERALD, 85), width=2 * ss, dash_len=14 * ss, gap_len=12 * ss)

    # Node A（右上）
    na_x0, na_y0, na_x1, na_y1 = 835 * ss, 82 * ss, 1185 * ss, 258 * ss
    gd.rounded_rectangle((na_x0, na_y0 + 10 * ss, na_x1, na_y1 + 10 * ss), radius=20 * ss, fill=(0, 0, 0, 150))
    dd.rounded_rectangle(
        (na_x0, na_y0, na_x1, na_y1),
        radius=20 * ss,
        fill=(*SLATE_BG, 242),
        outline=(*SLATE_BORDER, 255),
        width=3 * ss,
    )
    dd.rounded_rectangle(
        (na_x0 + 22 * ss, na_y0 + 18 * ss, na_x0 + 128 * ss, na_y0 + 24 * ss),
        radius=3 * ss,
        fill=(*SLATE_MUTED, 190),
    )
    _draw_server_icon(dd, cx=na_x0 + 82 * ss, cy=(na_y0 + na_y1) // 2 + 6 * ss, scale=ss)

    font_tag_2x = load_heavy_font(18 * ss, weight=700)
    font_node_2x = fit_font(dd, node_a_title, max_size=34 * ss, max_width=185 * ss, min_size=20 * ss, heavy=True, weight=800)
    font_sub_2x = fit_font(dd, node_a_sub, max_size=17 * ss, max_width=185 * ss, min_size=12 * ss, heavy=True, weight=700)

    dd.text((na_x0 + 150 * ss, na_y0 + 54 * ss), node_a_tag, font=font_tag_2x, fill=(*SLATE_MUTED, 255))
    dd.text((na_x0 + 150 * ss, na_y0 + 86 * ss), node_a_title, font=font_node_2x, fill=(*SLATE_TEXT, 255))
    dd.text((na_x0 + 150 * ss, na_y0 + 132 * ss), node_a_sub, font=font_sub_2x, fill=(148, 163, 184, 225))

    # 破線データフロー
    flow_main = [
        (1010 * ss, na_y1 + 4 * ss),
        (1010 * ss, 320 * ss),
        (965 * ss, 320 * ss),
        (965 * ss, 368 * ss),
    ]
    flow_bypass = [
        (na_x0 - 4 * ss, 200 * ss),
        (735 * ss, 200 * ss),
        (735 * ss, 470 * ss),
        (778 * ss, 470 * ss),
    ]
    _draw_dashed_polyline(gd, flow_main, (*EMERALD, 230), width=10 * ss, dash_len=20 * ss, gap_len=14 * ss)
    _draw_dashed_polyline(gd, flow_bypass, (*AMBER, 200), width=8 * ss, dash_len=18 * ss, gap_len=14 * ss)

    _draw_dashed_polyline(dd, flow_main, (*EMERALD_BRIGHT, 255), width=4 * ss, dash_len=20 * ss, gap_len=14 * ss)
    _draw_arrow_head(dd, tip=(965 * ss, 376 * ss), direction=(0, 1), size=16 * ss, color=(*EMERALD_BRIGHT, 255))

    _draw_dashed_polyline(dd, flow_bypass, (*AMBER_BRIGHT, 235), width=3 * ss, dash_len=18 * ss, gap_len=14 * ss)
    _draw_arrow_head(dd, tip=(784 * ss, 470 * ss), direction=(1, 0), size=15 * ss, color=(*AMBER_BRIGHT, 255))

    for px_c, py_c, col in [
        (1010 * ss, 290 * ss, EMERALD_BRIGHT),
        (735 * ss, 335 * ss, AMBER_BRIGHT),
        (735 * ss, 470 * ss, EMERALD_BRIGHT),
    ]:
        r_g = 11 * ss
        r_c = 6 * ss
        gd.ellipse((px_c - r_g, py_c - r_g, px_c + r_g, py_c + r_g), fill=(*col, 240))
        dd.ellipse((px_c - r_c, py_c - r_c, px_c + r_c, py_c + r_c), fill=(*col, 255))

    # Node B（右下・AI コア）
    nb_x0, nb_y0, nb_x1, nb_y1 = 790 * ss, 382 * ss, 1175 * ss, 576 * ss
    gd.rounded_rectangle(
        (nb_x0 - 4 * ss, nb_y0 - 4 * ss, nb_x1 + 4 * ss, nb_y1 + 4 * ss),
        radius=24 * ss,
        outline=(*EMERALD, 230),
        width=14 * ss,
    )
    gd.line([(nb_x1 - 120 * ss, nb_y0), (nb_x1, nb_y0), (nb_x1, nb_y0 + 80 * ss)], fill=(*AMBER, 220), width=10 * ss)

    dd.rounded_rectangle(
        (nb_x0, nb_y0, nb_x1, nb_y1),
        radius=22 * ss,
        fill=(18, 36, 36, 246),
        outline=(*EMERALD_BRIGHT, 255),
        width=4 * ss,
    )
    blen = 28 * ss
    dd.line([(nb_x1 - blen, nb_y0), (nb_x1, nb_y0), (nb_x1, nb_y0 + blen)], fill=(*AMBER_BRIGHT, 255), width=5 * ss)
    dd.line([(nb_x0, nb_y1 - blen), (nb_x0, nb_y1), (nb_x0 + blen, nb_y1)], fill=(*AMBER_BRIGHT, 255), width=5 * ss)

    _draw_ai_core_icon(dd, cx=nb_x0 + 86 * ss, cy=(nb_y0 + nb_y1) // 2, scale=ss)

    font_nb_title = fit_font(dd, node_b_title, max_size=40 * ss, max_width=200 * ss, min_size=22 * ss, heavy=True, weight=900)
    dd.text((nb_x0 + 162 * ss, nb_y0 + 38 * ss), node_b_tag, font=font_tag_2x, fill=(*EMERALD_BRIGHT, 255))
    dd.text((nb_x0 + 162 * ss, nb_y0 + 68 * ss), node_b_title, font=font_nb_title, fill=(*WHITE, 255))

    pill_x0, pill_y0, pill_x1, pill_y1 = nb_x0 + 162 * ss, nb_y0 + 128 * ss, nb_x0 + 344 * ss, nb_y0 + 164 * ss
    dd.rounded_rectangle(
        (pill_x0, pill_y0, pill_x1, pill_y1),
        radius=10 * ss,
        fill=(*AMBER, 42),
        outline=(*AMBER_BRIGHT, 230),
        width=2 * ss,
    )
    font_pill = fit_font(dd, badge_text, max_size=19 * ss, max_width=155 * ss, min_size=13 * ss, heavy=True, weight=800)
    dd.text((pill_x0 + 14 * ss, pill_y0 + 7 * ss), badge_text, font=font_pill, fill=(*AMBER_BRIGHT, 255))

    glow_hi = glow_hi.filter(ImageFilter.GaussianBlur(18 * ss))
    canvas.alpha_composite(glow_hi.resize((THUMB_WIDTH, THUMB_HEIGHT), Image.Resampling.LANCZOS))
    canvas.alpha_composite(diagram_hi.resize((THUMB_WIDTH, THUMB_HEIGHT), Image.Resampling.LANCZOS))

    # 左側ダークスクリム
    scrim = Image.new("RGBA", (THUMB_WIDTH, THUMB_HEIGHT), (0, 0, 0, 0))
    scrim_px = scrim.load()
    for x in range(740):
        t = max(0.0, 1.0 - x / 740.0)
        a = int(115 * (t ** 1.4))
        for y in range(THUMB_HEIGHT):
            scrim_px[x, y] = (10, 13, 17, a)
    canvas.alpha_composite(scrim)

    # 左上デュアルアクセントライン
    accent_layer = Image.new("RGBA", (THUMB_WIDTH, THUMB_HEIGHT), (0, 0, 0, 0))
    ad = ImageDraw.Draw(accent_layer)
    ad.rounded_rectangle((62, 148, 172, 156), radius=4, fill=(*AMBER_BRIGHT, 255))
    ad.rounded_rectangle((184, 148, 256, 156), radius=4, fill=(*EMERALD_BRIGHT, 255))
    canvas.alpha_composite(accent_layer)

    measure_draw = ImageDraw.Draw(Image.new("RGBA", (10, 10)))

    # 上段サブコピー（アンバー・最大78px自動調整）
    font_top = fit_font(measure_draw, sub_copy, max_size=78, max_width=650, min_size=40, heavy=True, weight=900)
    _draw_text_with_shadow(
        canvas,
        pos=(58, 186),
        text=sub_copy,
        font=font_top,
        fill=AMBER_BRIGHT,
        shadow_offset=(0, 8),
        shadow_alpha=205,
        shadow_blur=14,
        stroke_width=4,
        stroke_fill=(16, 12, 6),
    )

    # 下段メインコピー（白＋任意エメラルド強調・最大108px自動調整）
    font_bot = fit_font(measure_draw, main_copy, max_size=108, max_width=690, min_size=48, heavy=True, weight=900)
    bot_x, bot_y = 54, 314

    if highlight_text and highlight_text in main_copy:
        before, after = main_copy.split(highlight_text, 1)
        cur_x = bot_x
        if before:
            _draw_text_with_shadow(
                canvas,
                pos=(cur_x, bot_y),
                text=before,
                font=font_bot,
                fill=WHITE,
                shadow_offset=(0, 10),
                shadow_alpha=215,
                shadow_blur=16,
                stroke_width=5,
                stroke_fill=(10, 14, 18),
            )
            cur_x += int(round(font_bot.getlength(before))) + 4

        hl_w = int(round(font_bot.getlength(highlight_text)))
        _add_radial_glow(canvas, cx=cur_x + hl_w // 2, cy=bot_y + 66, rx=max(120, hl_w // 2 + 40), ry=72, rgb=EMERALD, alpha=52, blur=42)
        hl_bbox = _draw_text_with_shadow(
            canvas,
            pos=(cur_x, bot_y),
            text=highlight_text,
            font=font_bot,
            fill=EMERALD_BRIGHT,
            shadow_offset=(0, 10),
            shadow_alpha=220,
            shadow_blur=16,
            stroke_width=5,
            stroke_fill=(6, 22, 18),
        )
        cur_x += hl_w + 4

        ul_layer = Image.new("RGBA", (THUMB_WIDTH, THUMB_HEIGHT), (0, 0, 0, 0))
        ud = ImageDraw.Draw(ul_layer)
        ul_y = hl_bbox[3] + 18
        ud.rounded_rectangle((hl_bbox[0] + 4, ul_y, hl_bbox[2] - 4, ul_y + 8), radius=4, fill=(*EMERALD_BRIGHT, 235))
        canvas.alpha_composite(ul_layer)

        if after:
            _draw_text_with_shadow(
                canvas,
                pos=(cur_x, bot_y),
                text=after,
                font=font_bot,
                fill=WHITE,
                shadow_offset=(0, 10),
                shadow_alpha=215,
                shadow_blur=16,
                stroke_width=5,
                stroke_fill=(10, 14, 18),
            )
    else:
        bbox = _draw_text_with_shadow(
            canvas,
            pos=(bot_x, bot_y),
            text=main_copy,
            font=font_bot,
            fill=WHITE,
            shadow_offset=(0, 10),
            shadow_alpha=215,
            shadow_blur=16,
            stroke_width=5,
            stroke_fill=(10, 14, 18),
        )
        ul_layer = Image.new("RGBA", (THUMB_WIDTH, THUMB_HEIGHT), (0, 0, 0, 0))
        ud = ImageDraw.Draw(ul_layer)
        ul_y = bbox[3] + 18
        ud.rounded_rectangle((bbox[0] + 4, ul_y, bbox[2] - 4, ul_y + 8), radius=4, fill=(*EMERALD_BRIGHT, 235))
        canvas.alpha_composite(ul_layer)

    return canvas.convert("RGB")


# ============================================================
# ショート動画 上部見出し PNG & 縦型動画合成（build_ep2_shorts.py 継承）
# ============================================================
def create_shorts_header_png(out_path: Path, hook_line1: str, hook_line2: str) -> None:
    """
    1080x420 の上部見出し PNG を生成する（y=160〜580 配置用）。
    build_ep2_shorts.py の配色・タイポグラフィ・アクセントラインを完全継承。
    """
    width, height = SHORTS_HEADER_WIDTH, SHORTS_HEADER_HEIGHT
    max_text_w = width - 80
    img = Image.new("RGB", (width, height), SHORTS_BG_RGB)
    draw = ImageDraw.Draw(img)

    font_sub = fit_font(draw, hook_line1, max_size=42, max_width=max_text_w, heavy=False)
    font_main = fit_font(draw, hook_line2, max_size=78, max_width=max_text_w, heavy=False)

    sub_bbox = draw.textbbox((0, 0), hook_line1, font=font_sub)
    sub_w = sub_bbox[2] - sub_bbox[0]
    sub_h = sub_bbox[3] - sub_bbox[1]

    main_bbox = draw.textbbox((0, 0), hook_line2, font=font_main)
    main_w = main_bbox[2] - main_bbox[0]
    main_h = main_bbox[3] - main_bbox[1]

    gap = 38
    bar_gap = 34
    bar_h = 6
    total_h = sub_h + gap + main_h + bar_gap + bar_h
    top_y = (height - total_h) / 2

    sub_x = (width - sub_w) / 2 - sub_bbox[0]
    sub_y = top_y - sub_bbox[1]
    draw.text((sub_x, sub_y), hook_line1, font=font_sub, fill=SHORTS_SUB_RGB)

    main_x = (width - main_w) / 2 - main_bbox[0]
    main_y = top_y + sub_h + gap - main_bbox[1]
    draw.text((main_x, main_y), hook_line2, font=font_main, fill=SHORTS_MAIN_RGB)

    bar_w = 220
    bar_x0 = (width - bar_w) / 2
    bar_y0 = top_y + sub_h + gap + main_h + bar_gap
    draw.rounded_rectangle(
        (bar_x0, bar_y0, bar_x0 + bar_w, bar_y0 + bar_h),
        radius=3,
        fill=SHORTS_SUB_RGB,
    )

    img.save(out_path, format="PNG", optimize=True)


def _wrap_short_subtitle_line(sentence: str, max_chars_per_line: int = 16) -> str:
    """1文が長い場合、縦型ショート画面で読みやすい2行に自然な位置で折り返す。"""
    if "\n" in sentence or len(sentence) <= max_chars_per_line:
        return sentence
    mid = len(sentence) // 2
    # 読点・助詞付近で自然に折り返す
    best_idx = -1
    for sep in ("、", "，", "は", "が", "を", "に", "で", "と", "の"):
        candidates = [i + 1 for i, ch in enumerate(sentence) if ch == sep and 4 <= i <= len(sentence) - 4]
        if candidates:
            cand = min(candidates, key=lambda idx: abs(idx - mid))
            if abs(cand - mid) <= 6:
                best_idx = cand
                break
    if best_idx == -1:
        best_idx = mid
    return sentence[:best_idx] + "\n" + sentence[best_idx:]


def normalize_short_lines(narration_text: str | list[str]) -> list[str]:
    """
    shorts[].narration_text を読み上げ＆字幕用の行配列に正規化する。
    リスト指定の場合はそのまま使用し、文字列の場合は文分割＋読みやすい折り返しを適用する。
    """
    if isinstance(narration_text, list):
        return [str(x).strip() for x in narration_text if str(x).strip()]
    sentences = split_text_to_sentences(str(narration_text))
    return [_wrap_short_subtitle_line(s) for s in sentences]


def render_short_vertical_video(
    short_id: str,
    source_video: Path,
    source_time_range: tuple[float, float],
    line_durations: list[float],
    total_audio_sec: float,
    staged_header_png: Path,
    staged_wav: Path,
    staged_srt: Path,
    staged_mp4: Path,
    staging_dir: Path,
    scene_cues: list[tuple[int, int, float]] | None = None,
    keep_staging: bool = False,
) -> float:
    """
    1080x1920 縦型ショート動画をステージングディレクトリへ合成する。
    セーフゾーン仕様:
      - キャンバス: 1080x1920 (#1E2229, 30fps)
      - 上部見出しPNG: 1080x420 @ y=160 (y=160〜580)
      - スライド映像領域: 1080x608 @ y=656 (y=656〜1264)
      - 下部字幕ASS: Meiryo 50px, MarginV=360
    """
    ffmpeg_path = check_ffmpeg()
    if not source_video.exists():
        raise FileNotFoundError(f"本編ソース映像が見つかりません: {source_video}")

    if staged_mp4.exists():
        staged_mp4.unlink()

    temp_ass = staging_dir / f"_{short_id}_render.ass"
    srt_to_ass(
        staged_srt,
        temp_ass,
        margin_v=SHORTS_SUBTITLE_MARGIN_V,
        font_size=SHORTS_SUBTITLE_FONT_SIZE,
        play_res_x=SHORTS_WIDTH,
        play_res_y=SHORTS_HEIGHT,
    )

    video_pad_sec = total_audio_sec + 0.15
    src_total_dur = probe_duration(source_video)

    # 映像切り出しセグメント算出
    segments: list[tuple[float, float]] = []
    if scene_cues:
        for idx, (start_i, end_i, src_start) in enumerate(scene_cues):
            seg_dur = sum(line_durations[start_i:end_i])
            if idx == len(scene_cues) - 1:
                seg_dur += 0.25
            clamped_start = min(max(0.0, src_start), max(0.0, src_total_dur - 1.0))
            segments.append((clamped_start, max(0.5, seg_dur)))
    else:
        range_start, range_end = source_time_range
        clamped_start = min(max(0.0, range_start), max(0.0, src_total_dur - 1.0))
        available = max(0.5, min(range_end, src_total_dur) - clamped_start)
        needed = total_audio_sec + 0.25
        # 指定区間が音声尺より短い場合は自然に区間リピートしてフレーム欠損を防ぐ
        remaining = needed
        while remaining > 0.01:
            chunk = min(available, remaining)
            segments.append((clamped_start, chunk))
            remaining -= chunk

    cmd: list[str] = [
        ffmpeg_path, "-y",
        "-f", "lavfi", "-i", f"color=c={SHORTS_BG_HEX}:s={SHORTS_WIDTH}x{SHORTS_HEIGHT}:r=30:d={video_pad_sec:.3f}",
        "-i", str(staged_header_png),
        "-i", str(staged_wav),
    ]
    for src_start, seg_dur in segments:
        cmd.extend(["-ss", f"{src_start:.3f}", "-t", f"{seg_dur:.3f}", "-i", str(source_video)])

    filter_parts: list[str] = []
    concat_labels: list[str] = []
    for k in range(len(segments)):
        in_idx = 3 + k
        lbl = f"s{k}"
        filter_parts.append(
            f"[{in_idx}:v]fps=30,scale={SHORTS_VIDEO_WIDTH}:{SHORTS_VIDEO_HEIGHT}:flags=lanczos,setsar=1,setpts=PTS-STARTPTS[{lbl}]"
        )
        concat_labels.append(f"[{lbl}]")

    if len(segments) == 1:
        filter_parts.append(f"{concat_labels[0]}copy[vid]")
    else:
        filter_parts.append(f"{''.join(concat_labels)}concat=n={len(segments)}:v=1:a=0[vid]")

    filter_parts.append(f"[0:v][1:v]overlay=0:{SHORTS_HEADER_Y}[bg1]")
    filter_parts.append(f"[bg1][vid]overlay=0:{SHORTS_VIDEO_Y}[bg2]")
    filter_parts.append(f"[bg2]ass={temp_ass.name}[vout]")
    filter_complex = ";".join(filter_parts)

    cmd.extend([
        "-filter_complex", filter_complex,
        "-map", "[vout]",
        "-map", "2:a:0",
        "-c:v", "libx264",
        "-preset", "fast",
        "-crf", "18",
        "-pix_fmt", "yuv420p",
        "-c:a", "aac",
        "-b:a", "192k",
        "-movflags", "+faststart",
        "-shortest",
        str(staged_mp4),
    ])

    try:
        subprocess.run(
            cmd,
            cwd=str(staging_dir),
            check=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            text=True,
        )
    except subprocess.CalledProcessError as exc:
        print(exc.stderr, file=sys.stderr)
        raise
    finally:
        if (not keep_staging) and temp_ass.exists():
            temp_ass.unlink()

    return probe_duration(staged_mp4)


# ============================================================
# 自動フォールバック 1920x1080 ステージ HTML 生成
# ============================================================
def generate_fallback_stage_html(
    config: dict[str, Any],
    chapters_timing: list[dict[str, Any]],
    out_html_path: Path,
) -> Path:
    """
    エピソードフォルダにカスタム stage_{episode_id}.html が無い場合に使用する、
    歯科AIラボ標準デザインの 1920x1080 タイムライン連動ステージ HTML を生成する。
    """
    ep_id = html.escape(str(config.get("episode_id", "ep")))
    ep_title = html.escape(str(config.get("title", "歯科AIラボ")))
    slides_payload = []

    if chapters_timing:
        for ch in chapters_timing:
            slides_payload.append({
                "chapter_id": ch.get("chapter_id", ""),
                "chapter_title": ch.get("chapter_title", ""),
                "start": float(ch.get("start_sec", 0.0)),
                "end": float(ch.get("end_sec", 0.0)),
                "points": ch.get("points", []),
                "summary": ch.get("summary", ""),
            })
    else:
        segs = config.get("narration_segments", [])
        step_sec = 20.0
        for idx, seg in enumerate(segs):
            if isinstance(seg, dict):
                ch_id = str(seg.get("chapter_id") or f"ch{idx + 1:02d}")
                ch_title = str(seg.get("chapter_title") or f"チャプター {idx + 1}")
                summary = str(seg.get("slide_summary") or seg.get("text", ""))[:140]
                points = seg.get("slide_points", [])
            else:
                ch_id = f"ch{idx + 1:02d}"
                ch_title = f"チャプター {idx + 1}"
                summary = str(seg)[:140]
                points = []
            slides_payload.append({
                "chapter_id": ch_id,
                "chapter_title": ch_title,
                "start": idx * step_sec,
                "end": (idx + 1) * step_sec,
                "points": points,
                "summary": summary,
            })

    slides_json = json.dumps(slides_payload, ensure_ascii=False)
    html_text = f"""<!DOCTYPE html>
<html lang="ja">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=1920, initial-scale=1.0">
<title>歯科AIラボ {ep_id} Stage</title>
<style>
  :root {{
    --bg: #11161f;
    --panel: #1a2230;
    --card: #212b3c;
    --border: #334155;
    --text: #f8fafc;
    --muted: #94a3b8;
    --emerald: #10b981;
    --amber: #f59e0b;
  }}
  * {{ box-sizing: border-box; margin: 0; padding: 0; }}
  html, body {{
    width: 1920px; height: 1080px; overflow: hidden;
    background: radial-gradient(circle at 80% 15%, rgba(16,185,129,0.12), transparent 45%),
                radial-gradient(circle at 15% 80%, rgba(245,158,11,0.10), transparent 45%),
                var(--bg);
    color: var(--text);
    font-family: "BIZ UDPGothic", "Meiryo", "Yu Gothic UI", sans-serif;
  }}
  .app {{ width: 1920px; height: 1080px; display: flex; flex-direction: column; }}
  .topbar {{
    height: 76px; padding: 0 48px; background: rgba(15, 23, 36, 0.92);
    border-bottom: 1px solid var(--border);
    display: flex; align-items: center; justify-content: space-between;
  }}
  .brand {{ display: flex; align-items: center; gap: 16px; }}
  .dot {{ width: 14px; height: 14px; border-radius: 50%; background: var(--emerald); box-shadow: 0 0 14px var(--emerald); }}
  .brand-name {{ font-size: 22px; font-weight: 700; }}
  .badge {{ font-size: 16px; color: var(--emerald); background: rgba(16,185,129,0.14); padding: 6px 14px; border-radius: 999px; font-weight: 700; }}
  .timer {{ font-size: 18px; color: var(--muted); font-variant-numeric: tabular-nums; }}
  .main {{ flex: 1; padding: 72px 96px 120px; display: flex; flex-direction: column; justify-content: center; gap: 36px; }}
  .kicker {{ font-size: 24px; font-weight: 700; color: var(--amber); letter-spacing: 0.08em; text-transform: uppercase; }}
  .title {{ font-size: 62px; font-weight: 800; line-height: 1.25; }}
  .card {{
    background: rgba(26, 34, 48, 0.92); border: 1px solid var(--border); border-left: 6px solid var(--emerald);
    border-radius: 20px; padding: 40px 48px; font-size: 32px; line-height: 1.65; color: #e2e8f0;
  }}
  .points {{ list-style: none; display: flex; flex-direction: column; gap: 20px; margin-top: 8px; }}
  .points li::before {{ content: "▸ "; color: var(--emerald); font-weight: 800; }}
  .progress-wrap {{ height: 8px; background: #1e293b; width: 100%; }}
  .progress-bar {{ height: 100%; width: 0%; background: linear-gradient(90deg, var(--emerald), var(--amber)); transition: width 0.1s linear; }}
</style>
</head>
<body>
<div class="app">
  <div class="topbar">
    <div class="brand">
      <div class="dot"></div>
      <div class="brand-name">歯科AIラボ（@zero_admin_dr）</div>
      <div class="badge">{ep_id.upper()}</div>
    </div>
    <div class="timer" id="timer">00:00</div>
  </div>
  <div class="main">
    <div class="kicker" id="kicker">{ep_title}</div>
    <div class="title" id="slideTitle">{ep_title}</div>
    <div class="card" id="slideBody"></div>
  </div>
  <div class="progress-wrap"><div class="progress-bar" id="progressBar"></div></div>
</div>
<script>
  const SLIDES = {slides_json};
  const TOTAL_SEC = SLIDES.length ? Math.max(1, SLIDES[SLIDES.length - 1].end) : 60;

  function renderAt(sec) {{
    let active = SLIDES[0] || {{ chapter_id: "", chapter_title: "", summary: "", points: [] }};
    for (let i = 0; i < SLIDES.length; i++) {{
      if (sec >= SLIDES[i].start) active = SLIDES[i];
    }}
    document.getElementById("kicker").textContent = (active.chapter_id || "").toUpperCase();
    document.getElementById("slideTitle").textContent = active.chapter_title || "";
    const body = document.getElementById("slideBody");
    if (active.points && active.points.length) {{
      body.innerHTML = "<ul class='points'>" + active.points.map(p => "<li>" + p + "</li>").join("") + "</ul>";
    }} else {{
      body.textContent = active.summary || "";
    }}
    const mm = String(Math.floor(sec / 60)).padStart(2, "0");
    const ss = String(Math.floor(sec % 60)).padStart(2, "0");
    document.getElementById("timer").textContent = mm + ":" + ss;
    const pct = Math.min(100, Math.max(0, (sec / TOTAL_SEC) * 100));
    document.getElementById("progressBar").style.width = pct.toFixed(2) + "%";
  }}

  const params = new URLSearchParams(window.location.search);
  if (params.has("preview")) {{
    renderAt(parseFloat(params.get("preview")) || 0);
  }} else {{
    let lastSig = null;
    let t0 = null;
    renderAt(0);
    setInterval(async () => {{
      try {{
        const res = await fetch("start_signal.txt?t=" + Date.now(), {{ cache: "no-store" }});
        if (res.ok) {{
          const txt = (await res.text()).trim();
          if (txt === "WAIT") {{
            lastSig = "WAIT"; t0 = null; renderAt(0);
          }} else if (txt && txt !== lastSig) {{
            lastSig = txt; t0 = performance.now();
          }}
        }}
      }} catch (err) {{}}
    }}, 100);
    setInterval(() => {{
      if (t0 !== null) renderAt((performance.now() - t0) / 1000.0);
    }}, 100);
  }}
</script>
</body>
</html>
"""
    out_html_path.write_text(html_text, encoding="utf-8")
    return out_html_path
