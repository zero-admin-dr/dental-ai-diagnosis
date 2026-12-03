r"""
第1回本編動画から縦型ショート動画（short1_vertical.mp4）を自動生成するスクリプト

出力先: C:\zero_admin_dr\shorts\
  - header.png          : 1080x420 上部見出し画像
  - short1.wav          : VOICEVOX 合成ナレーション音声
  - short1.srt          : ffprobe 実測タイムコード付き字幕
  - short1_vertical.mp4 : 1080x1920 縦型ショート完成動画
"""

import json
import os
import re
import shutil
import subprocess
import time
import urllib.parse
import urllib.request
import wave
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont

# ============================================================
# 設定
# ============================================================
SHORTS_DIR = Path(__file__).resolve().parent
SOURCE_VIDEO = SHORTS_DIR.parent / "youtube_ep1_complete.mp4"

# 本編動画内で「DEMO ① 臨床・説明部署（匿名カルテメモ3行からの自動出力プレビュー）」
# の画面に切り替わる正確な開始位置（00:02:04 / 124秒〜179秒の55秒間表示）
START_SEC = 124

# VOICEVOX 設定（第1回本編動画 .vvproj と同一設定）
VOICEVOX_URL = "http://127.0.0.1:50021"
SPEAKER_ID = 13      # 青山龍星（ノーマル）
SPEED_SCALE = 1.08

# 出力ファイル
HEADER_PNG = SHORTS_DIR / "header.png"
WAV_PATH = SHORTS_DIR / "short1.wav"
SRT_PATH = SHORTS_DIR / "short1.srt"
OUTPUT_MP4 = SHORTS_DIR / "short1_vertical.mp4"

# Windows セキュリティ「コントロールされたフォルダーアクセス」回避用の一時出力先
DOWNLOADS_DIR = Path(os.environ["USERPROFILE"]) / "Downloads"
TEMP_MP4 = DOWNLOADS_DIR / "short1_vertical_tmp.mp4"

# ナレーション＆字幕テキスト
LINES = [
    "診療後の書類作成、\nまだ1件ずつ手打ちしていますか？",
    "実際に画面で見せます。",
    "やることは、カルテの略語メモを\n3行貼るだけです。",
    "院内の料金表と保証規定を\n読み込んだAIが、",
    "算定チェック・治療計画・見積書・\n3日後フォローまで一括生成します。",
    "院長がやるのは、朝15分で\n中身を確認して承認するだけ。",
    "プロンプト設計と全体像は\n本編動画で公開しています。",
    "プロフィールのリンクから\nロードマップも無料配布中です。",
]

# 上部見出しテキスト・配色
BG_HEX = "#1E2229"
BG_RGB = (30, 34, 41)
SUB_TEXT = "【現役歯科医師の実演】カルテ略語3行から"
SUB_RGB = (16, 185, 129)       # #10B981
MAIN_TEXT = "30秒で3書類を一括生成"
MAIN_RGB = (255, 255, 255)     # #FFFFFF

FONT_BOLD_CANDIDATES = [
    r"C:\Windows\Fonts\BIZ-UDGothicB.ttc",
    r"C:\Windows\Fonts\meiryob.ttc",
    r"C:\Windows\Fonts\YuGothB.ttc",
    r"C:\Windows\Fonts\msgothic.ttc",
]


def load_bold_font(size: int) -> ImageFont.FreeTypeFont:
    for path in FONT_BOLD_CANDIDATES:
        if Path(path).exists():
            try:
                return ImageFont.truetype(path, size=size)
            except OSError:
                continue
    return ImageFont.load_default()


def create_header_png(out_path: Path) -> None:
    """1080x420 の上部見出し PNG を生成する"""
    width, height = 1080, 420
    img = Image.new("RGB", (width, height), BG_RGB)
    draw = ImageDraw.Draw(img)

    font_sub = load_bold_font(42)
    font_main = load_bold_font(78)

    # テキストサイズ計測
    sub_bbox = draw.textbbox((0, 0), SUB_TEXT, font=font_sub)
    sub_w = sub_bbox[2] - sub_bbox[0]
    sub_h = sub_bbox[3] - sub_bbox[1]

    main_bbox = draw.textbbox((0, 0), MAIN_TEXT, font=font_main)
    main_w = main_bbox[2] - main_bbox[0]
    main_h = main_bbox[3] - main_bbox[1]

    gap = 38
    bar_gap = 34
    bar_h = 6
    total_h = sub_h + gap + main_h + bar_gap + bar_h
    top_y = (height - total_h) / 2

    # サブ見出し（中央揃え）
    sub_x = (width - sub_w) / 2 - sub_bbox[0]
    sub_y = top_y - sub_bbox[1]
    draw.text((sub_x, sub_y), SUB_TEXT, font=font_sub, fill=SUB_RGB)

    # メイン見出し（中央揃え）
    main_x = (width - main_w) / 2 - main_bbox[0]
    main_y = top_y + sub_h + gap - main_bbox[1]
    draw.text((main_x, main_y), MAIN_TEXT, font=font_main, fill=MAIN_RGB)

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
    print(f"[1/4] 上部見出しPNG生成完了: {out_path} ({width}x{height})")


