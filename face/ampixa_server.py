"""Local Ampixa worker. The two call rooms share one GPU and send only Robin's audio."""
import fcntl
from http.server import BaseHTTPRequestHandler
import json
import os
from pathlib import Path
from socketserver import ThreadingMixIn, UnixStreamServer
import subprocess
import tempfile
import threading

from ampixa_talkinghead import Avatar
from ampixa_talkinghead.detector import FaceLandmarks

from fast_face import FastFace
from video_corners import encode_with_corners, recording_poses, wav_poses


class RenderServer(ThreadingMixIn, UnixStreamServer):
    daemon_threads = True


class Speak(BaseHTTPRequestHandler):
    def do_POST(self):
        if self.path != "/speak":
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
        if not self.server.gpu.acquire(timeout=2):
            self.send_response(503)
            self.send_header("Retry-After", "1")
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        try:
            with tempfile.TemporaryDirectory(dir=self.server.runtime) as folder:
                base = Path(folder)
                sound, clip, web = base / "voice.wav", base / "face.mp4", base / "face.webm"
                sound.write_bytes(wav)
                natural = self.headers.get("X-Robin-Motion") == "natural"
                self.server.avatar.kw["overall_ctrl_info"] = self.server.profiles[natural]
                style = {"emotion": "neutral", "head_motion": .75} if natural else {}
                codec = ["-c:v", "libvpx-vp9", "-deadline", "realtime", "-cpu-used", "7", "-pix_fmt", "yuv420p",
                         "-row-mt", "1", "-crf", "29", "-b:v", "0", "-c:a", "libopus", "-b:a", "64k"]
                poses = wav_poses(wav) if natural else []
                if natural and not poses and "X-Robin-Script" in self.headers:
                    try:
                        script = json.loads(self.headers["X-Robin-Script"])
                        if isinstance(script, str):
                            poses = recording_poses(sound, script, self.server.ffmpeg)
                    except (ImportError, ValueError, RuntimeError, subprocess.SubprocessError):
                        print("No recorded sound timings; keeping model movement.", flush=True)
                live = None
                if poses and self.server.fast:
                    try:
                        live = self.server.fast.frames(str(sound), **style)
                    except Exception as exc:
                        print(f"Fast face render failed ({type(exc).__name__}). Using the standard render from now on.", flush=True)
                        self.server.fast = None
                if not live:
                    self.server.avatar.speak(str(sound), str(clip), **style)
                if live:
                    encode_with_corners(sound, web, poses, self.server.detector, self.server.ffmpeg, codec,
                                        30 + live.count/25, live)
                elif poses:
                    encode_with_corners(clip, web, poses, self.server.detector, self.server.ffmpeg, codec)
                else:
                    subprocess.run([self.server.ffmpeg, "-nostdin", "-loglevel", "error", "-i", str(clip),
                                    *codec, str(web)], check=True, timeout=30)
                data = web.read_bytes()
        except Exception as exc:
            print(f"Avatar render failed ({type(exc).__name__})", flush=True)
            return self.send_error(503)
        finally:
            self.server.gpu.release()
        self.send_response(200)
        self.send_header("Content-Type", "video/webm")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *_):
        pass


if __name__ == "__main__":
    runtime = Path(os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}")
    address = runtime / "robin-speaking.sock"
    os.umask(0o077)
    with (runtime / "robin-speaking.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        renderer = os.environ.get("ROBIN_RENDERER", "onnx-cuda")
        avatar = Avatar(str(Path(__file__).with_name("portraits") / "robin-source.webp"), renderer=renderer)
        address.unlink(missing_ok=True)
        with RenderServer(str(address), Speak) as server:
            server.runtime = runtime
            server.avatar = avatar
            server.detector = FaceLandmarks()
            fast = renderer == "onnx-cuda" and os.environ.get("ROBIN_FAST_RENDER", "1") != "0"
            server.fast = FastFace(avatar) if fast else None
            original = avatar.kw["overall_ctrl_info"]
            # The pinned model uses vad_alpha to scale expressions around the source face.
            server.profiles = {False: original, True: {**original, "vad_alpha": .80}}
            server.ffmpeg = os.environ.get("ROBIN_FFMPEG", "/usr/bin/ffmpeg")
            server.gpu = threading.Lock()
            try:
                server.serve_forever()
            finally:
                server.detector.close()
                address.unlink(missing_ok=True)
