#!/usr/bin/env python3
r"""
歯科AIラボ（@zero_admin_dr）第2回本編動画 サムネイル生成スクリプト

仕様:
  - 解像度: 1280x720 (16:9)
  - 配色  : ダークグレー〜チャコール基調 (#12161A 〜 #1B222A)
            + エメラルドグリーン (#10B981 / #34D399) + アンバー (#F59E0B / #FBBF24)
  - 文字  : タイトル案Aと重複する語句を使わず、メインテキストは
            上段「買い替え不要」（アンバー・約78px極太ゴシック）
            下段「裏側でAI直結」（白＋エメラルド強調・約108px極太ゴシック）に限定
  - 安全出力: %USERPROFILE%\Downloads\ep2_staging\ep2_thumbnail.png に書き出し後、
              shutil.move で C:\zero_admin_dr\ep2\output\ep2_thumbnail.png へ移動
"""

from __future__ import annotations

import math
import os
import shutil
from pathlib import Path
from PIL import Image, ImageDraw, ImageFilter, ImageFont


BASE_DIR = Path(__file__).resolve().parent
OUTPUT_DIR = BASE_DIR / "output"
STAGING_DIR = Path(os.environ.get("USERPROFILE", str(Path.home()))) / "Downloads" / "ep2_staging"
OUTPUT_NAME = "ep2_thumbnail.png"

WIDTH, HEIGHT = 1280, 720
SS = 2  # 2x supersampling for crisp antialiased vector graphics

# Color palette
BG_TOP_LEFT = (18, 22, 26)      # #12161A
BG_BOT_RIGHT = (27, 34, 42)     # #1B222A

EMERALD = (16, 185, 129)        # #10B981
EMERALD_BRIGHT = (52, 211, 153) # #34D399
AMBER = (245, 158, 11)          # #F59E0B
AMBER_BRIGHT = (251, 191, 36)   # #FBBF24
WHITE = (255, 255, 255)
SLATE_BG = (34, 43, 54)
SLATE_BORDER = (86, 102, 122)
SLATE_TEXT = (196, 208, 222)
SLATE_MUTED = (132, 148, 168)

FONT_CANDIDATES = [
    r"C:\Windows\Fonts\NotoSansJP-VF.ttf",
    r"C:\Windows\Fonts\BIZ-UDGothicB.ttc",
    r"C:\Windows\Fonts\meiryob.ttc",
    r"C:\Windows\Fonts\YuGothB.ttc",
]


def load_heavy_font(size: int, weight: int = 900) -> ImageFont.FreeTypeFont:
    for fp in FONT_CANDIDATES:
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


def create_gradient_background(w: int, h: int) -> Image.Image:
    """#12161A -> #1B222A の滑らかな対角グラデーション背景を生成"""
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


