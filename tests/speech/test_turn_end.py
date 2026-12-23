import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np

from robin.app import create_app
from robin.models import model_dir
from robin.speech.turn_end import RATE, SECONDS, TurnEnd, last_seconds

VOICE = model_dir() / "voice.onnx"


def spoken(text):
    from piper import PiperVoice, SynthesisConfig
    voice = PiperVoice.load(VOICE)
    pcm = b"".join(chunk.audio_int16_bytes for chunk in voice.synthesize(text, SynthesisConfig(volume=.9, noise_scale=0, noise_w_scale=0)))
    speech = np.frombuffer(pcm, dtype="<i2").astype(np.float32)
    times = np.arange(0, len(speech) / voice.config.sample_rate, 1 / RATE)
    resampled = np.interp(times, np.arange(len(speech)) / voice.config.sample_rate, speech)
    return np.concatenate([resampled, np.zeros(RATE // 2)]).astype("<i2").tobytes()


class LastSecondsTests(unittest.TestCase):
    def test_short_audio_gets_silence_in_front(self):
        result = last_seconds(np.ones(RATE, dtype=np.float32))
        self.assertEqual(len(result), SECONDS * RATE)
        self.assertEqual(result[0], 0)
        self.assertEqual(result[-1], 1)

    def test_long_audio_keeps_the_end(self):
        samples = np.arange(12 * RATE, dtype=np.float32)
        self.assertEqual(last_seconds(samples)[-1], samples[-1])
        self.assertEqual(len(last_seconds(samples)), SECONDS * RATE)


@unittest.skipUnless(TurnEnd().ready() and VOICE.is_file(), "local turn model or voice missing")
class RealTurnModelTests(unittest.TestCase):
    def test_finished_sentence_and_unfinished_sentence(self):
        model = TurnEnd()
        self.assertGreater(model.chance_complete(spoken("I led the billing project for two years.")), .5)
        self.assertLess(model.chance_complete(spoken("I led the billing project and the main problem was")), .5)

    def test_silence_is_not_a_finished_turn(self):
        self.assertEqual(TurnEnd().chance_complete(np.zeros(RATE, dtype="<i2").tobytes()), 0.0)


class TurnEndRouteTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.app = create_app(Path(folder.name) / "jobs.sqlite3", web_enabled=False)
        self.client = self.app.test_client()
        self.client.get("/")
        with self.client.session_transaction() as state:
            self.headers = {"X-Room-Token": state["token"]}
        patcher = patch("robin.interview.room.TurnEnd.ready", return_value=True)
        patcher.start()
        self.addCleanup(patcher.stop)

    def ask(self, data=b"abcd", headers=None):
        return self.client.post("/room/turn-end", headers=headers or self.headers,
                                content_type="application/octet-stream", data=data)

    def test_gives_the_chance_that_the_turn_is_complete(self):
        with patch("robin.interview.room.TurnEnd.chance_complete", return_value=.12345) as chance:
            self.assertEqual(self.ask().json, {"complete": .123})
        chance.assert_called_once_with(b"abcd")

    def test_takes_eight_seconds_of_audio(self):
        eight_seconds = bytes(SECONDS * RATE * 2)
        with patch("robin.interview.room.TurnEnd.chance_complete", return_value=.9) as chance:
            self.assertEqual(self.ask(data=eight_seconds).status_code, 200)
        chance.assert_called_once_with(eight_seconds)

    def test_switch_off_hides_the_check(self):
        self.app.config["TURN_END"] = False
        self.assertEqual(self.ask().status_code, 404)

    def test_rejects_bad_audio_and_missing_token(self):
        self.assertEqual(self.ask(data=b"abc").status_code, 400)
        self.assertEqual(self.ask(data=b"a" * (10 * RATE * 2 + 2)).status_code, 400)
        self.assertEqual(self.ask(headers={"X-Room-Token": "wrong"}).status_code, 403)

    def test_model_failure_is_reported(self):
        with patch("robin.interview.room.TurnEnd.chance_complete", side_effect=RuntimeError("broken")):
            self.assertEqual(self.ask().status_code, 503)


if __name__ == "__main__":
    unittest.main()
