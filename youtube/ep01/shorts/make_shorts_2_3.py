r"""
第1回本編動画から縦型切り抜き動画②（short2_vertical.mp4）と③（short3_vertical.mp4）を
連続で自動生成するスクリプト（make_short.py の仕組みを継承）

出力先: C:\zero_admin_dr\shorts\
  - short2_header.png / short2.wav / short2.srt / short2_vertical.mp4
  - short3_header.png / short3.wav / short3.srt / short3_vertical.mp4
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
# 共通設定（short1 からの引き継ぎ＋指定パラメータ）
# ============================================================
SHORTS_DIR = Path(__file__).resolve().parent
SOURCE_VIDEO = SHORTS_DIR.parent / "youtube_ep1_complete.mp4"

VOICEVOX_URL = "http://127.0.0.1:50021"
SPEAKER_ID = 13      # 青山龍星（ノーマル）
SPEED_SCALE = 1.12

# Windows セキュリティ「コントロールされたフォルダーアクセス」回避用の一時出力先
DOWNLOADS_DIR = Path(os.environ["USERPROFILE"]) / "Downloads"

# 配色・レイアウト
BG_HEX = "#1E2229"
BG_RGB = (30, 34, 41)
SUB_RGB = (16, 185, 129)       # #10B981
MAIN_RGB = (255, 255, 255)     # #FFFFFF
HEADER_Y = 160
VIDEO_Y = 656
SUBTITLE_MARGIN_V = 360

FONT_BOLD_CANDIDATES = [
    r"C:\Windows\Fonts\BIZ-UDGothicB.ttc",
    r"C:\Windows\Fonts\meiryob.ttc",
    r"C:\Windows\Fonts\YuGothB.ttc",
    r"C:\Windows\Fonts\msgothic.ttc",
]

VOICEVOX_EXE_CANDIDATES = [
    Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "VOICEVOX" / "VOICEVOX.exe",
    Path(r"C:\Program Files\VOICEVOX\VOICEVOX.exe"),
]

# ============================================================
# 切り抜き②・③ の定義
# ============================================================
CLIPS = [
    {
        "clip_id": "short2",
        # 本編動画で「ARCHITECTURE：『ひとりAI部署』を支える2つの仕組み
        # （医院コンテキスト文書で料金表・保証・説明トーンを固定化）」が表示される区間（73秒〜123秒）
        "start_sec": 74,
        "header_sub": "【歯科医師のAI活用】毎回プロンプトを打つと",
        "header_main": "逆に事務が増える理由",
        "lines": [
            "結論から言うと、AIに毎回\nゼロから指示を出しているうちは",
            "医院の事務は1分も減りません。",
            "自費料金表や保証期間、説明トーンを\n毎回入力する手間がかかるからです。",
            "ポイントは、医院の前提条件を\n事前にスキルとして固定化すること。",
            "カルテ略語3行を渡すだけで\n基準通りの書類が返ってきます。",
            "詳しい仕組みと実演デモは\nチャンネルの本編動画で解説中。",
            "プロフィールのリンクから\nAI自動化ロードマップも配布中です。",
        ],
    },
    {
        "clip_id": "short3",
        # 本編動画の冒頭〜全体像で「PARADIGM SHIFT：単発チャット vs ひとりAI部署
        # （毎朝7:30〜7:45の15分承認だけに集約）」が表示される区間（33秒〜72秒）
        "start_sec": 34,
        "header_sub": "【採用難の解決策】スタッフを1人増やす前に",
        "header_main": "朝15分の「ひとりAI部署」を作る",
        "lines": [
            "診療とマネジメントを抱えながら、\n事務作業まで自分で背負っていませんか？",
            "AIに100%丸投げする\n必要はありません。",
            "下書き・見積計算・フォロー文面は\nAIに任せ、人間は朝15分の承認だけ。",
            "この役割分担を作るだけで、\n教育や採用の負荷が大きく下がります。",
            "最初の一歩をまとめたロードマップと\n厳選プロンプト3選をLINEで無料配布中。",
            "まずは1つ目の業務から\n置き換えてみてください。",
        ],
    },
]


def load_bold_font(size: int) -> ImageFont.FreeTypeFont:
    for path in FONT_BOLD_CANDIDATES:
        if Path(path).exists():
            try:
                return ImageFont.truetype(path, size=size)
            except OSError:
                continue
    return ImageFont.load_default()


def fit_font(draw: ImageDraw.ImageDraw, text: str, max_size: int, max_width: int, min_size: int = 28) -> ImageFont.FreeTypeFont:
    """指定幅に収まる最大フォントサイズを自動決定する"""
    for sz in range(max_size, min_size - 1, -2):
        font = load_bold_font(sz)
        bbox = draw.textbbox((0, 0), text, font=font)
        if (bbox[2] - bbox[0]) <= max_width:
            return font
    return load_bold_font(min_size)


def create_header_png(out_path: Path, header_sub: str, header_main: str) -> None:
    """1080x420 の上部見出し PNG を生成する"""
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

    # サブ見出し（中央揃え）
    sub_x = (width - sub_w) / 2 - sub_bbox[0]
    sub_y = top_y - sub_bbox[1]
    draw.text((sub_x, sub_y), header_sub, font=font_sub, fill=SUB_RGB)

    # メイン見出し（中央揃え）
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
    print(f"  [1/4] 上部見出しPNG生成完了: {out_path.name} ({width}x{height})")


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
                print(f"VOICEVOX が未起動のため自動起動します: {exe}")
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


def synthesize_line(text: str, out_wav: Path, speaker: int = SPEAKER_ID, speed_scale: float = SPEED_SCALE) -> None:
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

    query_data["speedScale"] = speed_scale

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


def build_audio_and_srt(clip_id: str, lines: list[str], wav_path: Path, srt_path: Path) -> float:
    """全行を VOICEVOX 合成 → ffprobe 実測 → wav & srt 生成"""
    tmp_dir = SHORTS_DIR / f"_tmp_wavs_{clip_id}"
    tmp_dir.mkdir(parents=True, exist_ok=True)

    part_wavs: list[Path] = []
    durations: list[float] = []

    print(f"  [2/4] VOICEVOX 音声合成開始 (speaker={SPEAKER_ID}, speedScale={SPEED_SCALE})")
    try:
        for idx, line in enumerate(lines, 1):
            part_path = tmp_dir / f"line_{idx:02d}.wav"
            synthesize_line(line, part_path, speaker=SPEAKER_ID, speed_scale=SPEED_SCALE)
            dur = probe_duration(part_path)
            part_wavs.append(part_path)
            durations.append(dur)
            preview = line.replace("\n", " / ")
            print(f"        Line {idx}: {dur:5.3f}s | {preview}")

        with wave.open(str(part_wavs[0]), "rb") as w0:
            params = w0.getparams()

        with wave.open(str(wav_path), "wb") as out_w:
            out_w.setnchannels(params.nchannels)
            out_w.setsampwidth(params.sampwidth)
            out_w.setframerate(params.framerate)
            for p in part_wavs:
                with wave.open(str(p), "rb") as pw:
                    out_w.writeframes(pw.readframes(pw.getnframes()))
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)

    cur = 0.0
    srt_blocks = []
    for idx, (line, dur) in enumerate(zip(lines, durations), 1):
        start_ts = fmt_srt_time(cur)
        end_ts = fmt_srt_time(cur + dur)
        srt_blocks.append(f"{idx}\n{start_ts} --> {end_ts}\n{line}\n")
        cur += dur

    srt_path.write_text("\n".join(srt_blocks), encoding="utf-8")

    total_wav_sec = probe_duration(wav_path)
    print(f"  [3/4] 音声＆字幕生成完了: {wav_path.name} ({total_wav_sec:.3f}s), {srt_path.name} (累積={cur:.3f}s)")
    return total_wav_sec


def srt_to_ass(srt_path: Path, ass_path: Path, margin_v: int = SUBTITLE_MARGIN_V, font_size: int = 50) -> None:
    """
    SRT を 1080x1920 基準（PlayResX=1080, PlayResY=1920）の ASS に変換し、
    MarginV=360 を実ピクセル通りに描画する。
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


