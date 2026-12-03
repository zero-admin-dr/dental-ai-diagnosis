#!/usr/bin/env python3
r"""
歯科AIラボ（@zero_admin_dr）汎用動画制作パイプライン 共通ユーティリティ

主な機能:
  - ensure_voicevox_running: VOICEVOX Engine の稼働確認・未起動時の自動起動＆疎通待機
  - ensure_obs_running: OBS Studio (WebSocket) の稼働確認・OBS 33.x 残留 sentinel 自動削除・
                        bin\64bit cwd 指定起動・2秒初期化待機
  - stage_and_move: Windows「コントロールされたフォルダーアクセス」対策として
                    %USERPROFILE%\Downloads\dr_pipeline_staging 経由で生成物を書き出し、
                    目的の main / shorts フォルダへ安全に移動する共通ラッパー
  - 既存資産（C:\zero_admin_dr\youtube\ep01, C:\zero_admin_dr\youtube\ep02）への誤書き込み防止ガード
  - VOICEVOX 音声合成、WAV 計測・無音生成・結合、SRT/ASS 変換、episode_config.json バリデーション
"""

from __future__ import annotations

import json
import os
import re
import shutil
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
import wave
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Any


# ============================================================
# 共通定数（既存品質基準の継承）
# ============================================================
DEFAULT_STAGING_ROOT = (
    Path(os.environ.get("USERPROFILE", str(Path.home())))
    / "Downloads"
    / "dr_pipeline_staging"
)

DEFAULT_VOICEVOX_URL = "http://127.0.0.1:50021"
DEFAULT_SPEAKER_ID = 13      # 青山龍星（ノーマル）
DEFAULT_SPEED_SCALE = 1.08
DEFAULT_SENTENCE_PAUSE_SEC = 0.15
DEFAULT_PARAGRAPH_PAUSE_SEC = 0.45

DEFAULT_OBS_HOST = "127.0.0.1"
DEFAULT_OBS_PORT = 4455
DEFAULT_OBS_PASSWORD = os.environ.get("OBS_WS_PASSWORD", "Za7fAoDYaJ6HlRGh")
DEFAULT_HTTP_PORT = 8899

# 読み取り専用として保護する既存資産ルート（youtube/ep01, youtube/ep02）
REPO_ROOT = Path(__file__).resolve().parents[2]
YOUTUBE_ROOT = REPO_ROOT / "youtube"
PROTECTED_ROOTS = (
    (YOUTUBE_ROOT / "ep01").resolve(),
    (YOUTUBE_ROOT / "ep02").resolve(),
)

VOICEVOX_EXE_CANDIDATES = [
    os.path.expandvars(r"%LOCALAPPDATA%\Programs\VOICEVOX\VOICEVOX.exe"),
    r"C:\Program Files\VOICEVOX\VOICEVOX.exe",
    os.path.expandvars(r"%LOCALAPPDATA%\Programs\VOICEVOX\vv-engine\run.exe"),
    r"C:\Program Files\VOICEVOX\vv-engine\run.exe",
]

OBS_EXE_CANDIDATES = [
    r"C:\Program Files\obs-studio\bin\64bit\obs64.exe",
    r"C:\Program Files (x86)\obs-studio\bin\64bit\obs64.exe",
    os.path.expandvars(r"%LOCALAPPDATA%\Programs\obs-studio\bin\64bit\obs64.exe"),
]


# ============================================================
# 既存資産保護ガード
# ============================================================
def assert_not_protected_path(target_path: Path) -> None:
    """
    C:\\zero_admin_dr\\youtube\\ep01 および C:\\zero_admin_dr\\youtube\\ep02 配下への
    書き込み・移動・上書きを構造的に禁止する安全ガード。
    """
    resolved = target_path.resolve()
    for root in PROTECTED_ROOTS:
        if resolved == root or root in resolved.parents:
            raise PermissionError(
                f"既存資産保護ルール違反: 読み取り専用ディレクトリ配下への出力は禁止されています -> {resolved}"
            )


