#!/usr/bin/env python3
r"""
歯科AIラボ（@zero_admin_dr）第2回本編動画 OBS 自動録画スクリプト

機能:
  1. ローカルHTTPサーバー（既定ポート 8899）を起動し stage_ep2.html を配信
  2. OBS Studio (WebSocket ポート 4455) へ接続し、専用シーン YouTube_Ep2_Stage に
     1920x1080 の Browser Source (stage_ep2.html) を自動設定（既存の YouTube_Demo は変更しない）
  3. 録画出力先を %USERPROFILE%\Downloads\ep2_staging に設定して録画開始し、
     start_signal.txt でスライド/モック画面のタイムラインを 0.0s から完全同期再生
  4. ep2_voice_full.wav の長さ + 余白(1.5s) 録画後に自動停止し、
     shutil.move で C:\zero_admin_dr\ep2\raw_screen.mp4 へ安全に配置
  5. 終了時に OBS のアクティブシーンおよび録画出力先を元の設定へ復元
"""

from __future__ import annotations

import argparse
import functools
import http.server
import os
import shutil
import socket
import subprocess
import sys
import threading
import time
import wave
from pathlib import Path

import obsws_python as obs


BASE_DIR = Path(__file__).resolve().parent
DEFAULT_WAV_PATH = BASE_DIR / "output" / "ep2_voice_full.wav"
DEFAULT_STAGE_HTML = BASE_DIR / "stage_ep2.html"
DEFAULT_SIGNAL_PATH = BASE_DIR / "start_signal.txt"
DEFAULT_OUTPUT_MP4 = BASE_DIR / "raw_screen.mp4"
DEFAULT_STAGING_DIR = Path(os.environ.get("USERPROFILE", str(Path.home()))) / "Downloads" / "ep2_staging"

DEFAULT_OBS_HOST = "127.0.0.1"
DEFAULT_OBS_PORT = 4455
DEFAULT_OBS_PASSWORD = os.environ.get("OBS_WS_PASSWORD", "Za7fAoDYaJ6HlRGh")
DEFAULT_HTTP_PORT = 8899
SCENE_NAME = "YouTube_Ep2_Stage"
BROWSER_SOURCE_NAME = "Ep2_Stage_Browser"

