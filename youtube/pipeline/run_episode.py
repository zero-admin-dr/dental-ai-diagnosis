#!/usr/bin/env python3
r"""
歯科AIラボ（@zero_admin_dr）汎用エピソード制作パイプライン CLI

使用例:
  python C:\zero_admin_dr\youtube\pipeline\run_episode.py --dir C:\zero_admin_dr\youtube\ep03 --step all
  python C:\zero_admin_dr\youtube\pipeline\run_episode.py --dir C:\zero_admin_dr\youtube\ep03 --step voice
  python C:\zero_admin_dr\youtube\pipeline\run_episode.py --dir C:\zero_admin_dr\youtube\ep03 --step record
  python C:\zero_admin_dr\youtube\pipeline\run_episode.py --dir C:\zero_admin_dr\youtube\ep03 --step compose
  python C:\zero_admin_dr\youtube\pipeline\run_episode.py --dir C:\zero_admin_dr\youtube\ep03 --step shorts
  python C:\zero_admin_dr\youtube\pipeline\run_episode.py --dir C:\zero_admin_dr\youtube\ep03 --step all --dry-run

安全設計:
  - C:\zero_admin_dr\youtube\ep01 および C:\zero_admin_dr\youtube\ep02 配下の既存資産は読み取り専用保護。
  - Windows「コントロールされたフォルダーアクセス」対策として、すべての音声・画像・
    中間ファイル・最終MP4は %USERPROFILE%\Downloads\dr_pipeline_staging を経由してから
    エピソードの main/ および shorts/ フォルダへ安全に移動します。
"""

from __future__ import annotations

import argparse
import functools
import http.server
import json
import subprocess
import sys
import threading
import time
import urllib.parse
import wave
from pathlib import Path
from typing import Any

# スクリプト自身のディレクトリを sys.path へ追加（任意の作業ディレクトリから実行可能にする）
PIPELINE_DIR = Path(__file__).resolve().parent
if str(PIPELINE_DIR) not in sys.path:
    sys.path.insert(0, str(PIPELINE_DIR))

from core_utils import (
    DEFAULT_HTTP_PORT,
    DEFAULT_OBS_HOST,
    DEFAULT_OBS_PASSWORD,
    DEFAULT_OBS_PORT,
    DEFAULT_PARAGRAPH_PAUSE_SEC,
    DEFAULT_SENTENCE_PAUSE_SEC,
    DEFAULT_SPEAKER_ID,
    DEFAULT_SPEED_SCALE,
    DEFAULT_STAGING_ROOT,
    DEFAULT_VOICEVOX_URL,
    assert_not_protected_path,
    check_ffmpeg,
    concat_wavs_with_ffmpeg,
    create_silence_wav,
    ensure_obs_running,
    ensure_voicevox_running,
    expand_narration_segments,
    format_mmss,
    format_srt_timestamp,
    get_wav_duration_and_params,
    load_episode_config,
    parse_time_range,
    probe_duration,
    probe_video_info,
    stage_and_move,
    synthesize_voicevox,
    validate_episode_config,
)
from media_builders import (
    SHORTS_HEADER_HEIGHT,
    SHORTS_HEADER_Y,
    SHORTS_HEIGHT,
    SHORTS_SUBTITLE_FONT_SIZE,
    SHORTS_SUBTITLE_MARGIN_V,
    SHORTS_VIDEO_HEIGHT,
    SHORTS_VIDEO_Y,
    SHORTS_WIDTH,
    build_thumbnail_image,
    create_shorts_header_png,
    generate_fallback_stage_html,
    normalize_short_lines,
    render_short_vertical_video,
)


# ============================================================
# パス・設定リゾルバ
# ============================================================
def resolve_episode_paths(episode_dir: Path, config: dict[str, Any]) -> dict[str, Path]:
    ep_id = str(config["episode_id"]).strip()
    main_dir = episode_dir / "main"
    shorts_output_dir = episode_dir / "shorts"

    custom_stage = config.get("stage_html")
    if custom_stage:
        stage_html = (episode_dir / str(custom_stage)).resolve()
    else:
        stage_candidates = (
            episode_dir / f"stage_{ep_id}.html",
            main_dir / f"stage_{ep_id}.html",
            episode_dir / "stage.html",
            main_dir / "stage.html",
        )
        stage_html = next((p for p in stage_candidates if p.exists()), stage_candidates[0])

    raw_video = main_dir / f"{ep_id}_raw_screen.mp4"
    legacy_raw_video = episode_dir / "raw_screen.mp4"
    legacy_output_raw_video = episode_dir / "output" / f"{ep_id}_raw_screen.mp4"

    return {
        "episode_dir": episode_dir,
        "main_dir": main_dir,
        "output_dir": main_dir,
        "shorts_output_dir": shorts_output_dir,
        "voice_wav": main_dir / f"{ep_id}_voice_full.wav",
        "subtitles_srt": main_dir / f"{ep_id}_subtitles.srt",
        "chapters_timing": main_dir / f"{ep_id}_chapters_timing.json",
        "stage_html": stage_html,
        "raw_video": raw_video,
        "legacy_raw_video": legacy_raw_video,
        "legacy_output_raw_video": legacy_output_raw_video,
        "final_mp4": main_dir / f"{ep_id}_final_draft.mp4",
        "thumbnail_png": main_dir / f"{ep_id}_thumbnail.png",
    }


