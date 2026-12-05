"""Build Robin's stock videos with the local face worker."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root))
from room_engine import LocalConnection, Speech


def render(wav, natural, script=None):
    runtime = Path(os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}")
    headers = {"Content-Type": "audio/wav"}
    if natural:
        headers["X-Robin-Motion"] = "natural"
        if script:
            headers["X-Robin-Script"] = json.dumps(script)
    deadline = time.monotonic() + 90
    while True:
        conn = LocalConnection(runtime / "robin-speaking.sock", timeout=90)
        try:
            conn.request("POST", "/speak", wav, headers)
            reply = conn.getresponse()
            if reply.status == 200:
                data = reply.read()
                if not data.startswith(bytes.fromhex("1a45dfa3")):
                    raise ValueError("Expected WebM")
                return data
            if reply.status != 503 or reply.getheader("Retry-After") != "1" or time.monotonic() + 1 >= deadline:
                raise RuntimeError(f"Renderer returned {reply.status}")
        finally:
            conn.close()
        print("The face worker is busy. Retrying this clip.", flush=True)
        time.sleep(1)


def build(natural):
    from speaking_avatar import FIXED_CLIPS, WELCOME

    folder = root / "static/robin"
    voice = Speech()
    with tempfile.TemporaryDirectory() as directory:
        temp = Path(directory)
        for line, relative in FIXED_CLIPS.items():
            original = folder / relative
            if natural:
                target = folder / "natural" / relative
                target.parent.mkdir(parents=True, exist_ok=True)
                wav = temp / "voice.wav"
                args = ["/usr/bin/ffmpeg", "-v", "error", "-y"]
                subprocess.run([*args, "-i", original, "-vn", "-ac", "1", "-ar", "22050", wav], check=True)
                clip = temp / "render.webm"
                clip.write_bytes(render(wav.read_bytes(), True, line))
                # Keep the original Opus packets so changing the face never changes the voice.
                subprocess.run([*args, "-i", clip, "-i", original, "-map", "0:v:0", "-map", "1:a:0",
                                "-c", "copy", temp / "result.webm"], check=True)
                data = (temp / "result.webm").read_bytes()
            elif line != WELCOME:
                original.parent.mkdir(parents=True, exist_ok=True)
                target = original
                data = render(voice.speak(line), False)
            else:
                continue
            with tempfile.TemporaryDirectory(dir=target.parent) as staging:
                pending = Path(staging) / target.name
                pending.write_bytes(data)
                pending.replace(target)
            print(target.name, len(data), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--natural", action="store_true", help="Rebuild calmer versions from the stock audio.")
    build(parser.parse_args().natural)
