"""Local SoulX-FlashHead Lite worker. Same socket and /speak API as ampixa_server.py.

Run it from the FlashHead code folder (the model reads its settings from a relative path).
"""
import fcntl
from http.server import BaseHTTPRequestHandler
import io
from itertools import islice
import math
import os
from pathlib import Path
from socketserver import ThreadingMixIn, UnixStreamServer
import subprocess
import tempfile
import threading
import time
import wave

import numpy as np

SOURCES = {"woman": Path(__file__).with_name("portraits") / "robin-source.webp", "man": Path(__file__).with_name("portraits") / "robin-man-source.webp"}
MODELS = Path(os.environ.get("FLASHHEAD_MODELS", Path.home() / ".local/share/avatar-interview/flashhead/models"))
CODEC = ["-c:v", "libvpx-vp9", "-deadline", "realtime", "-cpu-used", "7", "-pix_fmt", "yuv420p",
         "-row-mt", "1", "-crf", "24", "-b:v", "0", "-c:a", "libopus", "-b:a", "64k"]
FEATHER = 32
EDGE = (np.arange(1, FEATHER + 1) / FEATHER)[np.newaxis, :, np.newaxis]


def square_box(width, height):
    """The centered square the model sees: (left, size)."""
    size = min(width, height)
    return (width - size) // 2, size


def place_face(photo, face):
    """Put the model's square face back into the full photo, so the framing matches the still picture."""
    import cv2
    height, width = photo.shape[:2]
    left, size = square_box(width, height)
    top = (height - size) // 2
    face = cv2.resize(face, (size, size), interpolation=cv2.INTER_CUBIC)
    frame = photo.copy()
    frame[top:top + size, left:left + size] = face
    for start, ramp in ((0, EDGE), (size - FEATHER, EDGE[:, ::-1])):
        columns = slice(left + start, left + start + FEATHER)
        mixed = ramp * face[:, start:start + FEATHER] + (1 - ramp) * photo[top:top + size, columns]
        frame[top:top + size, columns] = mixed.round().astype(np.uint8)
    return frame


def frame_count(samples, rate, fps):
    """Frames that cover the voice. The model pads the voice, so it makes a few more."""
    return math.ceil(samples / rate * fps)


def read_wav(data):
    """16-bit samples as floats, and the sample rate. Raises ValueError for anything else."""
    with wave.open(io.BytesIO(data)) as sound:
        if sound.getsampwidth() != 2 or not sound.getnframes():
            raise ValueError("Expected a non-empty 16-bit WAV")
        samples = np.frombuffer(sound.readframes(sound.getnframes()), dtype="<i2")
        if sound.getnchannels() > 1:
            samples = samples.reshape(-1, sound.getnchannels()).mean(axis=1)
        return samples.astype(np.float32) / 32768, sound.getframerate()


class Face:
    def __init__(self):
        from PIL import Image
        from flash_head.inference import get_base_data, get_infer_params, get_pipeline
        self.pipeline = get_pipeline(world_size=1, ckpt_dir=str(MODELS / "SoulX-FlashHead-1_3B"),
                                     wav2vec_dir=str(MODELS / "wav2vec2-base-960h"), model_type="lite")
        photos = {name: Image.open(path).convert("RGB") for name, path in SOURCES.items() if path.is_file()}
        # The model reads a folder of PNG files and names each person after the file.
        with tempfile.TemporaryDirectory() as folder:
            for name, photo in photos.items():
                photo.save(Path(folder) / f"{name}.png")
            get_base_data(self.pipeline, cond_image_path_or_dir=folder, base_seed=42, use_face_crop=False)
        self.params = get_infer_params()
        self.photos = {name: np.asarray(photo) for name, photo in photos.items()}

    def frames(self, samples, rate, figure):
        """Yield full-size frames for the voice, piece by piece."""
        import librosa
        import torch
        from flash_head.inference import get_audio_embedding, run_pipeline
        p = self.params
        speech = librosa.resample(samples, orig_sr=rate, target_sr=p["sample_rate"])
        motion = p["motion_frames_num"]
        step = (p["frame_num"] - motion) * p["sample_rate"] // p["tgt_fps"]
        speech = np.concatenate([speech, np.zeros(-len(speech) % step, dtype=speech.dtype)])
        recent = np.zeros(p["sample_rate"] * p["cached_audio_duration"], dtype=np.float32)
        end = p["cached_audio_duration"] * p["tgt_fps"]
        self.pipeline.reset_person_name(figure)
        for piece in speech.reshape(-1, step):
            recent = np.concatenate([recent[len(piece):], piece])
            embedding = get_audio_embedding(self.pipeline, recent, end - p["frame_num"], end)
            with torch.no_grad():
                video = run_pipeline(self.pipeline, embedding)[motion:].cpu().numpy().astype(np.uint8)
            for face in video:
                yield place_face(self.photos[figure], face)

    def render(self, wav, target, ffmpeg, figure="woman"):
        samples, rate = read_wav(wav)
        height, width = self.photos[figure].shape[:2]
        with tempfile.TemporaryDirectory(dir=target.parent) as folder:
            sound = Path(folder) / "voice.wav"
            sound.write_bytes(wav)
            encoder = subprocess.Popen(
                [ffmpeg, "-nostdin", "-loglevel", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24",
                 "-s", f"{width}x{height}", "-r", str(self.params["tgt_fps"]), "-i", "-", "-i", str(sound),
                 *CODEC, "-shortest", str(target)], stdin=subprocess.PIPE)
            try:
                needed = frame_count(len(samples), rate, self.params["tgt_fps"])
                for frame in islice(self.frames(samples, rate, figure), needed):
                    encoder.stdin.write(frame.tobytes())
                encoder.stdin.close()
                if encoder.wait(timeout=30):
                    raise RuntimeError("Encoding failed")
            finally:
                if encoder.poll() is None:
                    encoder.kill()
                    encoder.wait()