VOICEVOX_EXE_CANDIDATES = [
    Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "VOICEVOX" / "VOICEVOX.exe",
    Path(r"C:\Program Files\VOICEVOX\VOICEVOX.exe"),
]


def check_voicevox(auto_start: bool = True, timeout_sec: int = 60) -> str:
    """VOICEVOX API の疎通確認（未起動なら自動起動して待機）"""
    def _ping() -> str | None:
        try:
            with urllib.request.urlopen(f"{VOICEVOX_URL}/version", timeout=2) as resp:
                return resp.read().decode("utf-8").strip().strip('"')
        except Exception:
            return None

    version = _ping()
    if version:
        return version

    if auto_start:
        for exe in VOICEVOX_EXE_CANDIDATES:
            if exe.exists():
                print(f"      VOICEVOX が未起動のため自動起動します: {exe}")
                subprocess.Popen([str(exe)])
                deadline = time.time() + timeout_sec
                while time.time() < deadline:
                    time.sleep(2)
                    version = _ping()
                    if version:
                        return version
                break

    raise RuntimeError(
        f"VOICEVOX API ({VOICEVOX_URL}) に接続できません。VOICEVOX を起動してから再実行してください。"
    )


def synthesize_line(text: str, out_wav: Path, speaker: int = SPEAKER_ID) -> None:
    """VOICEVOX API で1行分の音声を合成し WAV に保存"""
    speak_text = text.replace("\n", "")
    query_params = urllib.parse.urlencode({"text": speak_text, "speaker": speaker})
    req_q = urllib.request.Request(
        f"{VOICEVOX_URL}/audio_query?{query_params}",
        data=b"",
        method="POST",
    )
    with urllib.request.urlopen(req_q, timeout=30) as resp:
        query_data = json.loads(resp.read().decode("utf-8"))

    query_data["speedScale"] = SPEED_SCALE

    synth_params = urllib.parse.urlencode({"speaker": speaker})
    req_s = urllib.request.Request(
        f"{VOICEVOX_URL}/synthesis?{synth_params}",
        data=json.dumps(query_data, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req_s, timeout=60) as resp:
        wav_bytes = resp.read()

    out_wav.write_bytes(wav_bytes)


def probe_duration(media_path: Path) -> float:
    """ffprobe でメディアの実測秒数を取得"""
    cmd = [
        "ffprobe",
        "-v", "error",
        "-show_entries", "format=duration",
        "-of", "default=noprint_wrappers=1:nokey=1",
        str(media_path),
    ]
    res = subprocess.run(cmd, capture_output=True, text=True, check=True)
    return float(res.stdout.strip())


def fmt_srt_time(sec: float) -> str:
    """秒数を SRT タイムコード（HH:MM:SS,mmm）に変換"""
    ms = int(round(sec * 1000))
    h, rem = divmod(ms, 3_600_000)
    m, rem = divmod(rem, 60_000)
    s, ms = divmod(rem, 1_000)
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def build_audio_and_srt() -> float:
    """全行を VOICEVOX 合成 → ffprobe 実測 → short1.wav & short1.srt 生成"""
    version = check_voicevox()
    print(f"[2/4] VOICEVOX 接続確認OK (version={version}, speaker={SPEAKER_ID}, speedScale={SPEED_SCALE})")

    tmp_dir = SHORTS_DIR / "_tmp_wavs"
    tmp_dir.mkdir(parents=True, exist_ok=True)

    part_wavs: list[Path] = []
    durations: list[float] = []

    try:
        for idx, line in enumerate(LINES, 1):
            part_path = tmp_dir / f"line_{idx:02d}.wav"
            synthesize_line(line, part_path, speaker=SPEAKER_ID)
            dur = probe_duration(part_path)
            part_wavs.append(part_path)
            durations.append(dur)
            preview = line.replace("\n", " / ")
            print(f"      Line {idx}: {dur:5.3f}s | {preview}")

        # WAV 連結（フレーム単位で無劣化結合し、実測秒数と完全一致させる）
        with wave.open(str(part_wavs[0]), "rb") as w0:
            params = w0.getparams()

        with wave.open(str(WAV_PATH), "wb") as out_w:
            out_w.setnchannels(params.nchannels)
            out_w.setsampwidth(params.sampwidth)
            out_w.setframerate(params.framerate)
            for p in part_wavs:
                with wave.open(str(p), "rb") as pw:
                    out_w.writeframes(pw.readframes(pw.getnframes()))
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)

    # SRT 生成（実測秒数の累積タイムコード）
    cur = 0.0
    srt_blocks = []
    for idx, (line, dur) in enumerate(zip(LINES, durations), 1):
        start_ts = fmt_srt_time(cur)
        end_ts = fmt_srt_time(cur + dur)
        srt_blocks.append(f"{idx}\n{start_ts} --> {end_ts}\n{line}\n")
        cur += dur

    SRT_PATH.write_text("\n".join(srt_blocks), encoding="utf-8")

    total_wav_sec = probe_duration(WAV_PATH)
    print(f"[3/4] 音声＆字幕生成完了: {WAV_PATH.name} ({total_wav_sec:.3f}s), {SRT_PATH.name} (累積={cur:.3f}s)")
    return total_wav_sec


