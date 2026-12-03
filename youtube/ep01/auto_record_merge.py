import sys, time, wave, socket, subprocess
from pathlib import Path
import obsws_python as obs

WORK_DIR = Path(__file__).resolve().parent
WAV_PATH = WORK_DIR / "voice.wav"
SRT_PATH = WORK_DIR / "subtitle.srt"
SIG_PATH = WORK_DIR / "start_signal.txt"
OUTPUT_MP4 = WORK_DIR / "youtube_ep1_complete.mp4"

def ensure_server():
    try:
        with socket.create_connection(("127.0.0.1", 8899), timeout=0.5):
            return
    except OSError:
        subprocess.Popen(
            [sys.executable, "-m", "http.server", "8899", "--directory", str(WORK_DIR)],
            creationflags=0x08000000
        )
        time.sleep(1.0)

def main():
    ensure_server()
    SIG_PATH.write_text("WAIT", encoding="ascii")
    time.sleep(0.5)

    with wave.open(str(WAV_PATH), "rb") as wf:
        duration = wf.getnframes() / float(wf.getframerate())

    rec_sec = duration + 2.5
    client = obs.ReqClient(host="localhost", port=4455, password="Za7fAoDYaJ6HlRGh")
    client.set_current_program_scene("YouTube_Demo")

    client.start_record()
    SIG_PATH.write_text(str(time.time()), encoding="ascii")
    print(f"● OBS 録画＆スライド自動同期スタート（約{int(rec_sec)}秒）")

    try:
        for e in range(int(rec_sec)):
            if e % 30 == 0:
                print(f"  経過: {e}秒 / {int(rec_sec)}秒")
            time.sleep(1)
        time.sleep(rec_sec - int(rec_sec))
    finally:
        res = client.stop_record()
        raw = Path(res.output_path)
        print(f"■ OBS 録画停止: {raw}")

    time.sleep(2.0)
    subprocess.run([
        "ffmpeg", "-y", "-i", str(raw), "-i", str(WAV_PATH),
        "-vf", f"subtitles={SRT_PATH.name}:force_style='FontName=Meiryo,FontSize=22,PrimaryColour=&H00FFFFFF,OutlineColour=&H00000000,Outline=2,MarginV=35'",
        "-map", "0:v:0", "-map", "1:a:0", "-c:v", "libx264", "-preset", "fast", "-crf", "18",
        "-c:a", "aac", "-b:a", "192k", "-shortest", str(OUTPUT_MP4)
    ], cwd=str(WORK_DIR), check=True)
    print(f"✅ 完成動画が出力されました: {OUTPUT_MP4}")

if __name__ == "__main__":
    main()
