"""Build Robin's stock videos with the local face worker."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time

root = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(root))
from robin.language_model import LocalConnection
from robin.speech.voice import Speech, uses_kokoro


def render(wav, natural, script=None, face=None, figure="woman"):
    runtime = Path(os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}")
    headers = {"Content-Type": "audio/wav"}
    if natural:
        headers["X-Robin-Motion"] = "natural"
        if script:
            headers["X-Robin-Script"] = json.dumps(script)
    if figure != "woman":
        headers["X-Robin-Figure"] = figure
    deadline = time.monotonic() + 90
    while True:
        conn = LocalConnection(runtime / "robin-speaking.sock", timeout=90)
        try:
            conn.request("POST", "/speak", wav, headers)
            reply = conn.getresponse()
            if reply.status == 200:
                if face and reply.getheader("X-Robin-Face") != face:
                    raise RuntimeError(f"The running face worker is not {face}. Start robin-speaking-{face}.service.")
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


def build_kokoro(figure):
    """The stock clips again with the Kokoro voice and the FlashHead face, so one call has one voice."""
    from robin.figures import FIGURES, voice_of
    from robin.speech.speaking_avatar import FIXED_CLIPS

    os.environ["INTERVIEW_VOICE"] = "kokoro"
    if not uses_kokoro(voice_of(figure)):
        raise SystemExit("The Kokoro voice files are missing. Run python -m robin.setup_models first.")
    voice = Speech()
    for line, relative in FIXED_CLIPS.items():
        target = root / "robin/static" / FIGURES[figure]["folder"] / "kokoro" / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        data = render(voice.speak(line, voice_of(figure)), True, line, "flashhead", figure)
        with tempfile.TemporaryDirectory(dir=target.parent) as staging:
            pending = Path(staging) / target.name
            pending.write_bytes(data)
            pending.replace(target)
        print(target.name, len(data), flush=True)


def build(natural, flashhead=False):
    from robin.speech.speaking_avatar import FIXED_CLIPS, WELCOME

    folder = root / "robin/static/robin"
    os.environ["INTERVIEW_VOICE"] = "piper"  # These stock clips hold the Piper voice.
    voice = Speech()
    with tempfile.TemporaryDirectory() as directory:
        temp = Path(directory)
        for line, relative in FIXED_CLIPS.items():
            original = folder / relative
            if natural or flashhead:
                target = folder / ("flashhead" if flashhead else "natural") / relative
                target.parent.mkdir(parents=True, exist_ok=True)
                wav = temp / "voice.wav"
                args = ["/usr/bin/ffmpeg", "-v", "error", "-y"]
                subprocess.run([*args, "-i", original, "-vn", "-ac", "1", "-ar", "22050", wav], check=True)
                clip = temp / "render.webm"
                clip.write_bytes(render(wav.read_bytes(), natural, line, "flashhead" if flashhead else None))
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
    parser.add_argument("--flashhead", action="store_true", help="Rebuild the clips with the FlashHead worker.")
    parser.add_argument("--kokoro", action="store_true", help="Make the clips with the Kokoro voice and FlashHead.")
    parser.add_argument("--figure", default="woman", choices=["woman", "man"], help="Works only with --kokoro.")
    options = parser.parse_args()
    if options.figure != "woman" and not options.kokoro:
        parser.error("--figure needs --kokoro")
    if options.kokoro:
        build_kokoro(options.figure)
    else:
        build(options.natural, options.flashhead)