def add_radial_glow(base: Image.Image, cx: int, cy: int, rx: int, ry: int, rgb: tuple[int, int, int], alpha: int, blur: int) -> None:
    layer = Image.new("RGBA", base.size, (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    d.ellipse((cx - rx, cy - ry, cx + rx, cy + ry), fill=(*rgb, alpha))
    layer = layer.filter(ImageFilter.GaussianBlur(blur))
    base.alpha_composite(layer)


def draw_dashed_polyline(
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


def draw_arrow_head(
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


def draw_server_icon(draw: ImageDraw.ImageDraw, cx: int, cy: int, scale: int) -> None:
    """既存システム（受け皿）を表すシンプルなデータベース／サーバーアイコン"""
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
        # ステータスLEDドット & 横ライン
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


def draw_ai_core_icon(draw: ImageDraw.ImageDraw, cx: int, cy: int, scale: int) -> None:
    """AIコアを表す幾何学プロセッサ＋ニューラルノードアイコン"""
    outer = 42 * scale
    inner = 24 * scale
    pin_len = 14 * scale

    # 周囲の回路ピン
    for offset in (-20, 0, 20):
        ox = offset * scale
        # 上下
        draw.line([(cx + ox, cy - outer - pin_len), (cx + ox, cy - outer)], fill=(*EMERALD_BRIGHT, 220), width=3 * scale)
        draw.line([(cx + ox, cy + outer), (cx + ox, cy + outer + pin_len)], fill=(*EMERALD_BRIGHT, 220), width=3 * scale)
        # 左右
        draw.line([(cx - outer - pin_len, cy + ox), (cx - outer, cy + ox)], fill=(*EMERALD_BRIGHT, 220), width=3 * scale)
        draw.line([(cx + outer, cy + ox), (cx + outer + pin_len, cy + ox)], fill=(*AMBER_BRIGHT, 220), width=3 * scale)

    # 外枠チップ
    draw.rounded_rectangle(
        (cx - outer, cy - outer, cx + outer, cy + outer),
        radius=12 * scale,
        fill=(14, 34, 32, 255),
        outline=(*EMERALD_BRIGHT, 255),
        width=3 * scale,
    )

    # 内側コア（アンバー強調）
    draw.rounded_rectangle(
        (cx - inner, cy - inner, cx + inner, cy + inner),
        radius=7 * scale,
        fill=(24, 52, 46, 255),
        outline=(*AMBER_BRIGHT, 255),
        width=3 * scale,
    )

    # 中心発光ノード
    r = 8 * scale
    draw.ellipse((cx - r, cy - r, cx + r, cy + r), fill=(*EMERALD_BRIGHT, 255))


def draw_text_with_shadow(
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
    """半透明ダークシャドウ＋輪郭付きで高視認性テキストを描画し bbox を返す"""
    shadow_layer = Image.new("RGBA", base.size, (0, 0, 0, 0))
    sd = ImageDraw.Draw(shadow_layer)
    sx, sy = pos[0] + shadow_offset[0], pos[1] + shadow_offset[1]
    sd.text((sx, sy), text, font=font, fill=(0, 0, 0, shadow_alpha), stroke_width=stroke_width + 2, stroke_fill=(0, 0, 0, shadow_alpha))
    shadow_layer = shadow_layer.filter(ImageFilter.GaussianBlur(shadow_blur))
    base.alpha_composite(shadow_layer)

    text_layer = Image.new("RGBA", base.size, (0, 0, 0, 0))
    td = ImageDraw.Draw(text_layer)
    td.text(pos, text, font=font, fill=(*fill, 255), stroke_width=stroke_width, stroke_fill=(*stroke_fill, 255))
    bbox = td.textbbox(pos, text, font=font, stroke_width=stroke_width)
    base.alpha_composite(text_layer)
    return bbox


def build_thumbnail() -> Image.Image:
    # 1. ダークグレー〜チャコール背景＋アンビエントグロー
    canvas = create_gradient_background(WIDTH, HEIGHT)

    # 右側AIノード周りのエメラルド＆アンバーの落ち着いたグロー
    add_radial_glow(canvas, cx=970, cy=460, rx=310, ry=250, rgb=EMERALD, alpha=68, blur=95)
    add_radial_glow(canvas, cx=1090, cy=360, rx=220, ry=190, rgb=AMBER, alpha=38, blur=85)
    add_radial_glow(canvas, cx=260, cy=250, rx=340, ry=240, rgb=AMBER, alpha=20, blur=100)

    # 2. 右側〜中央右（約55%面積）の背景グリッド＆ノード図解を 2x スーパーサンプリング描画
    W2, H2 = WIDTH * SS, HEIGHT * SS
    diagram_hi = Image.new("RGBA", (W2, H2), (0, 0, 0, 0))
    glow_hi = Image.new("RGBA", (W2, H2), (0, 0, 0, 0))
    dd = ImageDraw.Draw(diagram_hi)
    gd = ImageDraw.Draw(glow_hi)

    # 背景テックグリッド（右側55%中心にうっすら配置）
    grid_step = 40 * SS
    for gx in range(520 * SS, W2, grid_step):
        alpha = 18 if gx >= 640 * SS else 9
        dd.line([(gx, 0), (gx, H2)], fill=(148, 163, 184, alpha), width=1 * SS)
    for gy in range(0, H2, grid_step):
        dd.line([(520 * SS, gy), (W2, gy)], fill=(148, 163, 184, 14), width=1 * SS)

    # 背景の控えめな回路装飾ライン（中央右〜右上、右下セーフゾーンは空ける）
    bg_circuit_1 = [(610 * SS, 175 * SS), (835 * SS, 175 * SS)]
    bg_circuit_2 = [(1180 * SS, 175 * SS), (1235 * SS, 175 * SS), (1235 * SS, 380 * SS)]
    draw_dashed_polyline(dd, bg_circuit_1, (100, 116, 139, 95), width=2 * SS, dash_len=14 * SS, gap_len=12 * SS)
    draw_dashed_polyline(dd, bg_circuit_2, (*EMERALD, 85), width=2 * SS, dash_len=14 * SS, gap_len=12 * SS)

    # --- Node A: 既存システム（受け皿）ブロック（上段右・スレートグレー） ---
    na_x0, na_y0, na_x1, na_y1 = 835 * SS, 82 * SS, 1185 * SS, 258 * SS
    # ドロップシャドウ
    gd.rounded_rectangle((na_x0, na_y0 + 10 * SS, na_x1, na_y1 + 10 * SS), radius=20 * SS, fill=(0, 0, 0, 150))
    dd.rounded_rectangle(
        (na_x0, na_y0, na_x1, na_y1),
        radius=20 * SS,
        fill=(*SLATE_BG, 242),
        outline=(*SLATE_BORDER, 255),
        width=3 * SS,
    )
    # 上部スレートバーアクセント
    dd.rounded_rectangle(
        (na_x0 + 22 * SS, na_y0 + 18 * SS, na_x0 + 128 * SS, na_y0 + 24 * SS),
        radius=3 * SS,
        fill=(*SLATE_MUTED, 190),
    )
    draw_server_icon(dd, cx=na_x0 + 82 * SS, cy=(na_y0 + na_y1) // 2 + 6 * SS, scale=SS)

    font_tag_2x = load_heavy_font(18 * SS, weight=700)
    font_node_2x = load_heavy_font(34 * SS, weight=800)
    font_sub_2x = load_heavy_font(17 * SS, weight=700)

    dd.text((na_x0 + 150 * SS, na_y0 + 54 * SS), "LEGACY DB", font=font_tag_2x, fill=(*SLATE_MUTED, 255))
    dd.text((na_x0 + 150 * SS, na_y0 + 86 * SS), "受け皿", font=font_node_2x, fill=(*SLATE_TEXT, 255))
    dd.text((na_x0 + 150 * SS, na_y0 + 132 * SS), "現状維持・無改造", font=font_sub_2x, fill=(148, 163, 184, 225))

    # --- 破線データフロー接続（Node A -> Node B） ---
    # 経路1: Node A 下辺中央 -> 垂直に折れて Node B 上辺へ
    flow_main = [
        (1010 * SS, na_y1 + 4 * SS),
        (1010 * SS, 320 * SS),
        (965 * SS, 320 * SS),
        (965 * SS, 368 * SS),
    ]
    # 経路2: Node A 左辺 -> 破線バイパス -> Node B 左辺へ（裏側直結のイメージ）
    flow_bypass = [
        (na_x0 - 4 * SS, 200 * SS),
        (735 * SS, 200 * SS),
        (735 * SS, 470 * SS),
        (778 * SS, 470 * SS),
    ]

    # グロー発光レイヤーに破線を描画
    draw_dashed_polyline(gd, flow_main, (*EMERALD, 230), width=10 * SS, dash_len=20 * SS, gap_len=14 * SS)
    draw_dashed_polyline(gd, flow_bypass, (*AMBER, 200), width=8 * SS, dash_len=18 * SS, gap_len=14 * SS)

    # 本体くっきり破線＋矢印＋データパケットドット
    draw_dashed_polyline(dd, flow_main, (*EMERALD_BRIGHT, 255), width=4 * SS, dash_len=20 * SS, gap_len=14 * SS)
    draw_arrow_head(dd, tip=(965 * SS, 376 * SS), direction=(0, 1), size=16 * SS, color=(*EMERALD_BRIGHT, 255))

    draw_dashed_polyline(dd, flow_bypass, (*AMBER_BRIGHT, 235), width=3 * SS, dash_len=18 * SS, gap_len=14 * SS)
    draw_arrow_head(dd, tip=(784 * SS, 470 * SS), direction=(1, 0), size=15 * SS, color=(*AMBER_BRIGHT, 255))

    # データフロー上の光るパケットノード
    for px_c, py_c, col in [
        (1010 * SS, 290 * SS, EMERALD_BRIGHT),
        (735 * SS, 335 * SS, AMBER_BRIGHT),
        (735 * SS, 470 * SS, EMERALD_BRIGHT),
    ]:
        r_g = 11 * SS
        r_c = 6 * SS
        gd.ellipse((px_c - r_g, py_c - r_g, px_c + r_g, py_c + r_g), fill=(*col, 240))
        dd.ellipse((px_c - r_c, py_c - r_c, px_c + r_c, py_c + r_c), fill=(*col, 255))

    # --- Node B: AIコアブロック（中央右・エメラルド＆アンバーのグロー枠・右下セーフゾーン確保） ---
    nb_x0, nb_y0, nb_x1, nb_y1 = 790 * SS, 382 * SS, 1175 * SS, 576 * SS
    # 外周エメラルドグロー枠
    gd.rounded_rectangle(
        (nb_x0 - 4 * SS, nb_y0 - 4 * SS, nb_x1 + 4 * SS, nb_y1 + 4 * SS),
        radius=24 * SS,
        outline=(*EMERALD, 230),
        width=14 * SS,
    )
    # 右上アンバーアクセントグロー
    gd.line([(nb_x1 - 120 * SS, nb_y0), (nb_x1, nb_y0), (nb_x1, nb_y0 + 80 * SS)], fill=(*AMBER, 220), width=10 * SS)

    # 本体カード
    dd.rounded_rectangle(
        (nb_x0, nb_y0, nb_x1, nb_y1),
        radius=22 * SS,
        fill=(18, 36, 36, 246),
        outline=(*EMERALD_BRIGHT, 255),
        width=4 * SS,
    )
    # アンバーのコーナーブラケット（右上・左下）
    blen = 28 * SS
    dd.line([(nb_x1 - blen, nb_y0), (nb_x1, nb_y0), (nb_x1, nb_y0 + blen)], fill=(*AMBER_BRIGHT, 255), width=5 * SS)
    dd.line([(nb_x0, nb_y1 - blen), (nb_x0, nb_y1), (nb_x0 + blen, nb_y1)], fill=(*AMBER_BRIGHT, 255), width=5 * SS)

    draw_ai_core_icon(dd, cx=nb_x0 + 86 * SS, cy=(nb_y0 + nb_y1) // 2, scale=SS)

    dd.text((nb_x0 + 162 * SS, nb_y0 + 38 * SS), "EXTERNAL ENGINE", font=font_tag_2x, fill=(*EMERALD_BRIGHT, 255))
    dd.text((nb_x0 + 162 * SS, nb_y0 + 68 * SS), "AI CORE", font=load_heavy_font(40 * SS, weight=900), fill=(*WHITE, 255))

    # 小さなアンバーピル（30s AUTO）
    pill_x0, pill_y0, pill_x1, pill_y1 = nb_x0 + 162 * SS, nb_y0 + 128 * SS, nb_x0 + 332 * SS, nb_y0 + 164 * SS
    dd.rounded_rectangle(
        (pill_x0, pill_y0, pill_x1, pill_y1),
        radius=10 * SS,
        fill=(*AMBER, 42),
        outline=(*AMBER_BRIGHT, 230),
        width=2 * SS,
    )
    dd.text((pill_x0 + 16 * SS, pill_y0 + 7 * SS), "30s 一括生成", font=load_heavy_font(19 * SS, weight=800), fill=(*AMBER_BRIGHT, 255))

    # グローと図解を 1280x720 に高品質縮小合成
    glow_hi = glow_hi.filter(ImageFilter.GaussianBlur(18 * SS))
    glow_lo = glow_hi.resize((WIDTH, HEIGHT), Image.Resampling.LANCZOS)
    diagram_lo = diagram_hi.resize((WIDTH, HEIGHT), Image.Resampling.LANCZOS)
    canvas.alpha_composite(glow_lo)
    canvas.alpha_composite(diagram_lo)

    # 左側メインコピー用のさりげないダークスクリム（文字のコントラストを最大化）
    scrim = Image.new("RGBA", (WIDTH, HEIGHT), (0, 0, 0, 0))
    scrim_px = scrim.load()
    for x in range(740):
        t = max(0.0, 1.0 - x / 740.0)
        a = int(115 * (t ** 1.4))
        for y in range(HEIGHT):
            scrim_px[x, y] = (10, 13, 17, a)
    canvas.alpha_composite(scrim)

    # 3. 左上〜左中央：アクセントバー＆メインコピー（「買い替え不要」「裏側でAI直結」のみ）
    accent_layer = Image.new("RGBA", (WIDTH, HEIGHT), (0, 0, 0, 0))
    ad = ImageDraw.Draw(accent_layer)
    # 細身のブランドデュアルアクセントライン（装飾のみ・テキストなし）
    ad.rounded_rectangle((62, 148, 172, 156), radius=4, fill=(*AMBER_BRIGHT, 255))
    ad.rounded_rectangle((184, 148, 256, 156), radius=4, fill=(*EMERALD_BRIGHT, 255))
    canvas.alpha_composite(accent_layer)

    # 上段: 「買い替え不要」（アンバー系 #FBBF24、78px 極太ゴシック、半透明ダークシャドウ付き）
    font_top = load_heavy_font(78, weight=900)
    top_pos = (58, 186)
    draw_text_with_shadow(
        canvas,
        pos=top_pos,
        text="買い替え不要",
        font=font_top,
        fill=AMBER_BRIGHT,
        shadow_offset=(0, 8),
        shadow_alpha=205,
        shadow_blur=14,
        stroke_width=4,
        stroke_fill=(16, 12, 6),
    )

    # 下段: 「裏側でAI直結」（白 #FFFFFF 基調＋「AI直結」をエメラルド #34D399 強調、108px 極太ゴシック）
    font_bot = load_heavy_font(108, weight=900)
    bot_x, bot_y = 54, 314

    part1 = "裏側で"
    part2 = "AI直結"

    # 「裏側で」描画
    bbox1 = draw_text_with_shadow(
        canvas,
        pos=(bot_x, bot_y),
        text=part1,
        font=font_bot,
        fill=WHITE,
        shadow_offset=(0, 10),
        shadow_alpha=215,
        shadow_blur=16,
        stroke_width=5,
        stroke_fill=(10, 14, 18),
    )

    # 「AI直結」の位置を正確に算出（font.getlength で自然な文字送り）
    adv1 = int(round(font_bot.getlength(part1)))
    p2_x = bot_x + adv1 + 6

    # 「AI直結」背後にほのかなエメラルド発光を敷く
    add_radial_glow(canvas, cx=p2_x + 170, cy=bot_y + 66, rx=190, ry=72, rgb=EMERALD, alpha=52, blur=42)

    bbox2 = draw_text_with_shadow(
        canvas,
        pos=(p2_x, bot_y),
        text=part2,
        font=font_bot,
        fill=EMERALD_BRIGHT,
        shadow_offset=(0, 10),
        shadow_alpha=220,
        shadow_blur=16,
        stroke_width=5,
        stroke_fill=(6, 22, 18),
    )

    # 下段「AI直結」の下にシャープなエメラルド強調アンダーライン
    ul_layer = Image.new("RGBA", (WIDTH, HEIGHT), (0, 0, 0, 0))
    ud = ImageDraw.Draw(ul_layer)
    ul_y = bbox2[3] + 18
    ud.rounded_rectangle((p2_x + 4, ul_y, bbox2[2] - 4, ul_y + 8), radius=4, fill=(*EMERALD_BRIGHT, 235))
    canvas.alpha_composite(ul_layer)

    return canvas.convert("RGB")


def main() -> None:
    STAGING_DIR.mkdir(parents=True, exist_ok=True)
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

    staged_path = STAGING_DIR / OUTPUT_NAME
    final_path = OUTPUT_DIR / OUTPUT_NAME

    img = build_thumbnail()
    img.save(staged_path, format="PNG", optimize=True)

    # Controlled Folder Access 対策：ステージングから shutil.move で最終配置
    shutil.move(str(staged_path), str(final_path))

    size_bytes = final_path.stat().st_size
    with Image.open(final_path) as check_img:
        w, h = check_img.size

    print("=" * 64)
    print("[DONE] Ep2 サムネイル画像を生成・配置しました")
    print(f"  出力パス : {final_path}")
    print(f"  解像度   : {w} x {h}")
    print(f"  サイズ   : {size_bytes:,} bytes ({size_bytes / 1024:.1f} KB)")
    print("=" * 64)


if __name__ == "__main__":
    main()
