import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np

from robin.app import create_app
from robin.speech import voice_match

SECOND = np.zeros(16000, dtype="<i2").tobytes()


class VoiceRouteTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.app = create_app(Path(folder.name) / "jobs.sqlite3", web_enabled=False)
        for name, value in (("ready", True), ("numbers", np.full(256, 1 / 16))):
            fake = patch.object(voice_match.VoiceMatch, name, return_value=value)
            fake.start()
            self.addCleanup(fake.stop)
        self.client = self.app.test_client()
        self.client.get("/")
        with self.client.session_transaction() as session:
            self.headers = {"X-Room-Token": session["token"]}
        self.voice = {"numbers": [1 / 16] * 256, "power": .01}

    def numbers(self, pcm, kind="application/octet-stream"):
        return self.client.post("/voice/numbers", data=pcm, headers=self.headers, content_type=kind)

    def test_a_piece_of_sound_gives_its_numbers_and_nothing_is_saved(self):
        reply = self.numbers(SECOND)
        self.assertEqual(reply.json["numbers"], [.0625] * 256)
        self.assertEqual(self.numbers(SECOND * 3).status_code, 200)
        self.assertIn(b'data-your-voice="null"', self.client.get("/talk").data)

    def test_wrong_sound_is_refused(self):
        for pcm, kind, status in ((SECOND[:8000], None, 400), (SECOND * 5, None, 400), (SECOND[:-1], None, 400), (SECOND, "text/plain", 415)):
            self.assertEqual(self.numbers(pcm, kind or "application/octet-stream").status_code, status)
        self.assertEqual(self.client.post("/voice/numbers", data=SECOND).status_code, 403)

    def test_a_broken_model_does_not_break_the_call(self):
        with patch.object(voice_match.VoiceMatch, "numbers", side_effect=RuntimeError):
            self.assertEqual(self.numbers(SECOND).status_code, 503)

    def test_the_voice_is_saved_and_deleted_only_when_the_user_asks(self):
        self.assertEqual(self.client.post("/voice/keep", json=self.voice, headers=self.headers).status_code, 204)
        page = self.client.get("/talk").get_data(as_text=True)
        self.assertIn("&#34;power&#34;: 0.01", page)
        self.assertEqual(self.client.post("/voice/forget", json={}, headers=self.headers).status_code, 204)
        self.assertIn(b'data-your-voice="null"', self.client.get("/talk").data)

    def test_only_a_real_voice_can_be_saved(self):
        for wrong in ([], {}, {**self.voice, "numbers": [1] * 5}, {**self.voice, "numbers": ["1"] * 256}, {**self.voice, "power": 0},
                      {**self.voice, "power": None}, {**self.voice, "power": True},
                      {**self.voice, "numbers": [0] * 256}, {**self.voice, "numbers": [10 ** 400, *[0] * 255]}):
            self.assertEqual(self.client.post("/voice/keep", json=wrong, headers=self.headers).status_code, 400, wrong)
        text = json.dumps(self.voice).replace("0.01", "NaN")
        self.assertEqual(self.client.post("/voice/keep", data=text, content_type="application/json", headers=self.headers).status_code, 400)

    def test_the_switch_and_a_missing_model_hide_it(self):
        self.app.config["YOUR_VOICE"] = False
        self.assertNotIn(b"data-voice-numbers", self.client.get("/talk").data)
        self.assertEqual(self.numbers(SECOND).status_code, 404)
        self.app.config["YOUR_VOICE"] = True
        with patch.object(voice_match.VoiceMatch, "ready", return_value=False):
            self.assertNotIn(b"data-voice-numbers", self.client.get("/talk").data)

    def test_a_saved_voice_can_be_deleted_also_when_the_check_is_off(self):
        self.client.post("/voice/keep", json=self.voice, headers=self.headers)
        self.app.config["YOUR_VOICE"] = False
        page = self.client.get("/talk").data
        self.assertIn(b'data-voice-saved="1"', page)
        self.assertNotIn(b"data-your-voice", page)
        self.assertEqual(self.client.post("/voice/forget", json={}, headers=self.headers).status_code, 204)
        self.assertNotIn(b"data-voice-forget", self.client.get("/talk").data)


@unittest.skipUnless(voice_match.VoiceMatch().ready(), "The voice model is not installed")
class RealVoiceTests(unittest.TestCase):
    def test_two_robin_voices_are_different_and_each_is_like_itself(self):
        from robin.speech import kokoro_voice
        if not kokoro_voice.available("am_michael"):
            self.skipTest("The Kokoro voices are not installed")
        speak, match = kokoro_voice.KokoroVoice(), voice_match.VoiceMatch()

        def numbers(text, voice):
            audio = np.concatenate([part for part, _ in speak.sentences(text, voice)])
            at_16k = np.interp(np.arange(0, len(audio), 1.5), np.arange(len(audio)), audio)
            return match.numbers((at_16k * 32767).astype("<i2").tobytes())
        lines = "Tell me about the last project you worked on.", "What was the hardest part for your team?"
        woman, man = ([numbers(line, voice) for line in lines] for voice in (None, "am_michael"))
        self.assertGreater(woman[0] @ woman[1], .45)
        self.assertGreater(man[0] @ man[1], .45)
        self.assertLess(woman[0] @ man[0], .3)


if __name__ == "__main__":
    unittest.main()