# ============================================================
# VOICEVOX 自動起動＆疎通確認（build_ep2_voice.py 継承）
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
        print(
            "【対処手順】VOICEVOX をインストール・起動するか、環境変数 VOICEVOX_PATH に実行ファイルパスを設定してください。",
            file=sys.stderr,
        )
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
# OBS Studio 自動起動＆WebSocket 疎通確認（record_ep2_obs.py 継承）
# ============================================================
def _check_tcp_port(host: str, port: int, timeout: float = 1.0) -> bool:
    """指定ホスト・ポートへの TCP 接続可否を確認する。"""
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def _find_obs_executable() -> str | None:
    """obs64.exe を候補パスおよび環境変数 OBS_PATH から探索する。"""
    for candidate in OBS_EXE_CANDIDATES:
        if candidate and os.path.isfile(candidate):
            return candidate

    env_path = os.environ.get("OBS_PATH", "").strip().strip('"')
    if env_path:
        expanded = os.path.expandvars(env_path)
        if os.path.isfile(expanded):
            return expanded
    return None


def _clear_stale_obs_sentinels() -> None:
    """
    OBS プロセス未起動時に残留している .sentinel/run_* を削除する。
    OBS 33.x 以降で前回異常終了時のセーフモード確認ダイアログにより
    WebSocket 起動が止まるのを防止する。
    """
    appdata = os.environ.get("APPDATA", "")
    if not appdata:
        return
    sentinel_dir = Path(appdata) / "obs-studio" / ".sentinel"
    if not sentinel_dir.is_dir():
        return
    for p in sentinel_dir.glob("run_*"):
        try:
            p.unlink()
        except OSError:
            pass


def _is_obs_process_running() -> bool:
    """obs64.exe プロセスが実行中か確認する。"""
    try:
        res = subprocess.run(
            ["tasklist", "/FI", "IMAGENAME eq obs64.exe", "/NH"],
            capture_output=True,
            text=True,
            timeout=5,
        )
        return "obs64.exe" in res.stdout.lower()
    except Exception:
        return False


