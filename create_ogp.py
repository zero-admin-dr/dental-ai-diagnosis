"""
歯科AIラボ｜医院AI自動化タイプ診断 OGP画像（1200x630px）生成スクリプト（Pillow版）
依存: pillow (`pip install pillow`)
実行: python create_ogp.py
出力: 同フォルダに ogp.png（1200x630px）を生成
"""
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont

WIDTH, HEIGHT = 1200, 630
BASE_DIR = Path(__file__).resolve().parent
OUTPUT_PATH = BASE_DIR / "ogp.png"
LOGO_CANDIDATES = [BASE_DIR / "logo.jpg", BASE_DIR / "logo.png", BASE_DIR / "logo.jpeg"]

# ブランドカラー（ダークチャコール × エメラルド × アンバー / ブルー系不使用）
BG = (26, 32, 44, 255)            # #1a202c
SURFACE = (45, 55, 72, 235)       # #2d3748
SURFACE_DARK = (26, 32, 44, 235)
INK = (247, 250, 252, 255)        # #f7fafc
INK2 = (226, 232, 240, 255)       # #e2e8f0
MUTED = (160, 174, 192, 255)      # #a0aec0
EMERALD = (16, 185, 129, 255)     # #10b981
EMERALD_DARK = (5, 150, 105, 255) # #059669
AMBER = (245, 158, 11, 255)       # #f59e0b
AMBER_LIGHT = (251, 191, 36, 255) # #fbbf24

FONT_BOLD_CANDIDATES = [
    r"C:\Windows\Fonts\BIZ-UDGothicB.ttc",
    r"C:\Windows\Fonts\meiryob.ttc",
    r"C:\Windows\Fonts\YuGothB.ttc",
    r"C:\Windows\Fonts\msgothic.ttc",
    "/System/Library/Fonts/ヒラギノ角ゴシック W6.ttc",
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc",
]

FONT_REG_CANDIDATES = [
    r"C:\Windows\Fonts\BIZ-UDGothicR.ttc",
    r"C:\Windows\Fonts\meiryo.ttc",
    r"C:\Windows\Fonts\YuGothM.ttc",
    r"C:\Windows\Fonts\YuGothR.ttc",
    r"C:\Windows\Fonts\msgothic.ttc",
]


def load_font(size: int, bold: bool = True) -> ImageFont.FreeTypeFont:
    candidates = FONT_BOLD_CANDIDATES if bold else FONT_REG_CANDIDATES
    for path in candidates + FONT_BOLD_CANDIDATES:
        if Path(path).exists():
            try:
                return ImageFont.truetype(path, size=size)
            except OSError:
                continue
    return ImageFont.load_default()