OBS_EXE_CANDIDATES = [
    r"C:\Program Files\obs-studio\bin\64bit\obs64.exe",
    r"C:\Program Files (x86)\obs-studio\bin\64bit\obs64.exe",
    os.path.expandvars(r"%LOCALAPPDATA%\Programs\obs-studio\bin\64bit\obs64.exe"),
]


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
    これにより前回異常終了時のセーフモード確認ダイアログで WebSocket 起動が止まるのを防ぐ。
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
        print("【対処手順】OBS Studio をインストール・起動するか、環境変数 OBS_PATH に obs64.exe のパスを設定してください。", file=sys.stderr)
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
            print(f"[OK] OBS WebSocket TCP 疎通確認完了 ({elapsed:.1f}s, {host}:{port})。初期化完了のため 2 秒待機します...", flush=True)
            time.sleep(2.0)
            return proc
        elapsed_int = int(time.monotonic() - start_t)
        if elapsed_int >= next_log:
            print(f"  OBS Studio 起動待機中... ({elapsed_int}s / {timeout}s)", flush=True)
            next_log = ((elapsed_int // 5) + 1) * 5

    print("=" * 68, file=sys.stderr)
    print(f"[ERROR] OBS Studio を起動しましたが {timeout} 秒以内に {host}:{port} へ接続できませんでした。", file=sys.stderr)
    print(f"  起動パス: {obs_exe}", file=sys.stderr)
    print("  OBS の「ツール → WebSocket サーバー設定」でサーバーが有効・ポート 4455 になっているか確認してください。", file=sys.stderr)
    print("=" * 68, file=sys.stderr)
    sys.exit(1)


class QuietHandler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, format: str, *args) -> None:
        return


def start_local_http_server(directory: Path, port: int) -> tuple[http.server.ThreadingHTTPServer, threading.Thread]:
    handler = functools.partial(QuietHandler, directory=str(directory))
    server = http.server.ThreadingHTTPServer(("127.0.0.1", port), handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, thread


def get_wav_duration(wav_path: Path) -> float:
    with wave.open(str(wav_path), "rb") as wf:
        return wf.getnframes() / float(wf.getframerate())


def probe_video_info(video_path: Path) -> str:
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


def ensure_ep2_scene(client: obs.ReqClient, stage_url: str) -> None:
    scenes = [s["sceneName"] for s in client.get_scene_list().scenes]
    if SCENE_NAME not in scenes:
        client.create_scene(SCENE_NAME)
        print(f"[INFO] OBS シーンを作成しました: {SCENE_NAME}")

    items = client.get_scene_item_list(SCENE_NAME).scene_items
    existing = next((it for it in items if it["sourceName"] == BROWSER_SOURCE_NAME), None)

    browser_settings = {
        "url": stage_url,
        "width": 1920,
        "height": 1080,
        "fps": 30,
        "fps_custom": True,
        "shutdown": False,
        "restart_when_active": False,
    }

    if existing is None:
        resp = client.create_input(
            SCENE_NAME,
            BROWSER_SOURCE_NAME,
            "browser_source",
            browser_settings,
            True,
        )
        scene_item_id = resp.scene_item_id
        print(f"[INFO] Browser Source を作成しました: {BROWSER_SOURCE_NAME} (id={scene_item_id})")
    else:
        scene_item_id = existing["sceneItemId"]
        client.set_input_settings(BROWSER_SOURCE_NAME, browser_settings, True)
        client.set_scene_item_enabled(SCENE_NAME, scene_item_id, True)
        print(f"[INFO] 既存の Browser Source を更新しました: {BROWSER_SOURCE_NAME} (id={scene_item_id})")

    # 1920x1080 フィット配置を保証
    client.set_scene_item_transform(
        SCENE_NAME,
        scene_item_id,
        {
            "positionX": 0.0,
            "positionY": 0.0,
            "scaleX": 1.0,
            "scaleY": 1.0,
            "boundsType": "OBS_BOUNDS_NONE",
        },
    )


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="歯科AIラボ Ep2 OBS自動録画スクリプト")
    parser.add_argument("--wav", type=Path, default=DEFAULT_WAV_PATH, help="基準音声WAVパス")
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT_MP4, help="最終出力 raw_screen.mp4 パス")
    parser.add_argument("--staging-dir", type=Path, default=DEFAULT_STAGING_DIR, help="一時録画先ステージングフォルダ")
    parser.add_argument("--http-port", type=int, default=DEFAULT_HTTP_PORT, help="ローカルHTTPサーバーポート")
    parser.add_argument("--obs-host", type=str, default=DEFAULT_OBS_HOST)
    parser.add_argument("--obs-port", type=int, default=DEFAULT_OBS_PORT)
    parser.add_argument("--obs-password", type=str, default=DEFAULT_OBS_PASSWORD)
    parser.add_argument("--extra-sec", type=float, default=1.5, help="音声長に加える末尾余白秒数")
    parser.add_argument("--duration-override", type=float, default=None, help="テスト用録画秒数上書き")
    parser.add_argument("--obs-timeout", type=int, default=45, help="OBS 自動起動後の疎通待機最大秒数（既定: 45）")
    parser.add_argument(
        "--close-after",
        action="store_true",
        help="本スクリプトで自動起動した OBS Studio を録画終了後に終了する（既定: 常駐維持）",
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()

    if not args.wav.exists():
        print(f"[ERROR] 基準音声ファイルが見つかりません: {args.wav}", file=sys.stderr)
        sys.exit(1)
    if not DEFAULT_STAGE_HTML.exists():
        print(f"[ERROR] ステージHTMLが見つかりません: {DEFAULT_STAGE_HTML}", file=sys.stderr)
        sys.exit(1)

    args.staging_dir.mkdir(parents=True, exist_ok=True)
    args.output.parent.mkdir(parents=True, exist_ok=True)

    audio_sec = get_wav_duration(args.wav)
    rec_sec = args.duration_override if args.duration_override is not None else (audio_sec + args.extra_sec)

    # 1. OBS Studio 自動起動 & WebSocket 疎通待機
    spawned_obs = ensure_obs_running(
        host=args.obs_host,
        port=args.obs_port,
        timeout=args.obs_timeout,
    )

    # 2. ローカルHTTPサーバー起動
    DEFAULT_SIGNAL_PATH.write_text("WAIT", encoding="ascii")
    server, _ = start_local_http_server(BASE_DIR, args.http_port)
    stage_url = f"http://127.0.0.1:{args.http_port}/{DEFAULT_STAGE_HTML.name}?v={int(time.time())}"
    print(f"[OK] ローカルHTTPサーバー起動: {stage_url}")

    # 3. OBS WebSocket 接続
    client = obs.ReqClient(
        host=args.obs_host,
        port=args.obs_port,
        password=args.obs_password,
        timeout=10,
    )

    if client.get_record_status().output_active:
        server.shutdown()
        print("[ERROR] OBS は現在すでに録画中です。録画を停止してから再実行してください。", file=sys.stderr)
        sys.exit(1)

    orig_scene = client.get_current_program_scene().scene_name
    orig_rec_dir = client.get_record_directory().record_directory
    print(f"[OK] OBS 接続完了 (現在シーン={orig_scene}, 元録画先={orig_rec_dir})")

    recorded_path: Path | None = None
    recording_started = False

    try:
        ensure_ep2_scene(client, stage_url)
        client.set_current_program_scene(SCENE_NAME)
        client.set_record_directory(str(args.staging_dir))
        print(f"[INFO] 録画出力先をステージングへ切替: {args.staging_dir}")

        # Browser Source の初回描画・レンダリング待機
        time.sleep(2.5)

        # 録画開始 & タイムライン同期スタート
        client.start_record()
        recording_started = True
        start_wall = time.monotonic()
        DEFAULT_SIGNAL_PATH.write_text(str(time.time()), encoding="ascii")
        print(f"[REC] OBS 録画スタート（目標 {rec_sec:.2f} 秒 / 音声基準 {audio_sec:.3f} 秒）", flush=True)

        next_log = 30.0
        while True:
            elapsed = time.monotonic() - start_wall
            if elapsed >= rec_sec:
                break
            if elapsed >= next_log:
                print(f"  経過: {elapsed:6.1f}s / {rec_sec:6.1f}s", flush=True)
                next_log += 30.0
            time.sleep(min(0.25, rec_sec - elapsed))

        res = client.stop_record()
        recording_started = False
        recorded_path = Path(res.output_path)
        print(f"[REC] OBS 録画停止: {recorded_path}", flush=True)
    finally:
        if recording_started:
            try:
                client.stop_record()
            except Exception:
                pass
        # 元の設定へ復元
        try:
            client.set_current_program_scene(orig_scene)
        except Exception:
            pass
        try:
            time.sleep(1.5)
            client.set_record_directory(orig_rec_dir)
        except Exception:
            pass
        DEFAULT_SIGNAL_PATH.write_text("WAIT", encoding="ascii")
        server.shutdown()
        print(f"[INFO] OBS シーン ({orig_scene})・録画先 ({orig_rec_dir}) を復元しました。")
        if args.close_after and spawned_obs is not None:
            try:
                spawned_obs.terminate()
                print("[INFO] --close-after 指定により自動起動した OBS Studio を終了しました。")
            except Exception:
                pass

    # 3. 録画ファイル確定待機 & shutil.move で安全に配置
    if recorded_path is None:
        print("[ERROR] OBS から録画ファイルパスを取得できませんでした。", file=sys.stderr)
        sys.exit(1)

    for _ in range(30):
        if recorded_path.exists() and recorded_path.stat().st_size > 0:
            size1 = recorded_path.stat().st_size
            time.sleep(0.5)
            size2 = recorded_path.stat().st_size
            if size1 == size2:
                break
        else:
            time.sleep(0.5)

    if not recorded_path.exists():
        print(f"[ERROR] 録画ファイルが見つかりません: {recorded_path}", file=sys.stderr)
        sys.exit(1)

    shutil.move(str(recorded_path), str(args.output))
    out_size = args.output.stat().st_size
    info = probe_video_info(args.output)

    print("")
    print("=" * 68)
    print("[DONE] Ep2 OBS 録画映像 (raw_screen.mp4) の作成が完了しました")
    print(f"  出力パス : {args.output}")
    print(f"  サイズ   : {out_size:,} bytes ({out_size / (1024 * 1024):.2f} MB)")
    print(f"  映像情報 : {info}")
    print("=" * 68)


if __name__ == "__main__":
    main()