def srt_to_ass(srt_path: Path, ass_path: Path, margin_v: int = 360, font_size: int = 54) -> None:
    """
    short1.srt を 1080x1920 基準（PlayResX=1080, PlayResY=1920）の ASS に変換する。
    ※ libass は SRT 直接読み込み時に PlayResY=288 固定となるため、
      1080x1920 上で MarginV=360 を実ピクセル通り正確に描画するために変換する。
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
        f"Style: Default,Meiryo,{font_size},&H00FFFFFF,&H000000FF,&H00000000,&H80000000,-1,0,0,0,100,100,0,0,1,5,2,2,40,40,{margin_v},1",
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


def render_vertical_video(duration_sec: float) -> None:
    """FFmpeg で 1080x1920 縦型動画を合成（Downloads に一時出力→移動）"""
    if not SOURCE_VIDEO.exists():
        raise FileNotFoundError(f"本編動画が見つかりません: {SOURCE_VIDEO}")

    DOWNLOADS_DIR.mkdir(parents=True, exist_ok=True)
    if TEMP_MP4.exists():
        TEMP_MP4.unlink()

    temp_ass = SHORTS_DIR / "_short1_render.ass"
    srt_to_ass(SRT_PATH, temp_ass, margin_v=360, font_size=54)

    # 映像ストリームを音声よりわずかに長めに用意し -shortest で音声尺に正確に揃える
    video_pad_sec = duration_sec + 0.1

    filter_complex = (
        f"[1:v]scale=1080:608:flags=lanczos,setsar=1[vid];"
        f"[0:v][2:v]overlay=0:160[bg1];"
        f"[bg1][vid]overlay=0:656[bg2];"
        f"[bg2]ass={temp_ass.name}[vout]"
    )

    cmd = [
        "ffmpeg", "-y",
        "-f", "lavfi", "-i", f"color=c={BG_HEX}:s=1080x1920:r=30:d={video_pad_sec:.3f}",
        "-ss", str(START_SEC), "-t", f"{video_pad_sec:.3f}", "-i", str(SOURCE_VIDEO),
        "-i", str(HEADER_PNG),
        "-i", str(WAV_PATH),
        "-filter_complex", filter_complex,
        "-map", "[vout]",
        "-map", "3:a:0",
        "-c:v", "libx264",
        "-preset", "fast",
        "-crf", "18",
        "-pix_fmt", "yuv420p",
        "-c:a", "aac",
        "-b:a", "192k",
        "-movflags", "+faststart",
        "-shortest",
        str(TEMP_MP4),
    ]

    print(f"[4/4] FFmpeg 合成開始（一時出力先: {TEMP_MP4}）...")
    try:
        subprocess.run(cmd, cwd=str(SHORTS_DIR), check=True)
    finally:
        if temp_ass.exists():
            temp_ass.unlink()

    # Downloads から最終出力先へ移動
    if OUTPUT_MP4.exists():
        OUTPUT_MP4.unlink()
    shutil.move(str(TEMP_MP4), str(OUTPUT_MP4))

    final_dur = probe_duration(OUTPUT_MP4)
    size_mb = OUTPUT_MP4.stat().st_size / (1024 * 1024)
    print(f"✅ 縦型ショート動画が完成しました: {OUTPUT_MP4}")
    print(f"   総尺: {final_dur:.3f}秒 / サイズ: {size_mb:.2f} MB / 切り出し開始: {START_SEC}秒")


def main() -> None:
    SHORTS_DIR.mkdir(parents=True, exist_ok=True)
    create_header_png(HEADER_PNG)
    total_sec = build_audio_and_srt()
    render_vertical_video(total_sec)


if __name__ == "__main__":
    main()