class RenderServer(ThreadingMixIn, UnixStreamServer):
    daemon_threads = True


class Speak(BaseHTTPRequestHandler):
    def do_POST(self):
        if self.path != "/speak":
            return self.send_error(404)
        figure = self.headers.get("X-Robin-Figure", "woman")
        if figure not in self.server.face.photos:
            return self.send_error(404)
        try:
            size = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            return self.send_error(400)
        if not 44 <= size <= 6_000_000:
            return self.send_error(413)
        self.connection.settimeout(10)
        wav = self.rfile.read(size)
        if len(wav) != size or wav[:4] != b"RIFF" or wav[8:12] != b"WAVE":
            return self.send_error(400)
        try:
            read_wav(wav)
        except (wave.Error, ValueError, EOFError):
            return self.send_error(400)
        if not self.server.gpu.acquire(timeout=2):
            print("Face busy: sent 503", flush=True)
            self.send_response(503)
            self.send_header("Retry-After", "1")
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        try:
            with tempfile.TemporaryDirectory(dir=self.server.runtime) as folder:
                web = Path(folder) / "face.webm"
                started = time.monotonic()
                self.server.face.render(wav, web, self.server.ffmpeg, figure)
                data = web.read_bytes()
                print(f"Rendered {len(wav)} bytes of voice in {time.monotonic() - started:.1f} s", flush=True)
        except Exception as exc:
            print(f"Avatar render failed ({type(exc).__name__}: {exc})", flush=True)
            return self.send_error(503)
        finally:
            self.server.gpu.release()
        self.send_response(200)
        self.send_header("Content-Type", "video/webm")
        self.send_header("X-Robin-Face", "flashhead")
        self.send_header("X-Robin-Figure", figure)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *_):
        pass


def silent_wav(seconds=1, rate=16000):
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as sound:
        sound.setnchannels(1)
        sound.setsampwidth(2)
        sound.setframerate(rate)
        sound.writeframes(bytes(2 * rate * seconds))
    return buffer.getvalue()


if __name__ == "__main__":
    runtime = Path(os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}")
    address = runtime / "robin-speaking.sock"
    os.umask(0o077)
    with (runtime / "robin-speaking.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        face = Face()
        ffmpeg = os.environ.get("ROBIN_FFMPEG", "/usr/bin/ffmpeg")
        # The first piece builds GPU kernels (minutes). Do it now, not on Robin's first question.
        with tempfile.TemporaryDirectory(dir=runtime) as folder:
            face.render(silent_wav(), Path(folder) / "warm.webm", ffmpeg)
        address.unlink(missing_ok=True)
        with RenderServer(str(address), Speak) as server:
            server.runtime = runtime
            server.face = face
            server.ffmpeg = ffmpeg
            server.gpu = threading.Lock()
            print("FlashHead face ready", flush=True)
            try:
                server.serve_forever()
            finally:
                address.unlink(missing_ok=True)
