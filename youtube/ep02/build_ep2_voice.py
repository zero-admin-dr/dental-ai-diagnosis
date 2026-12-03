#!/usr/bin/env python3
r"""
歯科AIラボ（@zero_admin_dr）第2回本編動画
VOICEVOX 音声合成 & タイムスタンプ付き SRT 字幕生成スクリプト

機能:
  1. VOICEVOX API (http://127.0.0.1:50021) の疎通確認
  2. script_ep2.txt を文単位に分割し、/audio_query -> /synthesis で各WAVを生成
  3. 各WAVの実測長からタイムスタンプを算出し ep2_subtitles.srt を生成
  4. ffmpeg concat で結合した ep2_voice_full.wav と ep2_subtitles.srt を
     %USERPROFILE%\Downloads\ep2_staging 経由で C:\zero_admin_dr\ep2\output へ安全に移動

設定方法:
  - コマンドライン引数: --speaker 3 --speed 1.08 など
  - 設定ファイル（任意）: 同ディレクトリの voice_config.json または --config で指定
    例: {"speaker": 3, "speed_scale": 1.08, "voicevox_url": "http://127.0.0.1:50021"}
    ※ コマンドライン引数が設定ファイルより優先されます。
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
from dataclasses import dataclass
from pathlib import Path


# ============================================================
# デフォルト設定
# ============================================================
BASE_DIR = Path(__file__).resolve().parent
DEFAULT_SCRIPT_PATH = BASE_DIR / "script_ep2.txt"
DEFAULT_CONFIG_PATH = BASE_DIR / "voice_config.json"
DEFAULT_OUTPUT_DIR = BASE_DIR / "output"
DEFAULT_STAGING_DIR = Path(os.environ.get("USERPROFILE", str(Path.home()))) / "Downloads" / "ep2_staging"

DEFAULT_VOICEVOX_URL = "http://127.0.0.1:50021"
DEFAULT_SPEAKER = 13  # 青山龍星（ノーマル・第1回と統一）
DEFAULT_SPEED_SCALE = 1.08
DEFAULT_SENTENCE_PAUSE_SEC = 0.15
DEFAULT_PARAGRAPH_PAUSE_SEC = 0.45

VOICE_OUTPUT_NAME = "ep2_voice_full.wav"
SRT_OUTPUT_NAME = "ep2_subtitles.srt"

VOICEVOX_EXE_CANDIDATES = [
    os.path.expandvars(r"%LOCALAPPDATA%\Programs\VOICEVOX\VOICEVOX.exe"),
    r"C:\Program Files\VOICEVOX\VOICEVOX.exe",
    os.path.expandvars(r"%LOCALAPPDATA%\Programs\VOICEVOX\vv-engine\run.exe"),
    r"C:\Program Files\VOICEVOX\vv-engine\run.exe",
]


@dataclass
class Segment:
    index: int
    text: str
    paragraph_index: int
    is_paragraph_end: bool


def load_config(config_path: Path | None) -> dict:
    """任意の設定ファイル（JSON）を読み込む。存在しない場合は空辞書を返す。"""
    if config_path is None:
        if DEFAULT_CONFIG_PATH.exists():
            config_path = DEFAULT_CONFIG_PATH
        else:
            return {}
    if not config_path.exists():
        raise FileNotFoundError(f"設定ファイルが見つかりません: {config_path}")
    with config_path.open("r", encoding="utf-8") as f:
        data = json.load(f)
    if not isinstance(data, dict):
        raise ValueError(f"設定ファイルはJSONオブジェクト形式で記述してください: {config_path}")
    return data


def check_ffmpeg() -> str:
    """ffmpeg の存在を確認し実行パスを返す。"""
    ffmpeg_path = shutil.which("ffmpeg")
    if not ffmpeg_path:
        print(
            "[ERROR] ffmpeg が見つかりません。PATH に ffmpeg を追加してから再実行してください。",
            file=sys.stderr,
        )
        sys.exit(1)
    return ffmpeg_path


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
    base_url: str = DEFAULT_VOICEVOX_URL,
    timeout: int = 45,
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
            print(f"[OK] VOICEVOX Engine 自動起動＆疎通確認完了 ({elapsed:.1f}s, version={version}, url={base_url})", flush=True)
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


def split_script_to_segments(script_text: str) -> list[Segment]:
    """
    台本テキストを段落・文単位に分割する。
    空行を段落区切り、改行および句点（。！？）を文区切りとして扱う。
    """
    normalized = script_text.replace("\r\n", "\n").replace("\r", "\n").strip()
    raw_paragraphs = [p.strip() for p in re.split(r"\n\s*\n", normalized) if p.strip()]

    segments: list[Segment] = []
    seg_idx = 1

    for p_idx, para in enumerate(raw_paragraphs, start=1):
        para_sentences: list[str] = []
        for raw_line in para.split("\n"):
            line = raw_line.strip()
            if not line:
                continue
            # 句点・感嘆符・疑問符（直後の閉じ括弧を含む）で文単位に分割
            parts = re.findall(r"[^。！？!?]+[。！？!?]*[」』）\)]*", line)
            for part in parts:
                cleaned = part.strip()
                if cleaned:
                    para_sentences.append(cleaned)

        for i, sent in enumerate(para_sentences):
            segments.append(
                Segment(
                    index=seg_idx,
                    text=sent,
                    paragraph_index=p_idx,
                    is_paragraph_end=(i == len(para_sentences) - 1),
                )
            )
            seg_idx += 1

    return segments


def synthesize_voicevox(
    base_url: str,
    text: str,
    speaker: int,
    speed_scale: float,
    out_wav: Path,
) -> None:
    """VOICEVOX API (/audio_query -> /synthesis) で1セグメントの音声を合成して保存する。"""
    base = base_url.rstrip("/")

    query_params = urllib.parse.urlencode({"text": text, "speaker": speaker})
    req_query = urllib.request.Request(
        f"{base}/audio_query?{query_params}",
        data=b"",
        method="POST",
    )
    with urllib.request.urlopen(req_query, timeout=30) as resp:
        query_data = json.loads(resp.read().decode("utf-8"))

    query_data["speedScale"] = speed_scale

    synth_params = urllib.parse.urlencode({"speaker": speaker})
    req_synth = urllib.request.Request(
        f"{base}/synthesis?{synth_params}",
        data=json.dumps(query_data, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req_synth, timeout=120) as resp:
        wav_bytes = resp.read()

    out_wav.write_bytes(wav_bytes)


def get_wav_duration_and_params(wav_path: Path) -> tuple[float, wave._wave_params]:
    """WAVファイルの正確な再生秒数とフォーマットパラメータを取得する。"""
    with wave.open(str(wav_path), "rb") as wf:
        params = wf.getparams()
        duration = params.nframes / float(params.framerate)
    return duration, params


def create_silence_wav(
    out_wav: Path,
    duration_sec: float,
    params: wave._wave_params,
) -> float:
    """指定WAVパラメータと完全に一致する無音WAVを生成し、実測秒数を返す。"""
    nframes = int(round(duration_sec * params.framerate))
    frame_bytes = b"\x00" * (params.nchannels * params.sampwidth)
    with wave.open(str(out_wav), "wb") as wf:
        wf.setnchannels(params.nchannels)
        wf.setsampwidth(params.sampwidth)
        wf.setframerate(params.framerate)
        wf.writeframes(frame_bytes * nframes)
    return nframes / float(params.framerate)


def format_srt_timestamp(seconds: float) -> str:
    """秒数を SRT 形式 (HH:MM:SS,mmm) に変換する。"""
    total_ms = max(0, int(round(seconds * 1000)))
    hours, rem = divmod(total_ms, 3_600_000)
    minutes, rem = divmod(rem, 60_000)
    secs, ms = divmod(rem, 1_000)
    return f"{hours:02d}:{minutes:02d}:{secs:02d},{ms:03d}"


def format_mmss(seconds: float) -> str:
    """秒数を MM:SS.mmm 形式に変換する。"""
    minutes, rem = divmod(seconds, 60.0)
    return f"{int(minutes):02d}:{rem:06.3f}"


def concat_wavs_with_ffmpeg(
    ffmpeg_path: str,
    wav_list: list[Path],
    concat_list_path: Path,
    output_wav_path: Path,
) -> None:
    """ffmpeg concat demuxer で WAV ファイル群を無劣化結合する。"""
    lines = []
    for p in wav_list:
        escaped = p.resolve().as_posix().replace("'", r"'\''")
        lines.append(f"file '{escaped}'")
    concat_list_path.write_text("\n".join(lines) + "\n", encoding="utf-8")

    cmd = [
        ffmpeg_path,
        "-y",
        "-f", "concat",
        "-safe", "0",
        "-i", str(concat_list_path),
        "-c", "copy",
        str(output_wav_path),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.returncode != 0:
        print("[ERROR] ffmpeg concat に失敗しました:", file=sys.stderr)
        print(proc.stderr, file=sys.stderr)
        sys.exit(proc.returncode)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="歯科AIラボ Ep2 VOICEVOX音声 & SRT字幕生成スクリプト"
    )
    parser.add_argument("--config", type=Path, default=None, help="JSON設定ファイルパス（任意）")
    parser.add_argument("--script", type=Path, default=None, help=f"台本テキストパス（既定: {DEFAULT_SCRIPT_PATH}）")
    parser.add_argument("--output-dir", type=Path, default=None, help=f"最終出力ディレクトリ（既定: {DEFAULT_OUTPUT_DIR}）")
    parser.add_argument("--staging-dir", type=Path, default=None, help=f"一時出力ディレクトリ（既定: {DEFAULT_STAGING_DIR}）")
    parser.add_argument("--url", type=str, default=None, help=f"VOICEVOX API URL（既定: {DEFAULT_VOICEVOX_URL}）")
    parser.add_argument("--speaker", type=int, default=None, help=f"VOICEVOX speaker ID（既定: {DEFAULT_SPEAKER}）")
    parser.add_argument("--speed", type=float, default=None, help=f"話速 speedScale（既定: {DEFAULT_SPEED_SCALE}）")
    parser.add_argument(
        "--sentence-pause",
        type=float,
        default=None,
        help=f"文間の無音秒数（既定: {DEFAULT_SENTENCE_PAUSE_SEC}）",
    )
    parser.add_argument(
        "--paragraph-pause",
        type=float,
        default=None,
        help=f"段落間の無音秒数（既定: {DEFAULT_PARAGRAPH_PAUSE_SEC}）",
    )
    parser.add_argument(
        "--keep-staging",
        action="store_true",
        help="ステージング内の中間WAVおよびconcatリストを削除せずに残す",
    )
    parser.add_argument(
        "--voicevox-timeout",
        type=int,
        default=45,
        help="VOICEVOX 自動起動後の疎通待機最大秒数（既定: 45）",
    )
    parser.add_argument(
        "--close-after",
        action="store_true",
        help="本スクリプトで自動起動した VOICEVOX を処理終了後に終了する（既定: 常駐維持）",
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    cfg = load_config(args.config)

    script_path = args.script or Path(cfg.get("script_path", DEFAULT_SCRIPT_PATH))
    output_dir = args.output_dir or Path(cfg.get("output_dir", DEFAULT_OUTPUT_DIR))
    staging_dir = args.staging_dir or Path(cfg.get("staging_dir", DEFAULT_STAGING_DIR))
    voicevox_url = args.url or str(cfg.get("voicevox_url", DEFAULT_VOICEVOX_URL))
    speaker = args.speaker if args.speaker is not None else int(cfg.get("speaker", DEFAULT_SPEAKER))
    speed_scale = args.speed if args.speed is not None else float(cfg.get("speed_scale", DEFAULT_SPEED_SCALE))
    sentence_pause = (
        args.sentence_pause
        if args.sentence_pause is not None
        else float(cfg.get("sentence_pause_sec", DEFAULT_SENTENCE_PAUSE_SEC))
    )
    paragraph_pause = (
        args.paragraph_pause
        if args.paragraph_pause is not None
        else float(cfg.get("paragraph_pause_sec", DEFAULT_PARAGRAPH_PAUSE_SEC))
    )

    # 1. 事前チェック（台本・ffmpeg・VOICEVOX疎通）
    if not script_path.exists():
        print(f"[ERROR] 台本ファイルが見つかりません: {script_path}", file=sys.stderr)
        sys.exit(1)

    ffmpeg_path = check_ffmpeg()
    vv_version, spawned_vv = ensure_voicevox_running(
        base_url=voicevox_url,
        timeout=args.voicevox_timeout,
    )
    print(f"[INFO] 設定: version={vv_version}, speaker={speaker}, speedScale={speed_scale}, sentence_pause={sentence_pause}s, paragraph_pause={paragraph_pause}s")

    try:
        # 2. 台本分割
        script_text = script_path.read_text(encoding="utf-8")
        segments = split_script_to_segments(script_text)
        if not segments:
            print(f"[ERROR] 台本に読み上げ対象テキストがありません: {script_path}", file=sys.stderr)
            sys.exit(1)
        print(f"[INFO] 台本読み込み完了: {len(segments)} セグメント（{segments[-1].paragraph_index} 段落）")

        # 3. ステージング領域を準備（Controlled Folder Access 対策）
        parts_dir = staging_dir / "parts"
        if parts_dir.exists():
            shutil.rmtree(parts_dir)
        parts_dir.mkdir(parents=True, exist_ok=True)
        output_dir.mkdir(parents=True, exist_ok=True)

        staged_wav = staging_dir / VOICE_OUTPUT_NAME
        staged_srt = staging_dir / SRT_OUTPUT_NAME
        concat_list_path = staging_dir / "concat_list.txt"

        # 4. 各セグメントを合成・長さ計測
        seg_wavs: list[Path] = []
        seg_durations: list[float] = []
        wav_params: wave._wave_params | None = None

        for seg in segments:
            part_wav = parts_dir / f"seg_{seg.index:03d}.wav"
            synthesize_voicevox(
                base_url=voicevox_url,
                text=seg.text,
                speaker=speaker,
                speed_scale=speed_scale,
                out_wav=part_wav,
            )
            dur, params = get_wav_duration_and_params(part_wav)
            if wav_params is None:
                wav_params = params
            seg_wavs.append(part_wav)
            seg_durations.append(dur)
            preview = seg.text if len(seg.text) <= 40 else seg.text[:40] + "…"
            print(f"  [{seg.index:02d}/{len(segments):02d}] {dur:5.3f}s | {preview}")

        assert wav_params is not None

        # 5. 無音WAV生成 & concat リスト・SRT組み立て
        silence_sentence_wav: Path | None = None
        silence_sentence_actual = 0.0
        if sentence_pause > 0:
            silence_sentence_wav = parts_dir / "silence_sentence.wav"
            silence_sentence_actual = create_silence_wav(silence_sentence_wav, sentence_pause, wav_params)

        silence_paragraph_wav: Path | None = None
        silence_paragraph_actual = 0.0
        if paragraph_pause > 0:
            silence_paragraph_wav = parts_dir / "silence_paragraph.wav"
            silence_paragraph_actual = create_silence_wav(silence_paragraph_wav, paragraph_pause, wav_params)

        concat_files: list[Path] = []
        srt_blocks: list[str] = []
        cursor = 0.0

        for idx, (seg, part_wav, dur) in enumerate(zip(segments, seg_wavs, seg_durations)):
            start_ts = format_srt_timestamp(cursor)
            end_ts = format_srt_timestamp(cursor + dur)
            srt_blocks.append(f"{seg.index}\n{start_ts} --> {end_ts}\n{seg.text}\n")

            concat_files.append(part_wav)
            cursor += dur

            is_last = idx == len(segments) - 1
            if not is_last:
                if seg.is_paragraph_end and silence_paragraph_wav is not None:
                    concat_files.append(silence_paragraph_wav)
                    cursor += silence_paragraph_actual
                elif (not seg.is_paragraph_end) and silence_sentence_wav is not None:
                    concat_files.append(silence_sentence_wav)
                    cursor += silence_sentence_actual

        # 6. ffmpeg concat で音声結合 & SRT をステージング領域へ書き出し
        concat_wavs_with_ffmpeg(ffmpeg_path, concat_files, concat_list_path, staged_wav)
        staged_srt.write_text("\n".join(srt_blocks), encoding="utf-8")

        actual_total_sec, _ = get_wav_duration_and_params(staged_wav)

        # 7. ステージング領域から最終出力ディレクトリへ shutil.move で移動
        final_wav = output_dir / VOICE_OUTPUT_NAME
        final_srt = output_dir / SRT_OUTPUT_NAME
        shutil.move(str(staged_wav), str(final_wav))
        shutil.move(str(staged_srt), str(final_srt))

        # 8. 中間ファイル整理
        if not args.keep_staging:
            shutil.rmtree(parts_dir, ignore_errors=True)
            if concat_list_path.exists():
                concat_list_path.unlink()

        print("")
        print("=" * 68)
        print("[DONE] Ep2 音声 & SRT字幕の生成が完了しました")
        print(f"  WAV出力  : {final_wav} ({final_wav.stat().st_size:,} bytes)")
        print(f"  SRT出力  : {final_srt} ({final_srt.stat().st_size:,} bytes)")
        print(f"  セグメント: {len(segments)} 件")
        print(f"  合計秒数 : {actual_total_sec:.3f} 秒 ({format_mmss(actual_total_sec)})")
        print(f"  累積計算 : {cursor:.3f} 秒 (差分 {abs(actual_total_sec - cursor):.4f} 秒)")
        print("=" * 68)
    finally:
        if args.close_after and spawned_vv is not None:
            try:
                spawned_vv.terminate()
                print("[INFO] --close-after 指定により自動起動した VOICEVOX を終了しました。")
            except Exception:
                pass


if __name__ == "__main__":
    main()