def draw_radial_glow(base: Image.Image, center: tuple[int, int], radius: int, color_rgb: tuple[int, int, int], max_alpha: int) -> None:
    overlay = Image.new("RGBA", base.size, (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)
    cx, cy = center
    steps = 36
    for i in range(steps, 0, -1):
        r = int(radius * (i / steps))
        t = 1.0 - (i / steps)
        alpha = int(max_alpha * (t ** 2.2) / (steps / 7.5))
        if alpha <= 0:
            continue
        draw.ellipse((cx - r, cy - r, cx + r, cy + r), fill=(color_rgb[0], color_rgb[1], color_rgb[2], alpha))
    base.alpha_composite(overlay)


def draw_grid_background(img: Image.Image) -> None:
    overlay = Image.new("RGBA", img.size, (0, 0, 0, 0))
    d = ImageDraw.Draw(overlay)
    # 24px サブグリッド
    for x in range(0, WIDTH, 24):
        d.line([(x, 0), (x, HEIGHT)], fill=(255, 255, 255, 9), width=1)
    for y in range(0, HEIGHT, 24):
        d.line([(0, y), (WIDTH, y)], fill=(255, 255, 255, 9), width=1)
    # 96px メイン設計図グリッド
    for x in range(0, WIDTH, 96):
        d.line([(x, 0), (x, HEIGHT)], fill=(16, 185, 129, 26), width=1)
    for y in range(0, HEIGHT, 96):
        d.line([(0, y), (WIDTH, y)], fill=(16, 185, 129, 26), width=1)
    img.alpha_composite(overlay)


def draw_blueprint_frame(img: Image.Image) -> None:
    overlay = Image.new("RGBA", img.size, (0, 0, 0, 0))
    d = ImageDraw.Draw(overlay)
    pad = 22
    d.rounded_rectangle(
        (pad, pad, WIDTH - pad, HEIGHT - pad),
        radius=16,
        outline=(16, 185, 129, 76),
        width=2,
    )
    # 四隅の設計図コーナーブラケット
    cl = 26
    w = 4
    # 左上
    d.line([(pad, pad + cl), (pad, pad), (pad + cl, pad)], fill=EMERALD, width=w)
    # 右上
    d.line([(WIDTH - pad - cl, pad), (WIDTH - pad, pad), (WIDTH - pad, pad + cl)], fill=EMERALD, width=w)
    # 左下
    d.line([(pad, HEIGHT - pad - cl), (pad, HEIGHT - pad), (pad + cl, HEIGHT - pad)], fill=EMERALD, width=w)
    # 右下（アンバー）
    d.line([(WIDTH - pad - cl, HEIGHT - pad), (WIDTH - pad, HEIGHT - pad), (WIDTH - pad, HEIGHT - pad - cl)], fill=AMBER, width=w)
    img.alpha_composite(overlay)


def draw_text_centered(d: ImageDraw.ImageDraw, box: tuple[int, int, int, int], text: str, font: ImageFont.FreeTypeFont, fill: tuple[int, int, int, int]) -> None:
    bbox = d.textbbox((0, 0), text, font=font)
    tw = bbox[2] - bbox[0]
    th = bbox[3] - bbox[1]
    x = box[0] + (box[2] - box[0] - tw) / 2 - bbox[0]
    y = box[1] + (box[3] - box[1] - th) / 2 - bbox[1]
    d.text((x, y), text, font=font, fill=fill)


def load_circular_logo(size: int) -> Image.Image | None:
    for path in LOGO_CANDIDATES:
        if not path.exists():
            continue
        src = Image.open(path).convert("RGBA")
        # 四隅の白背景を避けるため、中心94%を正方形クロップ
        w, h = src.size
        side = int(min(w, h) * 0.94)
        left = (w - side) // 2
        top = (h - side) // 2
        cropped = src.crop((left, top, left + side, top + side))
        # アンチエイリアス付き円形マスク（4倍スーパーサンプリング）
        ss = size * 4
        resized = cropped.resize((ss, ss), Image.Resampling.LANCZOS)
        mask = Image.new("L", (ss, ss), 0)
        ImageDraw.Draw(mask).ellipse((0, 0, ss - 1, ss - 1), fill=255)
        resized.putalpha(mask)
        return resized.resize((size, size), Image.Resampling.LANCZOS)
    return None


def main() -> None:
    img = Image.new("RGBA", (WIDTH, HEIGHT), BG)

    # 背景グリッド・グロー・設計図フレーム
    draw_grid_background(img)
    draw_radial_glow(img, (120, 80), 420, (16, 185, 129), 60)
    draw_radial_glow(img, (1080, 560), 400, (245, 158, 11), 46)
    draw_blueprint_frame(img)

    layer = Image.new("RGBA", (WIDTH, HEIGHT), (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)

    # フォント
    f_pill = load_font(19, bold=True)
    f_tag = load_font(14, bold=True)
    f_title = load_font(62, bold=True)
    f_sub = load_font(21, bold=True)
    f_code_lbl = load_font(14, bold=True)
    f_code_val = load_font(28, bold=True)
    f_m_head = load_font(14, bold=True)
    f_m_code = load_font(30, bold=True)
    f_m_name = load_font(14, bold=True)
    f_m_axis = load_font(12, bold=False)
    f_m_foot = load_font(13, bold=True)
    f_mark = load_font(24, bold=True)
    f_brand = load_font(21, bold=True)
    f_handle = load_font(17, bold=True)

    # === 上部バー ===
    # 左：無料診断ピル（アンバー）
    d.rounded_rectangle((60, 48, 356, 90), radius=21, fill=(245, 158, 11, 38), outline=(245, 158, 11, 155), width=2)
    d.ellipse((78, 64, 88, 74), fill=AMBER)
    d.text((98, 59), "無料診断ツール ・ 12問4択", font=f_pill, fill=AMBER_LIGHT)

    # 右：設計図タグ
    d.rounded_rectangle((842, 52, 1140, 86), radius=8, fill=(16, 185, 129, 26), outline=(16, 185, 129, 85), width=1)
    draw_text_centered(d, (842, 52, 1140, 86), "DENTAL AI LAB // 2-AXIS BLUEPRINT", f_tag, EMERALD)

    # === メイン左カラム ===
    # タイトル（2行：「歯科医院AI自動化」＋「タイプ診断」）
    y_t1 = 140
    x = 60
    part1 = "歯科医院"
    part2 = "AI自動化"
    d.text((x, y_t1), part1, font=f_title, fill=INK)
    x += d.textbbox((0, 0), part1, font=f_title)[2]
    d.text((x, y_t1), part2, font=f_title, fill=EMERALD)
    d.text((60, y_t1 + 82), "タイプ診断", font=f_title, fill=INK)

    # サブコピー（1行）
    y_sub = 330
    sx = 60
    s1 = "無料・1分・12問"
    s2 = "｜あなたの歯科医院はどこから自動化すべきか？"
    d.text((sx, y_sub), s1, font=f_sub, fill=AMBER)
    sx += d.textbbox((0, 0), s1, font=f_sub)[2]
    d.text((sx, y_sub), s2, font=f_sub, fill=INK2)

    # 4タイプコードストリップ（DE / DG / TE / TG）
    d.rounded_rectangle((60, 392, 512, 456), radius=14, fill=(45, 55, 72, 220), outline=(16, 185, 129, 115), width=2)
    d.text((82, 416), "4 TYPES", font=f_code_lbl, fill=MUTED)
    d.line([(166, 408), (166, 440)], fill=(160, 174, 192, 90), width=1)
    cx = 188
    for idx, code in enumerate(["DE", "DG", "TE", "TG"]):
        c_fill = EMERALD if code in ("DE", "TE") else AMBER
        d.text((cx, 409), code, font=f_code_val, fill=c_fill)
        cx += d.textbbox((0, 0), code, font=f_code_val)[2]
        if idx < 3:
            sep = " / "
            d.text((cx, 409), sep, font=f_code_val, fill=(160, 174, 192, 160))
            cx += d.textbbox((0, 0), sep, font=f_code_val)[2]

    # === メイン右カラム：2x2 設計図マトリクス ===
    mx0, my0, mx1, my1 = 786, 126, 1140, 468
    d.rounded_rectangle((mx0, my0, mx1, my1), radius=18, fill=(45, 55, 72, 185), outline=(16, 185, 129, 105), width=2)
    d.text((mx0 + 20, my0 + 16), "2軸判定マトリクス", font=f_m_head, fill=MUTED)
    d.text((mx1 - 116, my0 + 16), "主導権 × 目的", font=f_m_head, fill=AMBER)

    cards = [
        ("DE", "アーキテクト", "院長主導 × 効率化", False, 0, 0),
        ("DG", "フロントマン", "院長主導 × 拡大", True, 1, 0),
        ("TE", "オーガナイザー", "チーム主導 × 効率化", False, 0, 1),
        ("TG", "コミュニケーター", "チーム主導 × 拡大", True, 1, 1),
    ]
    cw, ch, gap = 152, 118, 12
    gx0, gy0 = mx0 + 19, my0 + 48
    for code, name, axis_txt, is_amber, col, row in cards:
        x0 = gx0 + col * (cw + gap)
        y0 = gy0 + row * (ch + gap)
        x1, y1 = x0 + cw, y0 + ch
        outline = (245, 158, 11, 120) if is_amber else (16, 185, 129, 95)
        d.rounded_rectangle((x0, y0, x1, y1), radius=12, fill=SURFACE_DARK, outline=outline, width=2)
        draw_text_centered(d, (x0, y0 + 14, x1, y0 + 50), code, f_m_code, AMBER if is_amber else EMERALD)
        draw_text_centered(d, (x0, y0 + 58, x1, y0 + 82), name, f_m_name, INK)
        draw_text_centered(d, (x0, y0 + 84, x1, y0 + 106), axis_txt, f_m_axis, MUTED)

    draw_text_centered(d, (mx0, my1 - 38, mx1, my1 - 10), "最初の一手 ＋ 構築ロードマップ", f_m_foot, INK2)

    # === 下部バー ===
    # 左：ブランドバッジ
    bx0, by0, bx1, by1 = 60, 514, 662, 582
    d.rounded_rectangle((bx0, by0, bx1, by1), radius=14, fill=(45, 55, 72, 235), outline=(16, 185, 129, 150), width=2)
    logo_img = load_circular_logo(48)
    if logo_img is not None:
        layer.alpha_composite(logo_img, (bx0 + 12, by0 + 10))
        d.ellipse((bx0 + 12, by0 + 10, bx0 + 60, by0 + 58), outline=(16, 185, 129, 180), width=2)
    else:
        d.rounded_rectangle((bx0 + 14, by0 + 12, bx0 + 58, by0 + 56), radius=10, fill=EMERALD_DARK)
        draw_text_centered(d, (bx0 + 14, by0 + 12, bx0 + 58, by0 + 56), "歯", f_mark, INK)

    tx = bx0 + 74
    ty = by0 + 23
    b1 = "歯科AIラボ"
    b2 = " ｜ "
    b3 = "1日15分で回す"
    b4 = "『ひとりAI部署』"
    for txt, col in [(b1, INK), (b2, EMERALD), (b3, INK2), (b4, AMBER_LIGHT)]:
        d.text((tx, ty), txt, font=f_brand, fill=col)
        tx += d.textbbox((0, 0), txt, font=f_brand)[2]

    # 右：ハンドル
    d.text((986, 539), "@zero_admin_dr", font=f_handle, fill=MUTED)

    img.alpha_composite(layer)
    img.convert("RGB").save(OUTPUT_PATH, format="PNG", optimize=True)
    print(f"Generated: {OUTPUT_PATH} ({WIDTH}x{HEIGHT}, {OUTPUT_PATH.stat().st_size} bytes)")


if __name__ == "__main__":
    main()
