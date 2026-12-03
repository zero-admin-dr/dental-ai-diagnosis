#!/usr/bin/env python3
r"""
歯科AIラボ（@zero_admin_dr）第2回本編動画から縦型ショート動画3本
（short4_vertical.mp4 / short5_vertical.mp4 / short6_vertical.mp4）を
既存の C:\zero_admin_dr\shorts パイプライン（make_shorts_2_3.py）と同一デザイン・品質基準で自動生成するスクリプト。

安全ルール:
  - 既存の short1〜short3・header.png・make_short.py・make_shorts_2_3.py は一切変更・削除しない。
  - C:\zero_admin_dr\ep2 配下のファイル（raw_screen.mp4 等）は読み取り専用として扱う。
  - Windows「コントロールされたフォルダーアクセス」回避のため、
    すべての音声・PNG・SRT・ASS・中間ファイル・最終MP4を
    %USERPROFILE%\Downloads\shorts_ep2_staging に書き出してから
    C:\zero_admin_dr\shorts へ移動・配置する。

出力先: C:\zero_admin_dr\shorts\
  - short4_header.png / short4.wav / short4.srt / short4_vertical.mp4
  - short5_header.png / short5.wav / short5.srt / short5_vertical.mp4
  - short6_header.png / short6.wav / short6.srt / short6_vertical.mp4
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import wave
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont

# ============================================================
# 共通設定（short1〜short3 と完全統一）
# ============================================================
SHORTS_DIR = Path(__file__).resolve().parent
# 字幕焼き込みのないクリーンな 1920x1080 本編画面映像を読み取り専用で使用
SOURCE_VIDEO = SHORTS_DIR.parent / "raw_screen.mp4"

# Windows セキュリティ「コントロールされたフォルダーアクセス」回避用のステージング出力先
DEFAULT_STAGING_DIR = (
    Path(os.environ.get("USERPROFILE", str(Path.home())))
    / "Downloads"
    / "shorts_ep2_staging"
)

# VOICEVOX 設定（make_shorts_2_3.py と同一）
VOICEVOX_URL = "http://127.0.0.1:50021"
SPEAKER_ID = 13      # 青山龍星（ノーマル）
SPEED_SCALE = 1.12

# 既存成果物保護ガード（万が一の誤上書きを構造的に防止）
PROTECTED_CLIP_IDS = {"short1", "short2", "short3"}
PROTECTED_FILENAMES = {
    "header.png",
    "make_short.py",
    "make_shorts_2_3.py",
    "short1.wav",
    "short1.srt",
    "short1_vertical.mp4",
    "short2_header.png",
    "short2.wav",
    "short2.srt",
    "short2_vertical.mp4",
    "short3_header.png",
    "short3.wav",
    "short3.srt",
    "short3_vertical.mp4",
}

# 配色・レイアウト（make_shorts_2_3.py と完全一致）
BG_HEX = "#1E2229"
BG_RGB = (30, 34, 41)
SUB_RGB = (16, 185, 129)       # #10B981
MAIN_RGB = (255, 255, 255)     # #FFFFFF
HEADER_Y = 160
VIDEO_Y = 656
SUBTITLE_MARGIN_V = 360
SUBTITLE_FONT_SIZE = 50

FONT_BOLD_CANDIDATES = [
    r"C:\Windows\Fonts\BIZ-UDGothicB.ttc",
    r"C:\Windows\Fonts\meiryob.ttc",
    r"C:\Windows\Fonts\YuGothB.ttc",
    r"C:\Windows\Fonts\msgothic.ttc",
]

# build_ep2_voice.py と同等の VOICEVOX 実行ファイル候補パス
VOICEVOX_EXE_CANDIDATES = [
    os.path.expandvars(r"%LOCALAPPDATA%\Programs\VOICEVOX\VOICEVOX.exe"),
    r"C:\Program Files\VOICEVOX\VOICEVOX.exe",
    os.path.expandvars(r"%LOCALAPPDATA%\Programs\VOICEVOX\vv-engine\run.exe"),
    r"C:\Program Files\VOICEVOX\vv-engine\run.exe",
]

# ============================================================
# 第2回本編 切り抜きショート（short4〜short6）定義
#   - scene_cues: (開始行index[0始まり], 終了行index[含まない], raw_screen.mp4の開始秒)
#     各セリフ行の実測音声長に完全同期して該当シーン映像を切り替える
# ============================================================
CLIPS: list[dict] = [
    {
        "clip_id": "short4",
        "title": "電子カルテ買い替え不要・裏側でAI直結",
        "header_sub": "電子カルテ買い替え不要",
        "header_main": "裏側でAI直結する設計",
        # 使用映像区間：本編 00:00〜01:05 付近（導入図解・Before/After比較・役割分離結論）
        "lines": [
            "歯科医院の事務作業を減らすのに、\n数百万円かけて",
            "電子カルテやレセコンを\n買い替える必要はありません。",
            "従来は計画書や見積の手打ちで、\n1件15〜20分消えていました。",
            "解決策はシンプルです。\n役割を2つに分けるだけ。",
            "既存システムは「情報の受け皿」\nとしてそのまま残し、",
            "外側に「AIの頭脳」を\n裏側で直結させます。",
            "カルテの最低限の診療メモを\nAIに渡すだけで、",
            "現場の操作を変えずに\n患者説明や見積作成、",
            "3日後フォロー文面まで\n約30秒へ圧縮できます。",
            "詳しい接続設計と実演画面は、\n関連動画の本編で解説しています。",
        ],
        "scene_cues": [
            (0, 2, 1.0),    # Scene 0: 導入フック（電子カルテは変えるな・買い替え不要・裏側でAI直結）
            (2, 3, 12.0),   # Scene 1: Before フォーカス（手作業 15〜20分/1件）
            (3, 6, 49.0),   # Scene 2: 結論カード（既存システムはそのまま残す・役割を2つに分ける）
            (6, 9, 36.0),   # Scene 1: After ＋ AI4書類が約30秒で一括生成されるアニメーション
            (9, 10, 1.5),   # Scene 0: 本編誘導クローズ（全体接続図解）
        ],
    },
    {
        "clip_id": "short5",
        "title": "現場が混乱しない3層構造と3つの接続ルート",
        "header_sub": "現場の混乱ゼロで定着",
        "header_main": "歯科AIの3層構造",
        # 使用映像区間：本編 01:06〜03:20 付近（3層構造スライド〜3つの接続ルート実演）
        "lines": [
            "スタッフ全員にAI教育を\nしなくても定着する鍵は、",
            "現場の混乱ゼロで作る\n「3層構造」にあります。",
            "1層目は、既存システムという\n情報の受け皿です。",
            "保険算定や処置履歴の保管は\n今の電子カルテに任せます。",
            "2層目は、文章や計画書を作る\n外付けの「AIの頭脳」。",
            "料金表や保証規定をもとに、\n見積やフォロー文を一括作成。",
            "3層目は、院長が毎朝15分だけ\n行う最終承認の工程です。",
            "接続ルートも段階的に選べます。",
            "最初は明日から使える\nコピペ運用から始め、",
            "慣れてきたら日計CSVの\n一括連携へ広げ、",
            "さらにクラウド半自動や\nAPI運用にも発展できます。",
            "具体的な構築手順は、\n関連動画の本編をご覧ください。",
        ],
        "scene_cues": [
            (0, 1, 121.5),  # Scene 3: 3層すべてハイライト（全体像・前半）
            (1, 2, 121.5),  # Scene 3: 3層すべてハイライト（全体像・後半、127.4s境界を超えないよう維持）
            (2, 4, 68.0),   # Scene 3: LAYER 01（情報の受け皿・既存システム）
            (4, 6, 91.0),   # Scene 3: LAYER 02（外付けのAIの頭脳）
            (6, 7, 113.5),  # Scene 3: LAYER 03（院長は朝15分の最終承認だけ）
            (7, 8, 129.0),  # Scene 4: 3つの接続ルート全体（LEVEL 1/2/3）
            (8, 9, 137.0),  # Scene 4: ROUTE 01（テキスト・クリップボード連携）
            (9, 10, 161.0), # Scene 4: ROUTE 02（CSV・日計データ連携）
            (10, 11, 185.0),# Scene 4: ROUTE 03（クラウド半自動パイプライン）
            (11, 12, 129.0),# Scene 4: 3つの接続ルート全体で本編誘導
        ],
    },
    {
        "clip_id": "short6",
        "title": "歯科医院AI導入で絶対に外せない2つの鉄則",
        "header_sub": "歯科AI導入で外せない",
        "header_main": "絶対に守るべき2つの鉄則",
        # 使用映像区間：本編 03:21〜04:20 付近（2つの鉄則スライド〜まとめ）
        "lines": [
            "歯科医院でAIを使うとき、",
            "絶対に外せない鉄則が\n2つあります。",
            "1つ目は、氏名やIDなど\n個人情報をAIへ送信せず、",
            "年齢や歯式など、匿名化・記号化した\n診療メモだけを渡すことです。",
            "患者さんの氏名の差し込みは\n既存の院内テンプレート側で行います。",
            "2つ目は、いきなり全業務や\n全スタッフを変えないことです。",
            "まずは説明文作成など\n1つの業務から段階導入し、",
            "朝15分で回る実感を持ってから\n広げるのが最短ルートです。",
            "設計図とプロンプト一式は、\n関連動画から無料で受け取れます。",
        ],
        "scene_cues": [
            (0, 2, 202.5),  # Scene 5: 2つの鉄則（両方表示）
            (2, 5, 208.5),  # Scene 5: 鉄則 01（個人識別情報はAIに渡さない）
            (5, 8, 225.0),  # Scene 5: 鉄則 02（最初から全スタッフに使わせようとしない）
            (8, 9, 253.0),  # Scene 6: まとめ＆無料配布（設計図＆プロンプト一式）
        ],
    },
]


# ============================================================
# ユーティリティ & 保護チェック
# ============================================================
def assert_safe_target(clip_id: str, dest_path: Path) -> None:
    """既存 short1〜short3 成果物を絶対に上書きしないための安全ガード。"""
    if clip_id in PROTECTED_CLIP_IDS:
        raise ValueError(f"保護対象の clip_id に対する書き込みは禁止されています: {clip_id}")
    if dest_path.name in PROTECTED_FILENAMES:
        raise ValueError(f"保護対象ファイルへの上書きは禁止されています: {dest_path}")


def check_ffmpeg_tools() -> None:
    """ffmpeg / ffprobe の存在を確認する。"""
    for tool in ("ffmpeg", "ffprobe"):
        if not shutil.which(tool):
            print(
                f"[ERROR] {tool} が見つかりません。PATH に {tool} を追加してから再実行してください。",
                file=sys.stderr,
            )
            sys.exit(1)


def probe_duration(media_path: Path) -> float:
    """ffprobe でメディアの実測秒数を取得する。"""
    cmd = [
        "ffprobe",
        "-v", "error",
        "-show_entries", "format=duration",
        "-of", "default=noprint_wrappers=1:nokey=1",
        str(media_path),
    ]
    res = subprocess.run(cmd, capture_output=True, text=True, check=True)
    return float(res.stdout.strip())


# ============================================================
# VOICEVOX 自動起動＆疎通確認（build_ep2_voice.py と同等実装）
# ============================================================
def _ping_voicevox(base_url: str, timeout: float = 2.0) -> str | None:
    """VOICEVOX API (/version) に疎通し、応答があればバージョン文字列を返す。"""
    version_url = f"{base_url.rstrip('/')}/version"
    req = urllib.request.Request(version_url, method="GET")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.read().decode("utf-8").strip().strip('"')
    except (urllib.error.URLError, TimeoutError, OSError):
        return None


def _find_voicevox_executable() -> str | None:
    """VOICEVOX 実行ファイルを候補パスおよび環境変数 VOICEVOX_PATH から探索する。"""
    for candidate in VOICEVOX_EXE_CANDIDATES:
        if candidate and os.path.isfile(candidate):
            return candidate

    env_path = os.environ.get("VOICEVOX_PATH", "").strip().strip('"')
    if env_path:
        expanded = os.path.expandvars(env_path)
        if os.path.isfile(expanded):
            return expanded
    return None


def ensure_voicevox_running(
    base_url: str = VOICEVOX_URL,
    timeout: int = 60,
) -> tuple[str, subprocess.Popen | None]:
    """
    VOICEVOX Engine の稼働を確認し、未起動であれば自動起動して疎通完了まで待機する。

    Returns:
        (version, spawned_proc):
          - version: VOICEVOX Engine のバージョン文字列
          - spawned_proc: 本関数で新規起動した場合は Popen オブジェクト、既に起動済みなら None
    """
    version = _ping_voicevox(base_url, timeout=2.0)
    if version is not None:
        print(f"[OK] VOICEVOX Engine は既に起動済みです (version={version}, url={base_url})")
        return version, None

    exe_path = _find_voicevox_executable()
    if not exe_path:
        print("=" * 68, file=sys.stderr)
        print("[ERROR] VOICEVOX が未起動かつ実行ファイルが見つかりませんでした。", file=sys.stderr)
        print("  探索した候補パス:", file=sys.stderr)
        for cand in VOICEVOX_EXE_CANDIDATES:
            print(f"    - {cand}", file=sys.stderr)
        print("  フォールバック環境変数: VOICEVOX_PATH", file=sys.stderr)
        print("【対処手順】VOICEVOX をインストール・起動するか、環境変数 VOICEVOX_PATH に実行ファイルパスを設定してください。", file=sys.stderr)
        print("=" * 68, file=sys.stderr)
        sys.exit(1)

    print(f"[INFO] VOICEVOX 未起動を検知。バックグラウンドで自動起動します: {exe_path}", flush=True)
    creationflags = getattr(subprocess, "DETACHED_PROCESS", 0)
    proc = subprocess.Popen(
        [exe_path],
        cwd=os.path.dirname(exe_path),
        creationflags=creationflags,
    )

    start_t = time.monotonic()
    deadline = start_t + timeout
    next_log = 5
    while time.monotonic() < deadline:
        time.sleep(1.0)
        version = _ping_voicevox(base_url, timeout=1.5)
        if version is not None:
            elapsed = time.monotonic() - start_t
            print(
                f"[OK] VOICEVOX Engine 自動起動＆疎通確認完了 ({elapsed:.1f}s, version={version}, url={base_url})",
                flush=True,
            )
            return version, proc
        elapsed_int = int(time.monotonic() - start_t)
        if elapsed_int >= next_log:
            print(f"  VOICEVOX 起動待機中... ({elapsed_int}s / {timeout}s)", flush=True)
            next_log = ((elapsed_int // 5) + 1) * 5

    print("=" * 68, file=sys.stderr)
    print(f"[ERROR] VOICEVOX を起動しましたが {timeout} 秒以内に応答がありませんでした。", file=sys.stderr)
    print(f"  起動パス : {exe_path}", file=sys.stderr)
    print(f"  接続先URL: {base_url}", file=sys.stderr)
    print("=" * 68, file=sys.stderr)
    sys.exit(1)


# ============================================================
# 上部見出し PNG 生成（make_shorts_2_3.py と同一デザイン）
# ============================================================
def load_bold_font(size: int) -> ImageFont.FreeTypeFont:
    for path in FONT_BOLD_CANDIDATES:
        if Path(path).exists():
            try:
                return ImageFont.truetype(path, size=size)
            except OSError:
                continue
    return ImageFont.load_default()


def fit_font(
    draw: ImageDraw.ImageDraw,
    text: str,
    max_size: int,
    max_width: int,
    min_size: int = 28,
) -> ImageFont.FreeTypeFont:
    """指定幅に収まる最大フォントサイズを自動決定する。"""
    for sz in range(max_size, min_size - 1, -2):
        font = load_bold_font(sz)
        bbox = draw.textbbox((0, 0), text, font=font)
        if (bbox[2] - bbox[0]) <= max_width:
            return font
    return load_bold_font(min_size)


def create_header_png(out_path: Path, header_sub: str, header_main: str) -> None:
    """1080x420 の上部見出し PNG をステージング先へ生成する。"""
    width, height = 1080, 420
    max_text_w = width - 80  # 左右 40px 以上の余白を確保
    img = Image.new("RGB", (width, height), BG_RGB)
    draw = ImageDraw.Draw(img)

    font_sub = fit_font(draw, header_sub, max_size=42, max_width=max_text_w)
    font_main = fit_font(draw, header_main, max_size=78, max_width=max_text_w)

    sub_bbox = draw.textbbox((0, 0), header_sub, font=font_sub)
    sub_w = sub_bbox[2] - sub_bbox[0]
    sub_h = sub_bbox[3] - sub_bbox[1]

    main_bbox = draw.textbbox((0, 0), header_main, font=font_main)
    main_w = main_bbox[2] - main_bbox[0]
    main_h = main_bbox[3] - main_bbox[1]

    gap = 38
    bar_gap = 34
    bar_h = 6
    total_h = sub_h + gap + main_h + bar_gap + bar_h
    top_y = (height - total_h) / 2

    # 1行目（エメラルド・中央揃え）
    sub_x = (width - sub_w) / 2 - sub_bbox[0]
    sub_y = top_y - sub_bbox[1]
    draw.text((sub_x, sub_y), header_sub, font=font_sub, fill=SUB_RGB)

    # 2行目（白・中央揃え）
    main_x = (width - main_w) / 2 - main_bbox[0]
    main_y = top_y + sub_h + gap - main_bbox[1]
    draw.text((main_x, main_y), header_main, font=font_main, fill=MAIN_RGB)

    # アクセントライン
    bar_w = 220
    bar_x0 = (width - bar_w) / 2
    bar_y0 = top_y + sub_h + gap + main_h + bar_gap
    draw.rounded_rectangle(
        (bar_x0, bar_y0, bar_x0 + bar_w, bar_y0 + bar_h),
        radius=3,
        fill=SUB_RGB,
    )

    img.save(out_path, format="PNG", optimize=True)
    print(f"  [1/4] 上部見出しPNG生成完了 (staging): {out_path.name} ({width}x{height})")


# ============================================================
# VOICEVOX 音声合成 & SRT / ASS 生成（全中間出力をステージングへ）
# ============================================================
def synthesize_line(
    text: str,
    out_wav: Path,
    base_url: str = VOICEVOX_URL,
    speaker: int = SPEAKER_ID,
    speed_scale: float = SPEED_SCALE,
) -> None:
    """VOICEVOX API で1行分の音声を合成し WAV に保存する。"""
    speak_text = text.replace("\n", "")
    base = base_url.rstrip("/")
    query_params = urllib.parse.urlencode({"text": speak_text, "speaker": speaker})
    req_q = urllib.request.Request(
        f"{base}/audio_query?{query_params}",
        data=b"",
        method="POST",
    )
    with urllib.request.urlopen(req_q, timeout=30) as resp:
        query_data = json.loads(resp.read().decode("utf-8"))

    query_data["speedScale"] = speed_scale

    synth_params = urllib.parse.urlencode({"speaker": speaker})
    req_s = urllib.request.Request(
        f"{base}/synthesis?{synth_params}",
        data=json.dumps(query_data, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req_s, timeout=60) as resp:
        wav_bytes = resp.read()

    out_wav.write_bytes(wav_bytes)


def fmt_srt_time(sec: float) -> str:
    """秒数を SRT タイムコード（HH:MM:SS,mmm）に変換する。"""
    ms = int(round(sec * 1000))
    h, rem = divmod(ms, 3_600_000)
    m, rem = divmod(rem, 60_000)
    s, ms = divmod(rem, 1_000)
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def build_audio_and_srt(
    clip_id: str,
    lines: list[str],
    staging_dir: Path,
    staged_wav: Path,
    staged_srt: Path,
    base_url: str = VOICEVOX_URL,
    keep_staging: bool = False,
) -> tuple[float, list[float]]:
    """全行を VOICEVOX 合成 → ffprobe 実測 → ステージング内へ wav & srt 生成。"""
    tmp_dir = staging_dir / f"_tmp_wavs_{clip_id}"
    if tmp_dir.exists():
        shutil.rmtree(tmp_dir)
    tmp_dir.mkdir(parents=True, exist_ok=True)

    part_wavs: list[Path] = []
    durations: list[float] = []

    print(f"  [2/4] VOICEVOX 音声合成開始 (speaker={SPEAKER_ID}, speedScale={SPEED_SCALE})")
    try:
        for idx, line in enumerate(lines, 1):
            part_path = tmp_dir / f"line_{idx:02d}.wav"
            synthesize_line(
                line,
                part_path,
                base_url=base_url,
                speaker=SPEAKER_ID,
                speed_scale=SPEED_SCALE,
            )
            dur = probe_duration(part_path)
            part_wavs.append(part_path)
            durations.append(dur)
            preview = line.replace("\n", " / ")
            print(f"        Line {idx:02d}: {dur:5.3f}s | {preview}")

        with wave.open(str(part_wavs[0]), "rb") as w0:
            params = w0.getparams()

        with wave.open(str(staged_wav), "wb") as out_w:
            out_w.setnchannels(params.nchannels)
            out_w.setsampwidth(params.sampwidth)
            out_w.setframerate(params.framerate)
            for p in part_wavs:
                with wave.open(str(p), "rb") as pw:
                    out_w.writeframes(pw.readframes(pw.getnframes()))
    finally:
        if not keep_staging:
            shutil.rmtree(tmp_dir, ignore_errors=True)

    cur = 0.0
    srt_blocks = []
    for idx, (line, dur) in enumerate(zip(lines, durations), 1):
        start_ts = fmt_srt_time(cur)
        end_ts = fmt_srt_time(cur + dur)
        srt_blocks.append(f"{idx}\n{start_ts} --> {end_ts}\n{line}\n")
        cur += dur

    staged_srt.write_text("\n".join(srt_blocks), encoding="utf-8")

    total_wav_sec = probe_duration(staged_wav)
    print(
        f"  [3/4] 音声＆字幕生成完了 (staging): {staged_wav.name} ({total_wav_sec:.3f}s), "
        f"{staged_srt.name} (累積={cur:.3f}s)"
    )
    return total_wav_sec, durations


def srt_to_ass(
    srt_path: Path,
    ass_path: Path,
    margin_v: int = SUBTITLE_MARGIN_V,
    font_size: int = SUBTITLE_FONT_SIZE,
) -> None:
    """
    SRT を 1080x1920 基準（PlayResX=1080, PlayResY=1920）の ASS に変換し、
    MarginV=360 を実ピクセル通りに描画する（make_shorts_2_3.py と完全同一スタイル）。
    """
    def _to_ass_time(srt_ts: str) -> str:
        h, m, s_ms = srt_ts.strip().split(":")
        s, ms = s_ms.split(",")
        cs = int(round(int(ms) / 10.0))
        if cs >= 100:
            cs = 99
        return f"{int(h)}:{m}:{s}.{cs:02d}"

    srt_text = srt_path.read_text(encoding="utf-8")
    ass_lines = [
        "[Script Info]",
        "ScriptType: v4.00+",
        "PlayResX: 1080",
        "PlayResY: 1920",
        "WrapStyle: 2",
        "ScaledBorderAndShadow: yes",
        "",
        "[V4+ Styles]",
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding",
        f"Style: Default,Meiryo,{font_size},&H00FFFFFF,&H000000FF,&H00000000,&H80000000,-1,0,0,0,100,100,0,0,1,5,2,2,30,30,{margin_v},1",
        "",
        "[Events]",
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text",
    ]

    for block in re.split(r"\r?\n\r?\n", srt_text.strip()):
        lines = block.splitlines()
        if len(lines) >= 3 and "-->" in lines[1]:
            st, en = lines[1].split("-->")
            text = r"\N".join(lines[2:])
            ass_lines.append(
                f"Dialogue: 0,{_to_ass_time(st)},{_to_ass_time(en)},Default,,0,0,0,,{text}"
            )

    ass_path.write_text("\n".join(ass_lines) + "\n", encoding="utf-8")


# ============================================================
# FFmpeg 1080x1920 縦型動画合成（完全ステージング経由）
# ============================================================
def render_vertical_video(
    clip_id: str,
    scene_cues: list[tuple[int, int, float]],
    line_durations: list[float],
    total_audio_sec: float,
    staged_header_png: Path,
    staged_wav: Path,
    staged_srt: Path,
    staged_mp4: Path,
    staging_dir: Path,
    source_video: Path = SOURCE_VIDEO,
    keep_staging: bool = False,
) -> float:
    """
    FFmpeg で 1080x1920 縦型動画をステージングディレクトリへ合成する。
    各 scene_cue の (line_start, line_end, source_start_sec) に従い、
    本編映像の該当シーンをナレーション尺に完全同期して連結・合成する。
    """
    if not source_video.exists():
        raise FileNotFoundError(f"本編ソース動画が見つかりません: {source_video}")

    if staged_mp4.exists():
        staged_mp4.unlink()

    temp_ass = staging_dir / f"_{clip_id}_render.ass"
    srt_to_ass(staged_srt, temp_ass, margin_v=SUBTITLE_MARGIN_V, font_size=SUBTITLE_FONT_SIZE)

    video_pad_sec = total_audio_sec + 0.15

    # 各映像セグメントの (source_start_sec, duration_sec) を算出
    segments: list[tuple[float, float]] = []
    for idx, (start_i, end_i, src_start) in enumerate(scene_cues):
        seg_dur = sum(line_durations[start_i:end_i])
        if idx == len(scene_cues) - 1:
            # 最終セグメントには -shortest で綺麗に収まるよう微小余白を付与
            seg_dur += 0.25
        segments.append((src_start, seg_dur))

    # FFmpeg 入力構築:
    #   input 0: 背景キャンバス (1080x1920 #1E2229 30fps)
    #   input 1: 上部見出し PNG
    #   input 2: VOICEVOX 音声 WAV
    #   input 3..3+K-1: raw_screen.mp4 の各シーン切り出し区間（高速シーク）
    cmd: list[str] = [
        "ffmpeg", "-y",
        "-f", "lavfi", "-i", f"color=c={BG_HEX}:s=1080x1920:r=30:d={video_pad_sec:.3f}",
        "-i", str(staged_header_png),
        "-i", str(staged_wav),
    ]
    for src_start, seg_dur in segments:
        cmd.extend(["-ss", f"{src_start:.3f}", "-t", f"{seg_dur:.3f}", "-i", str(source_video)])

    # 各シーンを 30fps / 1080x608 / setsar=1 に正規化して連結
    filter_parts: list[str] = []
    concat_labels: list[str] = []
    for k in range(len(segments)):
        in_idx = 3 + k
        lbl = f"s{k}"
        filter_parts.append(
            f"[{in_idx}:v]fps=30,scale=1080:608:flags=lanczos,setsar=1,setpts=PTS-STARTPTS[{lbl}]"
        )
        concat_labels.append(f"[{lbl}]")

    if len(segments) == 1:
        filter_parts.append(f"{concat_labels[0]}copy[vid]")
    else:
        filter_parts.append(
            f"{''.join(concat_labels)}concat=n={len(segments)}:v=1:a=0[vid]"
        )

    filter_parts.append(f"[0:v][1:v]overlay=0:{HEADER_Y}[bg1]")
    filter_parts.append(f"[bg1][vid]overlay=0:{VIDEO_Y}[bg2]")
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

    seg_summary = ", ".join(f"{st:.1f}s({d:.1f}s)" for st, d in segments)
    print(f"  [4/4] FFmpeg 合成開始 (staging: {staged_mp4.name}) | シーン区間: {seg_summary}")
    try:
        subprocess.run(
            cmd,
            cwd=str(staging_dir),
            check=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            text=True,
        )
    except subprocess.CalledProcessError as e:
        print(e.stderr, file=sys.stderr)
        raise
    finally:
        if (not keep_staging) and temp_ass.exists():
            temp_ass.unlink()

    return probe_duration(staged_mp4)


def move_from_staging(src: Path, dst: Path, clip_id: str) -> None:
    """安全ガードを確認の上、ステージングから最終出力先へ移動する。"""
    assert_safe_target(clip_id, dst)
    dst.parent.mkdir(parents=True, exist_ok=True)
    if dst.exists():
        dst.unlink()
    shutil.move(str(src), str(dst))


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="歯科AIラボ Ep2 縦型ショート動画（short4〜short6）自動生成スクリプト"
    )
    parser.add_argument(
        "--clips",
        nargs="+",
        default=None,
        help="生成対象 clip_id を指定（省略時は short4 short5 short6 すべて）",
    )
    parser.add_argument(
        "--source-video",
        type=Path,
        default=SOURCE_VIDEO,
        help=f"本編ソース映像パス（読み取り専用・既定: {SOURCE_VIDEO}）",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=SHORTS_DIR,
        help=f"最終配置ディレクトリ（既定: {SHORTS_DIR}）",
    )
    parser.add_argument(
        "--staging-dir",
        type=Path,
        default=DEFAULT_STAGING_DIR,
        help=f"ステージングディレクトリ（既定: {DEFAULT_STAGING_DIR}）",
    )
    parser.add_argument(
        "--voicevox-url",
        type=str,
        default=VOICEVOX_URL,
        help=f"VOICEVOX API URL（既定: {VOICEVOX_URL}）",
    )
    parser.add_argument(
        "--voicevox-timeout",
        type=int,
        default=60,
        help="VOICEVOX 自動起動後の疎通待機最大秒数（既定: 60）",
    )
    parser.add_argument(
        "--keep-staging",
        action="store_true",
        help="ステージング内の中間WAVおよびASSを削除せずに残す",
    )
    parser.add_argument(
        "--close-after",
        action="store_true",
        help="本スクリプトで自動起動した VOICEVOX を処理終了後に終了する",
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    check_ffmpeg_tools()

    if not args.source_video.exists():
        print(f"[ERROR] 本編ソース映像が見つかりません: {args.source_video}", file=sys.stderr)
        sys.exit(1)

    target_clips = CLIPS
    if args.clips:
        wanted = set(args.clips)
        target_clips = [c for c in CLIPS if c["clip_id"] in wanted]
        if not target_clips:
            print(f"[ERROR] 指定された clip_id が見つかりません: {args.clips}", file=sys.stderr)
            sys.exit(1)

    args.staging_dir.mkdir(parents=True, exist_ok=True)
    args.output_dir.mkdir(parents=True, exist_ok=True)

    # VOICEVOX 自動起動＆疎通待機（未起動状態からでも完全自動実行可能）
    vv_version, spawned_vv = ensure_voicevox_running(
        base_url=args.voicevox_url,
        timeout=args.voicevox_timeout,
    )
    print(
        f"[INFO] 準備完了: VOICEVOX={vv_version}, speaker={SPEAKER_ID}, "
        f"speedScale={SPEED_SCALE}, staging={args.staging_dir}"
    )

    results: list[tuple[str, Path, float, float]] = []
    try:
        for clip in target_clips:
            clip_id = clip["clip_id"]
            if clip_id in PROTECTED_CLIP_IDS:
                raise ValueError(f"保護対象 clip_id は実行できません: {clip_id}")

            print(f"\n==================== {clip_id} ({clip['title']}) ====================")

            # ステージングパス（すべて Downloads\shorts_ep2_staging に書き出し）
            staged_header = args.staging_dir / f"{clip_id}_header.png"
            staged_wav = args.staging_dir / f"{clip_id}.wav"
            staged_srt = args.staging_dir / f"{clip_id}.srt"
            staged_mp4 = args.staging_dir / f"{clip_id}_vertical.mp4"

            # 最終配置パス
            final_header = args.output_dir / f"{clip_id}_header.png"
            final_wav = args.output_dir / f"{clip_id}.wav"
            final_srt = args.output_dir / f"{clip_id}.srt"
            final_mp4 = args.output_dir / f"{clip_id}_vertical.mp4"

            # 1. 上部見出し PNG 生成
            create_header_png(staged_header, clip["header_sub"], clip["header_main"])

            # 2 & 3. VOICEVOX 音声合成 ＋ 実測 SRT 生成
            total_wav_sec, line_durations = build_audio_and_srt(
                clip_id=clip_id,
                lines=clip["lines"],
                staging_dir=args.staging_dir,
                staged_wav=staged_wav,
                staged_srt=staged_srt,
                base_url=args.voicevox_url,
                keep_staging=args.keep_staging,
            )

            # 4. FFmpeg 縦型動画合成
            render_vertical_video(
                clip_id=clip_id,
                scene_cues=clip["scene_cues"],
                line_durations=line_durations,
                total_audio_sec=total_wav_sec,
                staged_header_png=staged_header,
                staged_wav=staged_wav,
                staged_srt=staged_srt,
                staged_mp4=staged_mp4,
                staging_dir=args.staging_dir,
                source_video=args.source_video,
                keep_staging=args.keep_staging,
            )

            # 5. ステージングから最終出力先へ安全に移動
            move_from_staging(staged_header, final_header, clip_id)
            move_from_staging(staged_wav, final_wav, clip_id)
            move_from_staging(staged_srt, final_srt, clip_id)
            move_from_staging(staged_mp4, final_mp4, clip_id)

            final_dur = probe_duration(final_mp4)
            size_mb = final_mp4.stat().st_size / (1024 * 1024)
            print(f"  [DONE] 配置完了: {final_mp4} (総尺: {final_dur:.3f}秒 / サイズ: {size_mb:.2f} MB)")
            results.append((clip_id, final_mp4, final_dur, size_mb))
    finally:
        if args.close_after and spawned_vv is not None:
            try:
                spawned_vv.terminate()
                print("[INFO] --close-after 指定により自動起動した VOICEVOX を終了しました。")
            except Exception:
                pass

    print("\n==================== Ep2 ショート動画 生成サマリー ====================")
    for clip_id, out_p, dur, mb in results:
        print(f"  - {clip_id}: {out_p} | 総尺={dur:.3f}秒 | サイズ={mb:.2f} MB")


if __name__ == "__main__":
    main()
