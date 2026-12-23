import http.client
import io
import json
import socket
import subprocess
import tempfile
import threading
import unittest
import wave
from pathlib import Path
from unittest.mock import patch

import numpy as np

from flashhead_server import (EDGE, Face, RenderServer, Speak, frame_count, place_face, read_wav, silent_wav,
                              square_box)


class UnixConnection(http.client.HTTPConnection):
    def __init__(self, path):
        super().__init__("localhost", timeout=10)
        self.path = path

    def connect(self):
        self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.sock.connect(self.path)


class FakeFace:
    def __init__(self):
        self.calls = []
        self.photos = {"woman": None, "man": None}

    def render(self, wav, target, ffmpeg, figure):
        self.calls.append(wav)
        self.figure = figure
        target.write_bytes(b"\x1a\x45\xdf\xa3 video")


class PictureTests(unittest.TestCase):
    def test_square_is_centered_in_the_wide_photo(self):
        self.assertEqual(square_box(960, 576), (192, 576))

    def test_edge_fades_in_over_32_columns(self):
        weight = EDGE.ravel()
        self.assertEqual(len(weight), 32)
        self.assertAlmostEqual(weight[0], 1 / 32)
        self.assertEqual(weight[-1], 1)

    def test_face_goes_back_into_the_photo(self):
        photo = np.zeros((576, 960, 3), dtype=np.uint8)
        face = np.full((512, 512, 3), 200, dtype=np.uint8)
        frame = place_face(photo, face)
        self.assertEqual(frame.shape, photo.shape)
        self.assertTrue((frame[:, :192] == 0).all())
        self.assertTrue((frame[:, 768:] == 0).all())
        self.assertTrue((frame[:, 300:660] == 200).all())
        self.assertLess(frame[0, 192, 0], 20)
        self.assertLess(frame[0, 767, 0], 20)


class SoundTests(unittest.TestCase):
    def test_reads_rate_and_samples(self):
        samples, rate = read_wav(silent_wav(seconds=1, rate=16000))
        self.assertEqual(rate, 16000)
        self.assertEqual(len(samples), 16000)
        self.assertFalse(samples.any())

    def test_rejects_other_sample_sizes_and_empty_sound(self):
        for width, frames in ((1, 1600), (3, 1600), (2, 0)):
            buffer = io.BytesIO()
            with wave.open(buffer, "wb") as sound:
                sound.setnchannels(1)
                sound.setsampwidth(width)
                sound.setframerate(16000)
                sound.writeframes(bytes(width * frames))
            with self.assertRaises(ValueError):
                read_wav(buffer.getvalue())

    def test_frames_cover_the_voice_and_no_more(self):
        self.assertEqual(frame_count(16000, 16000, 25), 25)
        self.assertEqual(frame_count(16001, 16000, 25), 26)
        self.assertEqual(frame_count(22050 * 10.76, 22050, 25), 269)


class WorkerTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.address = str(Path(folder.name) / "face.sock")
        self.server = RenderServer(self.address, Speak)
        self.server.runtime = Path(folder.name)
        self.server.face = FakeFace()
        self.server.ffmpeg = "ffmpeg"
        self.server.gpu = threading.Lock()
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)

    def post(self, body, path="/speak", figure=None):
        connection = UnixConnection(self.address)
        connection.request("POST", path, body, {"Content-Type": "audio/wav", **({"X-Robin-Figure": figure} if figure else {})})
        reply = connection.getresponse()
        self.face_header = reply.getheader("X-Robin-Face")
        self.figure_header = reply.getheader("X-Robin-Figure")
        self.retry_header = reply.getheader("Retry-After")
        return reply.status, reply.read()

    def test_returns_the_video(self):
        status, data = self.post(silent_wav())
        self.assertEqual(status, 200)
        self.assertEqual(self.face_header, "flashhead")
        self.assertTrue(data.startswith(b"\x1a\x45\xdf\xa3"))
        self.assertEqual(self.server.face.calls, [silent_wav()])

    def test_shows_the_person_that_was_asked_for(self):
        for asked, shown in ((None, "woman"), ("man", "man")):
            self.assertEqual(self.post(silent_wav(), figure=asked)[0], 200)
            self.assertEqual((self.server.face.figure, self.figure_header), (shown, shown))
        self.server.face.photos = {"woman": None}
        self.assertEqual(self.post(silent_wav(), figure="man")[0], 404)
        self.assertEqual(len(self.server.face.calls), 2)

    def test_rejects_what_is_not_a_wav(self):
        self.assertEqual(self.post(b"x" * 100)[0], 400)
        self.assertEqual(self.post(b"", "/other")[0], 404)
        self.assertEqual(self.post(silent_wav(seconds=0))[0], 400)
        connection = UnixConnection(self.address)
        connection.putrequest("POST", "/speak")
        connection.putheader("Content-Length", "6000001")
        connection.endheaders()
        self.assertEqual(connection.getresponse().status, 413)
        self.assertEqual(self.server.face.calls, [])

    def test_busy_gpu_asks_to_retry(self):
        self.server.gpu.acquire()
        try:
            self.assertEqual(self.post(silent_wav())[0], 503)
            self.assertEqual(self.retry_header, "1")
        finally:
            self.server.gpu.release()

    def test_render_failure_is_reported(self):
        def broken(*_):
            raise RuntimeError("no GPU")
        self.server.face.render = broken
        self.assertEqual(self.post(silent_wav())[0], 503)
        self.assertTrue(self.server.gpu.acquire(blocking=False))
        self.server.gpu.release()


class StubFace(Face):
    """The real render and encoder, with plain frames instead of the model."""
    def __init__(self, frames=40, broken=False):
        self.params = {"tgt_fps": 25}
        self.photos = {"woman": np.zeros((576, 960, 3), dtype=np.uint8)}
        self.count, self.broken = frames, broken

    def frames(self, samples, rate, figure):
        for number in range(self.count):
            if self.broken and number == 5:
                raise RuntimeError("model failed")
            yield self.photos[figure]


class RenderTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.target = Path(folder.name) / "face.webm"

    def test_video_is_as_long_as_the_voice(self):
        StubFace(frames=40).render(silent_wav(seconds=1), self.target, "/usr/bin/ffmpeg")
        probe = subprocess.run(["ffprobe", "-v", "error", "-count_frames", "-select_streams", "v:0",
                                "-show_entries", "stream=nb_read_frames,width,height", "-of", "json", str(self.target)],
                               capture_output=True, text=True, check=True)
        stream = json.loads(probe.stdout)["streams"][0]
        self.assertEqual((stream["width"], stream["height"]), (960, 576))
        self.assertIn(int(stream["nb_read_frames"]), (24, 25))

    def test_model_error_is_kept_and_the_encoder_stops(self):
        started = []
        real_popen = subprocess.Popen

        def watch(*args, **options):
            started.append(real_popen(*args, **options))
            return started[-1]
        with patch("flashhead_server.subprocess.Popen", side_effect=watch):
            with self.assertRaisesRegex(RuntimeError, "model failed"):
                StubFace(broken=True).render(silent_wav(seconds=1), self.target, "/usr/bin/ffmpeg")
        self.assertIsNotNone(started[0].poll())


if __name__ == "__main__":
    unittest.main()