def render_vertical_video(
    clip_id: str,
    start_sec: int,
    duration_sec: float,
    header_png: Path,
    wav_path: Path,
    srt_path: Path,
    output_mp4: Path,
) -> tuple[float, float]:
    """FFmpeg で 1080x1920 縦型動画を合成（Downloads に一時出力→移動）"""
    if not SOURCE_VIDEO.exists():
        raise FileNotFoundError(f"本編動画が見つかりません: {SOURCE_VIDEO}")

    DOWNLOADS_DIR.mkdir(parents=True, exist_ok=True)
    temp_mp4 = DOWNLOADS_DIR / f"{clip_id}_vertical_tmp.mp4"
    if temp_mp4.exists():
        temp_mp4.unlink()

    temp_ass = SHORTS_DIR / f"_{clip_id}_render.ass"
    srt_to_ass(srt_path, temp_ass, margin_v=SUBTITLE_MARGIN_V, font_size=50)

    video_pad_sec = duration_sec + 0.1

    filter_complex = (
        f"[1:v]scale=1080:608:flags=lanczos,setsar=1[vid];"
        f"[0:v][2:v]overlay=0:{HEADER_Y}[bg1];"
        f"[bg1][vid]overlay=0:{VIDEO_Y}[bg2];"
        f"[bg2]ass={temp_ass.name}[vout]"
    )

    cmd = [
        "ffmpeg", "-y",
        "-f", "lavfi", "-i", f"color=c={BG_HEX}:s=1080x1920:r=30:d={video_pad_sec:.3f}",
        "-ss", str(start_sec), "-t", f"{video_pad_sec:.3f}", "-i", str(SOURCE_VIDEO),
        "-i", str(header_png),
        "-i", str(wav_path),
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
        str(temp_mp4),
    ]

    print(f"  [4/4] FFmpeg 合成開始（一時出力先: {temp_mp4}）...")
    try:
        subprocess.run(cmd, cwd=str(SHORTS_DIR), check=True, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
    except subprocess.CalledProcessError as e:
        print(e.stderr)
        raise
    finally:
        if temp_ass.exists():
            temp_ass.unlink()

    if output_mp4.exists():
        output_mp4.unlink()
    shutil.move(str(temp_mp4), str(output_mp4))

    final_dur = probe_duration(output_mp4)
    size_mb = output_mp4.stat().st_size / (1024 * 1024)
    print(f"  ✅ 完成: {output_mp4} (総尺: {final_dur:.3f}秒 / サイズ: {size_mb:.2f} MB / 開始: {start_sec}秒)")
    return final_dur, size_mb


def main() -> None:
    SHORTS_DIR.mkdir(parents=True, exist_ok=True)
    version = check_voicevox()
    print(f"VOICEVOX 接続確認OK (version={version}, speaker={SPEAKER_ID}, speedScale={SPEED_SCALE})")

    results = []
    for clip in CLIPS:
        clip_id = clip["clip_id"]
        print(f"\n==================== {clip_id} ====================")
        header_png = SHORTS_DIR / f"{clip_id}_header.png"
        wav_path = SHORTS_DIR / f"{clip_id}.wav"
        srt_path = SHORTS_DIR / f"{clip_id}.srt"
        output_mp4 = SHORTS_DIR / f"{clip_id}_vertical.mp4"

        create_header_png(header_png, clip["header_sub"], clip["header_main"])
        total_wav_sec = build_audio_and_srt(clip_id, clip["lines"], wav_path, srt_path)
        final_dur, size_mb = render_vertical_video(
            clip_id=clip_id,
            start_sec=clip["start_sec"],
            duration_sec=total_wav_sec,
            header_png=header_png,
            wav_path=wav_path,
            srt_path=srt_path,
            output_mp4=output_mp4,
        )
        results.append((clip_id, output_mp4, clip["start_sec"], final_dur, size_mb))

    print("\n==================== 連続生成サマリー ====================")
    for clip_id, out_p, st, dur, mb in results:
        print(f"  - {clip_id}: {out_p} | 総尺={dur:.3f}秒 | サイズ={mb:.2f} MB | start_sec={st}秒")


if __name__ == "__main__":
    main()