def resolve_voice_settings(config: dict[str, Any], args: argparse.Namespace) -> dict[str, Any]:
    vcfg = config.get("voice") or {}
    return {
        "speaker_id": args.speaker if args.speaker is not None else int(vcfg.get("speaker_id", DEFAULT_SPEAKER_ID)),
        "speed_scale": args.speed if args.speed is not None else float(vcfg.get("speed_scale", DEFAULT_SPEED_SCALE)),
        "sentence_pause_sec": float(vcfg.get("sentence_pause_sec", DEFAULT_SENTENCE_PAUSE_SEC)),
        "paragraph_pause_sec": float(vcfg.get("paragraph_pause_sec", DEFAULT_PARAGRAPH_PAUSE_SEC)),
    }


# ============================================================
# Step 1: voice（VOICEVOX 音声WAV + SRT字幕 + チャプター時刻生成）
# ============================================================
def run_step_voice(
    config: dict[str, Any],
    paths: dict[str, Path],
    voice_settings: dict[str, Any],
    args: argparse.Namespace,
    spawned_procs: list[tuple[str, subprocess.Popen]],
) -> None:
    ep_id = str(config["episode_id"]).strip()
    ffmpeg_path = check_ffmpeg()

    vv_version, spawned_vv = ensure_voicevox_running(
        base_url=args.voicevox_url,
        timeout=args.voicevox_timeout,
    )
    if spawned_vv is not None:
        spawned_procs.append(("VOICEVOX", spawned_vv))

    speaker_id = voice_settings["speaker_id"]
    speed_scale = voice_settings["speed_scale"]
    sentence_pause = voice_settings["sentence_pause_sec"]
    paragraph_pause = voice_settings["paragraph_pause_sec"]

    units = expand_narration_segments(config["narration_segments"])
    if not units:
        raise ValueError("narration_segments から読み上げ対象文を抽出できませんでした。")

    print(
        f"[VOICE] 開始: ep={ep_id}, VOICEVOX={vv_version}, speaker={speaker_id}, "
        f"speedScale={speed_scale}, 文数={len(units)}"
    )

    stats: dict[str, Any] = {}

    def _build_voice(staging_dir: Path) -> list[Path]:
        parts_dir = staging_dir / "parts"
        parts_dir.mkdir(parents=True, exist_ok=True)

        seg_wavs: list[Path] = []
        seg_durations: list[float] = []
        wav_params: wave._wave_params | None = None

        for unit in units:
            part_wav = parts_dir / f"seg_{unit.index:03d}.wav"
            synthesize_voicevox(
                base_url=args.voicevox_url,
                text=unit.text,
                speaker=speaker_id,
                speed_scale=speed_scale,
                out_wav=part_wav,
            )
            dur, params = get_wav_duration_and_params(part_wav)
            if wav_params is None:
                wav_params = params
            seg_wavs.append(part_wav)
            seg_durations.append(dur)
            preview = unit.text if len(unit.text) <= 40 else unit.text[:40] + "…"
            print(f"  [{unit.index:02d}/{len(units):02d}] ({unit.chapter_id}) {dur:5.3f}s | {preview}")

        assert wav_params is not None

        silence_sent_wav: Path | None = None
        silence_sent_actual = 0.0
        if sentence_pause > 0:
            silence_sent_wav = parts_dir / "silence_sentence.wav"
            silence_sent_actual = create_silence_wav(silence_sent_wav, sentence_pause, wav_params)

        silence_para_wav: Path | None = None
        silence_para_actual = 0.0
        if paragraph_pause > 0:
            silence_para_wav = parts_dir / "silence_paragraph.wav"
            silence_para_actual = create_silence_wav(silence_para_wav, paragraph_pause, wav_params)

        concat_files: list[Path] = []
        srt_blocks: list[str] = []
        chapter_timings: dict[int, dict[str, Any]] = {}
        cursor = 0.0

        # チャプター付加情報（スライドフォールバック表示用）
        raw_chapters = config["narration_segments"]

        for idx, (unit, part_wav, dur) in enumerate(zip(units, seg_wavs, seg_durations)):
            if unit.chapter_index not in chapter_timings:
                raw_ch = raw_chapters[unit.chapter_index - 1] if unit.chapter_index - 1 < len(raw_chapters) else {}
                ch_points = raw_ch.get("slide_points", []) if isinstance(raw_ch, dict) else []
                ch_summary = (
                    str(raw_ch.get("slide_summary") or raw_ch.get("text") or "")[:140]
                    if isinstance(raw_ch, dict)
                    else str(raw_ch)[:140]
                )
                chapter_timings[unit.chapter_index] = {
                    "chapter_index": unit.chapter_index,
                    "chapter_id": unit.chapter_id,
                    "chapter_title": unit.chapter_title,
                    "start_sec": round(cursor, 3),
                    "end_sec": round(cursor + dur, 3),
                    "points": ch_points,
                    "summary": ch_summary,
                }

            start_ts = format_srt_timestamp(cursor)
            end_ts = format_srt_timestamp(cursor + dur)
            srt_blocks.append(f"{unit.index}\n{start_ts} --> {end_ts}\n{unit.text}\n")

            concat_files.append(part_wav)
            cursor += dur
            chapter_timings[unit.chapter_index]["end_sec"] = round(cursor, 3)

            is_last = idx == len(units) - 1
            if not is_last:
                next_unit = units[idx + 1]
                is_boundary = unit.is_paragraph_end or (next_unit.chapter_index != unit.chapter_index)
                if is_boundary and silence_para_wav is not None:
                    concat_files.append(silence_para_wav)
                    cursor += silence_para_actual
                elif (not is_boundary) and silence_sent_wav is not None:
                    concat_files.append(silence_sent_wav)
                    cursor += silence_sent_actual

        staged_wav = staging_dir / paths["voice_wav"].name
        staged_srt = staging_dir / paths["subtitles_srt"].name
        staged_timing = staging_dir / paths["chapters_timing"].name
        concat_list = staging_dir / "concat_list.txt"

        concat_wavs_with_ffmpeg(ffmpeg_path, concat_files, concat_list, staged_wav)
        staged_srt.write_text("\n".join(srt_blocks), encoding="utf-8")

        ordered_timings = [chapter_timings[k] for k in sorted(chapter_timings)]
        staged_timing.write_text(
            json.dumps(ordered_timings, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )

        actual_total_sec, _ = get_wav_duration_and_params(staged_wav)
        stats["actual_total_sec"] = actual_total_sec
        stats["cursor"] = cursor
        return [staged_wav, staged_srt, staged_timing]

    moved = stage_and_move(
        _build_voice,
        paths["output_dir"],
        staging_root=args.staging_root,
        job_name=f"{ep_id}_voice",
        keep_staging=args.keep_staging,
    )

    print("=" * 68)
    print(f"[DONE] {ep_id} 音声 & SRT字幕の生成が完了しました")
    for p in moved:
        print(f"  出力     : {p} ({p.stat().st_size:,} bytes)")
    print(f"  合計秒数 : {stats['actual_total_sec']:.3f} 秒 ({format_mmss(stats['actual_total_sec'])})")
    print("=" * 68)


# ============================================================
# Step 2: record（OBS Studio 自動録画）
# ============================================================
class _SignalState:
    def __init__(self, initial: str = "WAIT") -> None:
        self.value = initial


class _StageHTTPHandler(http.server.SimpleHTTPRequestHandler):
    signal_state: _SignalState = _SignalState("WAIT")

    def log_message(self, format: str, *args: Any) -> None:
        return

    def do_GET(self) -> None:
        parsed = urllib.parse.urlsplit(self.path)
        if parsed.path.rstrip("/") == "/start_signal.txt":
            body = self.signal_state.value.encode("ascii")
            self.send_response(200)
            self.send_header("Content-Type", "text/plain; charset=ascii")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        super().do_GET()


def _start_stage_http_server(
    serve_dir: Path,
    port: int,
    signal_state: _SignalState,
) -> tuple[http.server.ThreadingHTTPServer, threading.Thread]:
    class BoundHandler(_StageHTTPHandler):
        pass

    BoundHandler.signal_state = signal_state
    handler = functools.partial(BoundHandler, directory=str(serve_dir))
    server = http.server.ThreadingHTTPServer(("127.0.0.1", port), handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, thread


def _ensure_obs_episode_scene(client: Any, scene_name: str, source_name: str, stage_url: str) -> None:
    scenes = [s["sceneName"] for s in client.get_scene_list().scenes]
    if scene_name not in scenes:
        client.create_scene(scene_name)
        print(f"[INFO] OBS シーンを作成しました: {scene_name}")

    items = client.get_scene_item_list(scene_name).scene_items
    existing = next((it for it in items if it["sourceName"] == source_name), None)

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
            scene_name,
            source_name,
            "browser_source",
            browser_settings,
            True,
        )
        scene_item_id = resp.scene_item_id
        print(f"[INFO] Browser Source を作成しました: {source_name} (id={scene_item_id})")
    else:
        scene_item_id = existing["sceneItemId"]
        client.set_input_settings(source_name, browser_settings, True)
        client.set_scene_item_enabled(scene_name, scene_item_id, True)
        print(f"[INFO] 既存の Browser Source を更新しました: {source_name} (id={scene_item_id})")

    client.set_scene_item_transform(
        scene_name,
        scene_item_id,
        {
            "positionX": 0.0,
            "positionY": 0.0,
            "scaleX": 1.0,
            "scaleY": 1.0,
            "boundsType": "OBS_BOUNDS_NONE",
        },
    )


def run_step_record(
    config: dict[str, Any],
    paths: dict[str, Path],
    args: argparse.Namespace,
    spawned_procs: list[tuple[str, subprocess.Popen]],
) -> None:
    import obsws_python as obs

    ep_id = str(config["episode_id"]).strip()
    if not paths["voice_wav"].exists():
        raise FileNotFoundError(
            f"基準音声ファイルが見つかりません: {paths['voice_wav']}（先に --step voice を実行してください）"
        )

    audio_sec, _ = get_wav_duration_and_params(paths["voice_wav"])
    rec_sec = args.duration_override if args.duration_override is not None else (audio_sec + args.extra_sec)

    spawned_obs = ensure_obs_running(
        host=args.obs_host,
        port=args.obs_port,
        timeout=args.obs_timeout,
    )
    if spawned_obs is not None:
        spawned_procs.append(("OBS Studio", spawned_obs))

    scene_name = f"YouTube_{ep_id}_Stage"
    source_name = f"{ep_id}_Stage_Browser"

    chapters_timing: list[dict[str, Any]] = []
    if paths["chapters_timing"].exists():
        chapters_timing = json.loads(paths["chapters_timing"].read_text(encoding="utf-8"))

    def _build_recording(staging_dir: Path) -> list[tuple[Path, str]]:
        # カスタム stage HTML が無ければステージング内に自動生成
        if paths["stage_html"].exists():
            serve_dir = paths["stage_html"].parent
            stage_filename = paths["stage_html"].name
            print(f"[INFO] カスタムステージ HTML を使用します: {paths['stage_html']}")
        else:
            fallback_html = staging_dir / f"stage_{ep_id}_auto.html"
            generate_fallback_stage_html(config, chapters_timing, fallback_html)
            serve_dir = staging_dir
            stage_filename = fallback_html.name
            print(f"[INFO] カスタムステージ HTML 未検出のため自動スライドを生成しました: {fallback_html}")

        signal_state = _SignalState("WAIT")
        server, _ = _start_stage_http_server(serve_dir, args.http_port, signal_state)
        stage_url = f"http://127.0.0.1:{args.http_port}/{stage_filename}?v={int(time.time())}"
        print(f"[OK] ローカルHTTPサーバー起動: {stage_url}")

        client = obs.ReqClient(
            host=args.obs_host,
            port=args.obs_port,
            password=args.obs_password,
            timeout=10,
        )

        if client.get_record_status().output_active:
            server.shutdown()
            raise RuntimeError("OBS は現在すでに録画中です。録画を停止してから再実行してください。")

        orig_scene = client.get_current_program_scene().scene_name
        orig_rec_dir = client.get_record_directory().record_directory
        print(f"[OK] OBS 接続完了 (現在シーン={orig_scene}, 元録画先={orig_rec_dir})")

        recorded_path: Path | None = None
        recording_started = False
        try:
            _ensure_obs_episode_scene(client, scene_name, source_name, stage_url)
            client.set_current_program_scene(scene_name)
            client.set_record_directory(str(staging_dir))
            print(f"[INFO] 録画出力先をステージングへ切替: {staging_dir}")

            time.sleep(2.5)

            client.start_record()
            recording_started = True
            start_wall = time.monotonic()
            signal_state.value = str(time.time())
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
            try:
                client.set_current_program_scene(orig_scene)
            except Exception:
                pass
            try:
                time.sleep(1.5)
                client.set_record_directory(orig_rec_dir)
            except Exception:
                pass
            signal_state.value = "WAIT"
            server.shutdown()
            print(f"[INFO] OBS シーン ({orig_scene})・録画先 ({orig_rec_dir}) を復元しました。")

        if recorded_path is None:
            raise RuntimeError("OBS から録画ファイルパスを取得できませんでした。")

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
            raise FileNotFoundError(f"録画ファイルが見つかりません: {recorded_path}")

        return [(recorded_path, paths["raw_video"].name)]

    moved = stage_and_move(
        _build_recording,
        paths["output_dir"],
        staging_root=args.staging_root,
        job_name=f"{ep_id}_record",
        keep_staging=args.keep_staging,
    )

    out_path = moved[0]
    out_size = out_path.stat().st_size
    info = probe_video_info(out_path)
    print("=" * 68)
    print(f"[DONE] {ep_id} OBS 録画映像の作成が完了しました")
    print(f"  出力パス : {out_path}")
    print(f"  サイズ   : {out_size:,} bytes ({out_size / (1024 * 1024):.2f} MB)")
    print(f"  映像情報 : {info}")
    print("=" * 68)


# ============================================================
# Step 3: compose（本編MP4合成 + サムネイルPNG生成）
# ============================================================
def _resolve_raw_video_input(paths: dict[str, Path]) -> Path:
    for key in ("raw_video", "legacy_raw_video", "legacy_output_raw_video"):
        cand = paths.get(key)
        if cand is not None and cand.exists():
            return cand
    raise FileNotFoundError(
        f"録画映像が見つかりません: {paths['raw_video']}（先に --step record を実行してください）"
    )


def run_step_compose(
    config: dict[str, Any],
    paths: dict[str, Path],
    args: argparse.Namespace,
) -> None:
    ep_id = str(config["episode_id"]).strip()
    ffmpeg_path = check_ffmpeg()

    raw_video = _resolve_raw_video_input(paths)
    voice_wav = paths["voice_wav"]
    subtitles_srt = paths["subtitles_srt"]

    for label, p in (("音声WAV", voice_wav), ("字幕SRT", subtitles_srt)):
        if not p.exists():
            raise FileNotFoundError(f"{label} が見つかりません: {p}（先に --step voice を実行してください）")

    subtitle_cfg = config.get("subtitle_style") or {}
    font_name = str(subtitle_cfg.get("font_name", "Meiryo"))
    font_size = int(subtitle_cfg.get("font_size", 22))
    margin_v = int(subtitle_cfg.get("margin_v", 35))

    print(f"[COMPOSE] 本編MP4合成 & サムネイル生成を開始します: ep={ep_id}")

    def _build_compose(staging_dir: Path) -> list[Path]:
        # 1. 本編MP4合成（mux_ep2_video.ps1 と完全同一エンコード・字幕焼き込み設定）
        staged_srt = staging_dir / f"{ep_id}_subtitles_mux.srt"
        staged_srt.write_bytes(subtitles_srt.read_bytes())

        staged_mp4 = staging_dir / paths["final_mp4"].name
        force_style = (
            f"FontName={font_name},FontSize={font_size},"
            f"PrimaryColour=&H00FFFFFF,OutlineColour=&H00000000,Outline=2,MarginV={margin_v}"
        )
        vf_arg = f"subtitles={staged_srt.name}:force_style='{force_style}'"

        cmd = [
            ffmpeg_path, "-y",
            "-i", str(raw_video),
            "-i", str(voice_wav),
            "-vf", vf_arg,
            "-map", "0:v:0",
            "-map", "1:a:0",
            "-c:v", "libx264",
            "-preset", "fast",
            "-crf", "18",
            "-pix_fmt", "yuv420p",
            "-c:a", "aac",
            "-b:a", "192k",
            "-movflags", "+faststart",
            "-shortest",
            str(staged_mp4),
        ]
        print(f"  [1/2] FFmpeg 本編合成開始 (staging: {staged_mp4.name})...")
        proc = subprocess.run(cmd, cwd=str(staging_dir), capture_output=True, text=True)
        if proc.returncode != 0:
            print(proc.stderr, file=sys.stderr)
            raise RuntimeError(f"FFmpeg 本編合成が終了コード {proc.returncode} で失敗しました。")

        # 2. サムネイル生成（1280x720）
        staged_thumb = staging_dir / paths["thumbnail_png"].name
        print(f"  [2/2] サムネイル画像生成中 (staging: {staged_thumb.name})...")
        img = build_thumbnail_image(config["thumbnail"])
        img.save(staged_thumb, format="PNG", optimize=True)

        return [staged_mp4, staged_thumb]

    moved = stage_and_move(
        _build_compose,
        paths["output_dir"],
        staging_root=args.staging_root,
        job_name=f"{ep_id}_compose",
        keep_staging=args.keep_staging,
    )

    print("=" * 68)
    print(f"[DONE] {ep_id} 本編MP4合成 & サムネイル生成が完了しました")
    for p in moved:
        print(f"  出力パス : {p} ({p.stat().st_size:,} bytes)")
    print("=" * 68)


# ============================================================
# Step 4: shorts（縦型ショート動画一括生成）
# ============================================================
def run_step_shorts(
    config: dict[str, Any],
    paths: dict[str, Path],
    voice_settings: dict[str, Any],
    args: argparse.Namespace,
    spawned_procs: list[tuple[str, subprocess.Popen]],
) -> None:
    ep_id = str(config["episode_id"]).strip()
    check_ffmpeg()
    source_video = _resolve_raw_video_input(paths)

    vv_version, spawned_vv = ensure_voicevox_running(
        base_url=args.voicevox_url,
        timeout=args.voicevox_timeout,
    )
    if spawned_vv is not None:
        spawned_procs.append(("VOICEVOX", spawned_vv))

    shorts_voice_cfg = config.get("shorts_voice") or {}
    speaker_id = int(shorts_voice_cfg.get("speaker_id", voice_settings["speaker_id"]))
    speed_scale = float(shorts_voice_cfg.get("speed_scale", voice_settings["speed_scale"]))

    shorts_list = config["shorts"]
    print(
        f"[SHORTS] 縦型ショート {len(shorts_list)} 本の一括生成を開始します: "
        f"ep={ep_id}, VOICEVOX={vv_version}, speaker={speaker_id}, speedScale={speed_scale}"
    )

    summary: list[tuple[str, Path, float, float]] = []

    for sh in shorts_list:
        short_id = str(sh["short_id"]).strip()
        hook_line1 = str(sh["hook_line1"]).strip()
        hook_line2 = str(sh["hook_line2"]).strip()
        time_range = parse_time_range(sh["source_time_range"])
        lines = normalize_short_lines(sh["narration_text"])
        raw_cues = sh.get("scene_cues")
        scene_cues = (
            [(int(c[0]), int(c[1]), float(c[2])) for c in raw_cues]
            if isinstance(raw_cues, list) and raw_cues
            else None
        )

        print(f"\n==================== {short_id} ({hook_line1} / {hook_line2}) ====================")

        def _build_one_short(staging_dir: Path) -> list[Path]:
            staged_header = staging_dir / f"{short_id}_header.png"
            staged_wav = staging_dir / f"{short_id}.wav"
            staged_srt = staging_dir / f"{short_id}.srt"
            staged_mp4 = staging_dir / f"{short_id}_vertical.mp4"

            # 1. 上部見出し PNG (1080x420, y=160〜580)
            create_shorts_header_png(staged_header, hook_line1, hook_line2)
            print(f"  [1/4] 上部見出しPNG生成完了 (staging): {staged_header.name}")

            # 2 & 3. VOICEVOX 音声合成 + 実測 SRT
            tmp_dir = staging_dir / f"_tmp_wavs_{short_id}"
            tmp_dir.mkdir(parents=True, exist_ok=True)
            part_wavs: list[Path] = []
            line_durations: list[float] = []

            print(f"  [2/4] VOICEVOX 音声合成開始 (speaker={speaker_id}, speedScale={speed_scale}, {len(lines)}行)")
            for idx, line in enumerate(lines, start=1):
                part_wav = tmp_dir / f"line_{idx:02d}.wav"
                synthesize_voicevox(
                    base_url=args.voicevox_url,
                    text=line,
                    speaker=speaker_id,
                    speed_scale=speed_scale,
                    out_wav=part_wav,
                )
                dur = probe_duration(part_wav)
                part_wavs.append(part_wav)
                line_durations.append(dur)
                print(f"        Line {idx:02d}: {dur:5.3f}s | {line.replace(chr(10), ' / ')}")

            with wave.open(str(part_wavs[0]), "rb") as w0:
                params = w0.getparams()
            with wave.open(str(staged_wav), "wb") as out_w:
                out_w.setnchannels(params.nchannels)
                out_w.setsampwidth(params.sampwidth)
                out_w.setframerate(params.framerate)
                for pw_path in part_wavs:
                    with wave.open(str(pw_path), "rb") as pw:
                        out_w.writeframes(pw.readframes(pw.getnframes()))

            cur = 0.0
            srt_blocks: list[str] = []
            for idx, (line, dur) in enumerate(zip(lines, line_durations), start=1):
                srt_blocks.append(
                    f"{idx}\n{format_srt_timestamp(cur)} --> {format_srt_timestamp(cur + dur)}\n{line}\n"
                )
                cur += dur
            staged_srt.write_text("\n".join(srt_blocks), encoding="utf-8")

            total_wav_sec = probe_duration(staged_wav)
            print(f"  [3/4] 音声＆字幕生成完了 (staging): {staged_wav.name} ({total_wav_sec:.3f}s)")

            # 4. FFmpeg 縦型合成 (1080x1920 セーフゾーン厳守)
            print(
                f"  [4/4] FFmpeg 縦型合成開始 (staging: {staged_mp4.name} | "
                f"区間={time_range[0]:.1f}s〜{time_range[1]:.1f}s)"
            )
            render_short_vertical_video(
                short_id=short_id,
                source_video=source_video,
                source_time_range=time_range,
                line_durations=line_durations,
                total_audio_sec=total_wav_sec,
                staged_header_png=staged_header,
                staged_wav=staged_wav,
                staged_srt=staged_srt,
                staged_mp4=staged_mp4,
                staging_dir=staging_dir,
                scene_cues=scene_cues,
                keep_staging=args.keep_staging,
            )

            return [staged_header, staged_wav, staged_srt, staged_mp4]

        moved = stage_and_move(
            _build_one_short,
            paths["shorts_output_dir"],
            staging_root=args.staging_root,
            job_name=f"{ep_id}_{short_id}",
            keep_staging=args.keep_staging,
        )

        final_mp4 = next(p for p in moved if p.name.endswith("_vertical.mp4"))
        final_dur = probe_duration(final_mp4)
        size_mb = final_mp4.stat().st_size / (1024 * 1024)
        print(f"  [DONE] 配置完了: {final_mp4} (総尺: {final_dur:.3f}秒 / サイズ: {size_mb:.2f} MB)")
        summary.append((short_id, final_mp4, final_dur, size_mb))

    print(f"\n==================== {ep_id} ショート動画 生成サマリー ====================")
    for short_id, out_p, dur, mb in summary:
        print(f"  - {short_id}: {out_p} | 総尺={dur:.3f}秒 | サイズ={mb:.2f} MB")


# ============================================================
# ドライラン検証出力
# ============================================================
def print_dry_run_report(
    config_path: Path,
    config: dict[str, Any],
    paths: dict[str, Path],
    voice_settings: dict[str, Any],
    args: argparse.Namespace,
) -> None:
    units = expand_narration_segments(config["narration_segments"])
    steps_to_run = ["voice", "record", "compose", "shorts"] if args.step == "all" else [args.step]

    print("=" * 72)
    print("[DRY-RUN] episode_config.json バリデーション & 実行計画サマリー")
    print("=" * 72)
    print(f"  設定ファイル       : {config_path}")
    print(f"  episode_id         : {config['episode_id']}")
    print(f"  title              : {config['title']}")
    print(f"  実行ステップ       : {', '.join(steps_to_run)} (--step {args.step})")
    print(f"  ステージングルート : {args.staging_root}")
    print(f"  本編出力フォルダ   : {paths['main_dir']}")
    print(f"  ショート出力先     : {paths['shorts_output_dir']}")
    print("")
    print("  [話者・音声設定]")
    print(f"    speaker_id       : {voice_settings['speaker_id']} (青山龍星 ノーマル)")
    print(f"    speed_scale      : {voice_settings['speed_scale']}")
    print(f"    sentence_pause   : {voice_settings['sentence_pause_sec']}s")
    print(f"    paragraph_pause  : {voice_settings['paragraph_pause_sec']}s")
    print(f"    チャプター数     : {len(config['narration_segments'])} 件 / 展開セグメント数: {len(units)} 文")
    print("")
    thumb = config["thumbnail"]
    print("  [サムネイル設定]")
    print(f"    sub_copy (上段)  : {thumb.get('sub_copy')}")
    print(f"    main_copy (下段) : {thumb.get('main_copy')}")
    if thumb.get("highlight_text"):
        print(f"    highlight_text   : {thumb.get('highlight_text')}")
    print("")
    print("  [ショート動画レイアウト設定（既存品質継承）]")
    print(
        f"    キャンバス       : {SHORTS_WIDTH}x{SHORTS_HEIGHT} | "
        f"上部見出し y={SHORTS_HEADER_Y}〜{SHORTS_HEADER_Y + SHORTS_HEADER_HEIGHT} | "
        f"スライド y={SHORTS_VIDEO_Y}〜{SHORTS_VIDEO_Y + SHORTS_VIDEO_HEIGHT} | "
        f"字幕 MarginV={SHORTS_SUBTITLE_MARGIN_V} (FontSize={SHORTS_SUBTITLE_FONT_SIZE})"
    )
    print(f"    ショート定義数   : {len(config['shorts'])} 本")
    for sh in config["shorts"]:
        t_start, t_end = parse_time_range(sh["source_time_range"])
        lines = normalize_short_lines(sh["narration_text"])
        print(
            f"      - {sh['short_id']}: 「{sh['hook_line1']} / {sh['hook_line2']}」 "
            f"| 区間={t_start:.1f}s〜{t_end:.1f}s | 字幕行数={len(lines)}"
        )
    print("")
    stage_status = f"カスタム検出 ({paths['stage_html']})" if paths["stage_html"].exists() else "未配置（実行時に自動スライドHTMLを生成）"
    print(f"  [OBS ステージHTML] : {stage_status}")
    print("=" * 72)
    print("[OK] ドライラン検証成功（ファイル書き込み・外部アプリ起動は行っていません）")


# ============================================================
# CLI 引数パース & エントリーポイント
# ============================================================
def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="run_episode.py",
        description="歯科AIラボ（@zero_admin_dr）汎用動画制作パイプライン実行CLI",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=(
            "ステップ一覧 (--step):\n"
            "  all     : voice -> record -> compose -> shorts を全工程一括実行\n"
            "  voice   : VOICEVOX 音声WAV + SRT字幕 + チャプター時刻JSON を生成\n"
            "  record  : OBS Studio 自動録画（raw_screen.mp4 生成）\n"
            "  compose : 本編MP4合成（字幕焼き込み）+ サムネイルPNG生成\n"
            "  shorts  : 縦型ショート動画（1080x1920 セーフゾーン準拠）を一括生成\n"
        ),
    )
    parser.add_argument(
        "--dir",
        dest="episode_dir",
        type=Path,
        required=True,
        help="対象エピソードのディレクトリパス（例: C:\\zero_admin_dr\\youtube\\ep03）",
    )
    parser.add_argument(
        "--step",
        choices=("all", "voice", "record", "compose", "shorts"),
        default="all",
        help="実行する工程（既定: all）",
    )
    parser.add_argument(
        "--config",
        type=Path,
        default=None,
        help="設定JSONファイルの明示パス（省略時: <dir>/episode_config.json）",
    )
    parser.add_argument(
        "--staging-root",
        type=Path,
        default=DEFAULT_STAGING_ROOT,
        help=f"ステージング出力ルート（既定: {DEFAULT_STAGING_ROOT}）",
    )
    parser.add_argument("--speaker", type=int, default=None, help=f"VOICEVOX speaker_id 上書き（既定: {DEFAULT_SPEAKER_ID}）")
    parser.add_argument("--speed", type=float, default=None, help=f"VOICEVOX speed_scale 上書き（既定: {DEFAULT_SPEED_SCALE}）")
    parser.add_argument("--voicevox-url", type=str, default=DEFAULT_VOICEVOX_URL, help=f"VOICEVOX API URL（既定: {DEFAULT_VOICEVOX_URL}）")
    parser.add_argument("--voicevox-timeout", type=int, default=45, help="VOICEVOX 自動起動待機最大秒数（既定: 45）")
    parser.add_argument("--obs-host", type=str, default=DEFAULT_OBS_HOST, help=f"OBS WebSocket ホスト（既定: {DEFAULT_OBS_HOST}）")
    parser.add_argument("--obs-port", type=int, default=DEFAULT_OBS_PORT, help=f"OBS WebSocket ポート（既定: {DEFAULT_OBS_PORT}）")
    parser.add_argument("--obs-password", type=str, default=DEFAULT_OBS_PASSWORD, help="OBS WebSocket パスワード（環境変数 OBS_WS_PASSWORD 対応）")
    parser.add_argument("--obs-timeout", type=int, default=45, help="OBS 自動起動待機最大秒数（既定: 45）")
    parser.add_argument("--http-port", type=int, default=DEFAULT_HTTP_PORT, help=f"ステージ配信用ローカルHTTPポート（既定: {DEFAULT_HTTP_PORT}）")
    parser.add_argument("--extra-sec", type=float, default=1.5, help="OBS 録画時に音声長へ加える末尾余白秒数（既定: 1.5）")
    parser.add_argument("--duration-override", type=float, default=None, help="テスト用の OBS 録画秒数上書き")
    parser.add_argument("--keep-staging", action="store_true", help="ステージング内の中間ファイルを削除せず保持する")
    parser.add_argument("--close-after", action="store_true", help="本スクリプトで自動起動した VOICEVOX / OBS を終了後に閉じる")
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="episode_config.json のバリデーションと実行計画確認のみ行い、実処理は実行しない",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    episode_dir = args.episode_dir.resolve()
    try:
        assert_not_protected_path(episode_dir)
    except PermissionError as exc:
        print(f"[ERROR] {exc}", file=sys.stderr)
        return 1

    if not episode_dir.is_dir():
        print(f"[ERROR] エピソードディレクトリが見つかりません: {episode_dir}", file=sys.stderr)
        return 1

    config_path = args.config.resolve() if args.config else (episode_dir / "episode_config.json")
    try:
        config = load_episode_config(config_path)
    except (FileNotFoundError, ValueError, json.JSONDecodeError) as exc:
        print(f"[ERROR] 設定ファイル読み込みエラー: {exc}", file=sys.stderr)
        return 1

    errors = validate_episode_config(config)
    if errors:
        print(f"[ERROR] episode_config.json のバリデーションに失敗しました ({config_path}):", file=sys.stderr)
        for err in errors:
            print(f"  - {err}", file=sys.stderr)
        return 1

    paths = resolve_episode_paths(episode_dir, config)
    voice_settings = resolve_voice_settings(config, args)

    if args.dry_run:
        print_dry_run_report(config_path, config, paths, voice_settings, args)
        return 0

    steps_to_run = ["voice", "record", "compose", "shorts"] if args.step == "all" else [args.step]
    spawned_procs: list[tuple[str, subprocess.Popen]] = []

    try:
        for step in steps_to_run:
            if step == "voice":
                run_step_voice(config, paths, voice_settings, args, spawned_procs)
            elif step == "record":
                run_step_record(config, paths, args, spawned_procs)
            elif step == "compose":
                run_step_compose(config, paths, args)
            elif step == "shorts":
                run_step_shorts(config, paths, voice_settings, args, spawned_procs)
    finally:
        if args.close_after and spawned_procs:
            for name, proc in spawned_procs:
                try:
                    proc.terminate()
                    print(f"[INFO] --close-after 指定により自動起動した {name} を終了しました。")
                except Exception:
                    pass

    return 0


if __name__ == "__main__":
    sys.exit(main())