def ensure_obs_running(
    host: str = DEFAULT_OBS_HOST,
    port: int = DEFAULT_OBS_PORT,
    timeout: int = 45,
) -> subprocess.Popen | None:
    """
    OBS Studio (WebSocket) の稼働を確認し、未起動であれば自動起動して接続可能になるまで待機する。
    ※ obs64.exe は作業ディレクトリが bin\\64bit でないと locale/en-US.ini エラーになるため
       必ず cwd=os.path.dirname(obs_exe) を指定して起動する。

    Returns:
        本関数で新規起動した場合は Popen オブジェクト、既に起動済みなら None
    """
    if _check_tcp_port(host, port, timeout=1.0):
        print(f"[OK] OBS Studio (WebSocket) は既に起動済みです ({host}:{port})")
        return None

    obs_exe = _find_obs_executable()
    if not obs_exe:
        print("=" * 68, file=sys.stderr)
        print("[ERROR] OBS Studio が未起動かつ obs64.exe が見つかりませんでした。", file=sys.stderr)
        print("  探索した候補パス:", file=sys.stderr)
        for cand in OBS_EXE_CANDIDATES:
            print(f"    - {cand}", file=sys.stderr)
        print("  フォールバック環境変数: OBS_PATH", file=sys.stderr)
        print(
            "【対処手順】OBS Studio をインストール・起動するか、環境変数 OBS_PATH に obs64.exe のパスを設定してください。",
            file=sys.stderr,
        )
        print("=" * 68, file=sys.stderr)
        sys.exit(1)

    if not _is_obs_process_running():
        _clear_stale_obs_sentinels()

    obs_cwd = os.path.dirname(obs_exe)
    print(f"[INFO] OBS Studio 未起動を検知。バックグラウンドで自動起動します: {obs_exe} (cwd={obs_cwd})", flush=True)
    creationflags = getattr(subprocess, "DETACHED_PROCESS", 0)
    proc = subprocess.Popen(
        [obs_exe],
        cwd=obs_cwd,
        creationflags=creationflags,
    )

    start_t = time.monotonic()
    deadline = start_t + timeout
    next_log = 5
    while time.monotonic() < deadline:
        time.sleep(1.0)
        if _check_tcp_port(host, port, timeout=0.8):
            elapsed = time.monotonic() - start_t
            print(
                f"[OK] OBS WebSocket TCP 疎通確認完了 ({elapsed:.1f}s, {host}:{port})。初期化完了のため 2 秒待機します...",
                flush=True,
            )
            time.sleep(2.0)
            return proc
        elapsed_int = int(time.monotonic() - start_t)
        if elapsed_int >= next_log:
            print(f"  OBS Studio 起動待機中... ({elapsed_int}s / {timeout}s)", flush=True)
            next_log = ((elapsed_int // 5) + 1) * 5

    print("=" * 68, file=sys.stderr)
    print(f"[ERROR] OBS Studio を起動しましたが {timeout} 秒以内に {host}:{port} へ接続できませんでした。", file=sys.stderr)
    print(f"  起動パス: {obs_exe}", file=sys.stderr)
    print(
        "  OBS の「ツール → WebSocket サーバー設定」でサーバーが有効・ポート 4455 になっているか確認してください。",
        file=sys.stderr,
    )
    print("=" * 68, file=sys.stderr)
    sys.exit(1)


# ============================================================
# ステージング経由出力の共通ラッパー（Controlled Folder Access 対策）
# ============================================================
def stage_and_move(
    build_fn: Callable[[Path], Any],
    final_dest_dir: Path | str,
    *,
    staging_root: Path = DEFAULT_STAGING_ROOT,
    job_name: str = "job",
    keep_staging: bool = False,
) -> list[Path]:
    """
    Windows「コントロールされたフォルダーアクセス」対策の共通ラッパー。

    1. %USERPROFILE%\\Downloads\\dr_pipeline_staging 配下に作業用サブディレクトリを作成
    2. build_fn(staging_dir) を呼び出し、すべての音声・画像・中間ファイル・最終MP4を
       staging_dir 内に書き出す
    3. build_fn が返した出力ファイル群を final_dest_dir へ shutil.move で安全に移動
    4. keep_staging=False の場合、作業用サブディレクトリを自動クリーンアップ

    build_fn の戻り値形式:
      - Path: 単一のステージング済みファイル -> final_dest_dir / path.name へ移動
      - dict[Path, str | Path]: {staged_src: dest_name_or_path}
      - Iterable[Path | tuple[Path, str | Path]]: 複数ファイル（または (src, dest) ペア）

    Returns:
        移動完了後の最終出力ファイル Path リスト
    """
    dest_dir = Path(final_dest_dir)
    assert_not_protected_path(dest_dir)

    safe_job = re.sub(r"[^A-Za-z0-9_.-]+", "_", job_name).strip("_") or "job"
    work_dir = Path(staging_root) / f"{safe_job}_{time.strftime('%Y%m%d_%H%M%S')}_{uuid.uuid4().hex[:6]}"
    work_dir.mkdir(parents=True, exist_ok=True)
    dest_dir.mkdir(parents=True, exist_ok=True)

    moved_paths: list[Path] = []
    try:
        produced = build_fn(work_dir)
        if produced is None:
            return []

        pairs: list[tuple[Path, Path]] = []
        if isinstance(produced, (str, Path)):
            src = Path(produced)
            pairs.append((src, dest_dir / src.name))
        elif isinstance(produced, dict):
            for k, v in produced.items():
                src = Path(k)
                dst_raw = Path(v)
                dst = dst_raw if dst_raw.is_absolute() else (dest_dir / dst_raw)
                pairs.append((src, dst))
        elif isinstance(produced, Iterable):
            for item in produced:
                if isinstance(item, tuple) and len(item) == 2:
                    src = Path(item[0])
                    dst_raw = Path(item[1])
                    dst = dst_raw if dst_raw.is_absolute() else (dest_dir / dst_raw)
                    pairs.append((src, dst))
                else:
                    src = Path(item)
                    pairs.append((src, dest_dir / src.name))
        else:
            raise TypeError(f"build_fn の戻り値型が未対応です: {type(produced)!r}")

        for src, dst in pairs:
            if not src.exists():
                raise FileNotFoundError(f"ステージング出力ファイルが見つかりません: {src}")
            assert_not_protected_path(dst)
            dst.parent.mkdir(parents=True, exist_ok=True)
            if dst.exists():
                dst.unlink()
            shutil.move(str(src), str(dst))
            moved_paths.append(dst)

        return moved_paths
    finally:
        if not keep_staging and work_dir.exists():
            shutil.rmtree(work_dir, ignore_errors=True)


# ============================================================
# FFmpeg / FFprobe ユーティリティ
# ============================================================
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


def check_ffprobe() -> str:
    """ffprobe の存在を確認し実行パスを返す。"""
    ffprobe_path = shutil.which("ffprobe")
    if not ffprobe_path:
        print(
            "[ERROR] ffprobe が見つかりません。PATH に ffprobe を追加してから再実行してください。",
            file=sys.stderr,
        )
        sys.exit(1)
    return ffprobe_path


def probe_duration(media_path: Path) -> float:
    """ffprobe でメディアの実測秒数を取得する。"""
    ffprobe = check_ffprobe()
    cmd = [
        ffprobe,
        "-v", "error",
        "-show_entries", "format=duration",
        "-of", "default=noprint_wrappers=1:nokey=1",
        str(media_path),
    ]
    res = subprocess.run(cmd, capture_output=True, text=True, check=True)
    return float(res.stdout.strip())


def probe_video_info(video_path: Path) -> str:
    """ffprobe で映像ストリーム概要を取得する。"""
    ffprobe = shutil.which("ffprobe")
    if not ffprobe:
        return "(ffprobe unavailable)"
    cmd = [
        ffprobe,
        "-v", "error",
        "-select_streams", "v:0",
        "-show_entries", "stream=codec_name,width,height,r_frame_rate:format=duration",
        "-of", "default=noprint_wrappers=1",
        str(video_path),
    ]
    res = subprocess.run(cmd, capture_output=True, text=True)
    return res.stdout.strip().replace("\n", " | ")


# ============================================================
# VOICEVOX 音声合成・WAV・SRT/ASS ユーティリティ
# ============================================================
@dataclass
class NarrationUnit:
    index: int
    chapter_index: int
    chapter_id: str
    chapter_title: str
    text: str
    is_paragraph_end: bool


def split_text_to_sentences(text: str) -> list[str]:
    """改行および句点（。！？）で読み上げ文単位に分割する。"""
    normalized = text.replace("\r\n", "\n").replace("\r", "\n").strip()
    sentences: list[str] = []
    for raw_line in normalized.split("\n"):
        line = raw_line.strip()
        if not line:
            continue
        parts = re.findall(r"[^。！？!?]+[。！？!?]*[」』）\)]*", line)
        for part in parts:
            cleaned = part.strip()
            if cleaned:
                sentences.append(cleaned)
    return sentences


def expand_narration_segments(narration_segments: list[Any]) -> list[NarrationUnit]:
    """
    episode_config.json の narration_segments 配列を文単位の NarrationUnit リストへ展開する。
    各要素は辞書（chapter_id, chapter_title, text または lines）または文字列をサポートする。
    """
    units: list[NarrationUnit] = []
    seg_idx = 1
    for ch_idx, item in enumerate(narration_segments, start=1):
        if isinstance(item, str):
            ch_id = f"ch{ch_idx:02d}"
            ch_title = f"チャプター {ch_idx}"
            raw_text = item
        elif isinstance(item, dict):
            ch_id = str(item.get("chapter_id") or f"ch{ch_idx:02d}")
            ch_title = str(item.get("chapter_title") or item.get("title") or f"チャプター {ch_idx}")
            if "lines" in item and isinstance(item["lines"], list):
                raw_text = "\n".join(str(x).strip() for x in item["lines"] if str(x).strip())
            else:
                raw_text = str(item.get("text", ""))
        else:
            continue

        paragraphs = [p.strip() for p in re.split(r"\n\s*\n", raw_text.replace("\r\n", "\n").strip()) if p.strip()]
        for p_i, para in enumerate(paragraphs):
            sents = split_text_to_sentences(para)
            for s_i, sent in enumerate(sents):
                is_end = (s_i == len(sents) - 1)
                units.append(
                    NarrationUnit(
                        index=seg_idx,
                        chapter_index=ch_idx,
                        chapter_id=ch_id,
                        chapter_title=ch_title,
                        text=sent,
                        is_paragraph_end=is_end,
                    )
                )
                seg_idx += 1
    return units


def synthesize_voicevox(
    base_url: str,
    text: str,
    speaker: int = DEFAULT_SPEAKER_ID,
    speed_scale: float = DEFAULT_SPEED_SCALE,
    out_wav: Path | None = None,
) -> bytes:
    """VOICEVOX API (/audio_query -> /synthesis) で1セグメントの音声を合成する。"""
    speak_text = text.replace("\n", "")
    base = base_url.rstrip("/")

    query_params = urllib.parse.urlencode({"text": speak_text, "speaker": speaker})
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

    if out_wav is not None:
        out_wav.write_bytes(wav_bytes)
    return wav_bytes


def get_wav_duration_and_params(wav_path: Path) -> tuple[float, wave._wave_params]:
    """WAV ファイルの正確な再生秒数とフォーマットパラメータを取得する。"""
    with wave.open(str(wav_path), "rb") as wf:
        params = wf.getparams()
        duration = params.nframes / float(params.framerate)
    return duration, params


def create_silence_wav(
    out_wav: Path,
    duration_sec: float,
    params: wave._wave_params,
) -> float:
    """指定 WAV パラメータと完全に一致する無音 WAV を生成し、実測秒数を返す。"""
    nframes = int(round(duration_sec * params.framerate))
    frame_bytes = b"\x00" * (params.nchannels * params.sampwidth)
    with wave.open(str(out_wav), "wb") as wf:
        wf.setnchannels(params.nchannels)
        wf.setsampwidth(params.sampwidth)
        wf.setframerate(params.framerate)
        wf.writeframes(frame_bytes * nframes)
    return nframes / float(params.framerate)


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


def srt_to_ass(
    srt_path: Path,
    ass_path: Path,
    margin_v: int = 360,
    font_size: int = 50,
    play_res_x: int = 1080,
    play_res_y: int = 1920,
) -> None:
    """
    SRT を 1080x1920 基準（PlayResX=1080, PlayResY=1920）の ASS に変換し、
    MarginV=360 を実ピクセル通りに描画する（build_ep2_shorts.py と完全同一スタイル）。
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
        f"PlayResX: {play_res_x}",
        f"PlayResY: {play_res_y}",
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
# 時刻パース & episode_config.json バリデーション
# ============================================================
def parse_time_to_seconds(val: float | int | str) -> float:
    """秒数または 'MM:SS(.ms)' / 'HH:MM:SS(.ms)' 形式を float 秒に変換する。"""
    if isinstance(val, (int, float)):
        return float(val)
    s = str(val).strip()
    if ":" not in s:
        return float(s)
    parts = [float(p) for p in s.split(":")]
    if len(parts) == 2:
        return parts[0] * 60.0 + parts[1]
    if len(parts) == 3:
        return parts[0] * 3600.0 + parts[1] * 60.0 + parts[2]
    raise ValueError(f"時刻フォーマットが不正です: {val!r}")


def parse_time_range(raw_range: Any) -> tuple[float, float]:
    """
    source_time_range を (start_sec, end_sec) に正規化する。
    対応形式:
      - {"start": 0, "end": 45} / {"start": "00:00", "end": "00:45"}
      - [0, 45] / ["00:00", "00:45"]
      - "00:00-00:45" / "0-45"
    """
    if isinstance(raw_range, dict):
        if "start" not in raw_range or "end" not in raw_range:
            raise ValueError(f"source_time_range に start/end が不足しています: {raw_range}")
        start = parse_time_to_seconds(raw_range["start"])
        end = parse_time_to_seconds(raw_range["end"])
    elif isinstance(raw_range, (list, tuple)) and len(raw_range) == 2:
        start = parse_time_to_seconds(raw_range[0])
        end = parse_time_to_seconds(raw_range[1])
    elif isinstance(raw_range, str) and "-" in raw_range:
        left, right = raw_range.split("-", 1)
        start = parse_time_to_seconds(left)
        end = parse_time_to_seconds(right)
    else:
        raise ValueError(f"source_time_range の形式が不正です: {raw_range!r}")

    if start < 0 or end <= start:
        raise ValueError(f"source_time_range は 0 <= start < end を満たす必要があります: ({start}, {end})")
    return start, end


def load_episode_config(config_path: Path) -> dict[str, Any]:
    """episode_config.json を読み込んで辞書として返す。"""
    if not config_path.exists():
        raise FileNotFoundError(f"episode_config.json が見つかりません: {config_path}")
    with config_path.open("r", encoding="utf-8") as f:
        data = json.load(f)
    if not isinstance(data, dict):
        raise ValueError(f"episode_config.json のルートは JSON オブジェクトである必要があります: {config_path}")
    return data


def validate_episode_config(config: dict[str, Any]) -> list[str]:
    """
    episode_config.json の必須キーと型を検証し、エラーメッセージのリストを返す。
    空リストならバリデーション合格。
    """
    errors: list[str] = []

    ep_id = config.get("episode_id")
    if not isinstance(ep_id, str) or not ep_id.strip():
        errors.append("`episode_id` は空でない文字列である必要があります。")
    elif not re.fullmatch(r"[A-Za-z0-9_-]+", ep_id.strip()):
        errors.append(f"`episode_id` に使用できない文字が含まれています: {ep_id!r}")

    title = config.get("title")
    if not isinstance(title, str) or not title.strip():
        errors.append("`title` は空でない文字列である必要があります。")

    thumb = config.get("thumbnail")
    if not isinstance(thumb, dict):
        errors.append("`thumbnail` は JSON オブジェクトである必要があります。")
    else:
        if not isinstance(thumb.get("main_copy"), str) or not thumb["main_copy"].strip():
            errors.append("`thumbnail.main_copy` は空でない文字列である必要があります。")
        if not isinstance(thumb.get("sub_copy"), str) or not thumb["sub_copy"].strip():
            errors.append("`thumbnail.sub_copy` は空でない文字列である必要があります。")

    segs = config.get("narration_segments")
    if not isinstance(segs, list) or len(segs) == 0:
        errors.append("`narration_segments` は1件以上の要素を持つ配列である必要があります。")
    else:
        for i, seg in enumerate(segs):
            if isinstance(seg, str):
                if not seg.strip():
                    errors.append(f"`narration_segments[{i}]` のテキストが空です。")
            elif isinstance(seg, dict):
                has_text = isinstance(seg.get("text"), str) and bool(seg["text"].strip())
                has_lines = (
                    isinstance(seg.get("lines"), list)
                    and any(isinstance(x, str) and x.strip() for x in seg["lines"])
                )
                if not (has_text or has_lines):
                    errors.append(f"`narration_segments[{i}]` には空でない `text` または `lines` が必要です。")
            else:
                errors.append(f"`narration_segments[{i}]` は文字列またはオブジェクトである必要があります。")

    shorts = config.get("shorts")
    if not isinstance(shorts, list) or len(shorts) == 0:
        errors.append("`shorts` は1件以上の要素を持つ配列である必要があります。")
    else:
        seen_ids: set[str] = set()
        for i, sh in enumerate(shorts):
            if not isinstance(sh, dict):
                errors.append(f"`shorts[{i}]` はオブジェクトである必要があります。")
                continue
            sid = sh.get("short_id")
            if not isinstance(sid, str) or not sid.strip():
                errors.append(f"`shorts[{i}].short_id` は空でない文字列である必要があります。")
            else:
                if sid in seen_ids:
                    errors.append(f"`shorts[{i}].short_id` が重複しています: {sid!r}")
                seen_ids.add(sid)

            for field in ("hook_line1", "hook_line2"):
                if not isinstance(sh.get(field), str) or not sh[field].strip():
                    errors.append(f"`shorts[{i}].{field}` は空でない文字列である必要があります。")

            if "source_time_range" not in sh:
                errors.append(f"`shorts[{i}].source_time_range` が未定義です。")
            else:
                try:
                    parse_time_range(sh["source_time_range"])
                except ValueError as exc:
                    errors.append(f"`shorts[{i}].source_time_range` エラー: {exc}")

            nt = sh.get("narration_text")
            if isinstance(nt, str):
                if not nt.strip():
                    errors.append(f"`shorts[{i}].narration_text` が空です。")
            elif isinstance(nt, list):
                if not any(isinstance(x, str) and x.strip() for x in nt):
                    errors.append(f"`shorts[{i}].narration_text` の配列に有効な文字列がありません。")
            else:
                errors.append(f"`shorts[{i}].narration_text` は文字列または文字列配列である必要があります。")

    # voice オプション設定（存在すれば検証）
    voice_cfg = config.get("voice")
    if voice_cfg is not None:
        if not isinstance(voice_cfg, dict):
            errors.append("`voice` はオブジェクトである必要があります。")
        else:
            if "speaker_id" in voice_cfg and not isinstance(voice_cfg["speaker_id"], int):
                errors.append("`voice.speaker_id` は整数である必要があります。")
            if "speed_scale" in voice_cfg and not isinstance(voice_cfg["speed_scale"], (int, float)):
                errors.append("`voice.speed_scale` は数値である必要があります。")

    return errors
