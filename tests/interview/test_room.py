import json
import os
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from robin.app import create_app
from robin.interview.coaching import FOCUS, coach_turn
from robin.interview.room import PCM_LIMIT, questions_for
from robin.language_model import LocalCoach
from robin.speech.voice import Speech
from tests.sample_plans import use_sample_model

STOCK_CLIPS = (Path(__file__).parents[2] / "robin/static/robin/welcome.webm").is_file()
NEEDS_CLIPS = unittest.skipUnless(STOCK_CLIPS, "Build the stock clips with face/tools/make_followup_videos.py")


class InterviewTests(unittest.TestCase):
    def setUp(self):
        use_sample_model(self)
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.app = create_app(Path(self.directory.name) / "jobs.sqlite3", web_enabled=False)
        self.client = self.app.test_client()
        self.client.get("/")
        with self.client.session_transaction() as state:
            self.token = state["token"]
        self.headers = {"X-Room-Token": self.token}
        result = self.client.post("/jobs", data={"company": "Acme", "role": "FDE", "details": "SQL and API",
            "entry": "a" * 32, "token": self.token})
        self.job = result.location

    def test_private_dialogue_uses_the_saved_plan_and_switch(self):
        import re
        page = self.client.get(self.job + "/room").get_data(as_text=True)
        plan = re.search(r'data-plan="([0-9a-f]+)"', page)[1]
        route = self.job + "/room/dialogue"
        data = {"plan":plan, "index":0, "phase":"main", "prompt":"Tell me about your work.",
                "answer":"Who manages on-call at this company?"}
        response = self.client.post(route, json=data, headers=self.headers)
        self.assertEqual((response.status_code,response.json["move"],response.json["origin"]), (200,"explain","Your job post"))
        self.assertEqual(self.client.post(route, json={**data,"plan":"old"}, headers=self.headers).status_code,409)
        self.assertEqual(self.client.post(route, json={**data,"history":[{"you":1}]}, headers=self.headers).status_code,400)
        self.app.config["DIALOGUE"] = False
        self.assertIn('data-dialogue=""',self.client.get(self.job + "/room").get_data(as_text=True))
        self.assertEqual(self.client.post(route, json=data, headers=self.headers).status_code,404)

    def test_first_word_lips_can_be_switched_off_without_delaying_speech(self):
        for enabled in (True, False):
            self.app.config["FIRST_WORD_LIPS"] = enabled
            page = self.client.get(self.job + "/room").data
            self.assertIn(f'data-first-word-lips="{int(enabled)}"'.encode(), page)
            self.assertIn(b'data-fast-turns="1"', page)

    def test_fast_turn_sends_voice_before_any_video_work(self):
        from robin.speech.speaking_avatar import TURN_TYPE
        headers = {**self.headers, "Accept": TURN_TYPE}
        with patch("robin.speech.voice.Speech.speak", return_value=b"exact voice"), patch("robin.speech.speaking_avatar.render_face", return_value=b"face") as render:
            response = self.client.post("/room/speak", json={"text": "A new job question?"}, headers=headers, buffered=False)
            body = iter(response.response)
            self.assertEqual(response.mimetype, TURN_TYPE)
            self.assertEqual(int(response.headers["X-Robin-Audio-Bytes"]), 11)
            self.assertEqual(next(body), b"exact voice")
            render.assert_not_called()
            self.assertEqual(next(body), b"face")
            self.assertEqual(render.call_args.args[0], b"exact voice")
            response.close()

    @NEEDS_CLIPS
    def test_fast_turn_uses_fixed_clips_and_keeps_the_audio_switch(self):
        from robin.interview.coaching import FOCUS
        from robin.speech.speaking_avatar import TURN_TYPE
        headers = {**self.headers, "Accept": TURN_TYPE}
        with patch("robin.speech.speaking_avatar.render_face") as render, patch("robin.speech.voice.Speech.speak", return_value=b"voice") as voice:
            for question, _ in FOCUS.values():
                response = self.client.post("/room/speak", json={"text":question}, headers=headers)
                self.assertEqual(response.mimetype, "video/webm")
                self.assertTrue(response.data.startswith(bytes.fromhex("1a45dfa3")))
            voice.assert_not_called()
            self.app.config["FAST_TURNS"] = False
            response = self.client.post("/room/speak", json={"text":"Another question?"}, headers=headers)
            self.assertEqual((response.mimetype, response.data), ("audio/wav", b"voice"))
            render.assert_not_called()

    @patch.dict(os.environ, {"INTERVIEW_VOICE": "piper"})
    @NEEDS_CLIPS
    def test_stock_clips_match_the_motion_switch(self):
        from robin.speech.speaking_avatar import FIXED_CLIPS
        headers = {**self.headers, "Accept": "video/webm"}
        self.app.config["FACE"] = "ampixa"
        for enabled in (False, True):
            self.app.config["NATURAL_MOTION"] = enabled
            root = Path(self.app.static_folder) / "robin"
            if enabled:
                root /= "natural"
            for text, relative in FIXED_CLIPS.items():
                response = self.client.post("/room/speak", json={"text":text}, headers=headers)
                self.assertEqual(response.data, (root / relative).read_bytes())

    @patch.dict(os.environ, {"INTERVIEW_VOICE": "piper"})
    def test_new_face_uses_its_own_stock_clips_and_falls_back(self):
        from robin.speech.speaking_avatar import FIXED_CLIPS, WELCOME
        headers = {**self.headers, "Accept": "video/webm"}
        self.app.config.update(FACE="flashhead", NATURAL_MOTION=True)
        with tempfile.TemporaryDirectory() as folder:
            robin = Path(folder) / "robin"
            for relative in FIXED_CLIPS.values():
                for kind in ("natural", "flashhead"):
                    clip = robin / kind / relative
                    clip.parent.mkdir(parents=True, exist_ok=True)
                    clip.write_bytes(kind.encode() + b" " + relative.name.encode())
            (robin / "flashhead" / FIXED_CLIPS[WELCOME]).unlink()
            (robin / FIXED_CLIPS[WELCOME]).write_bytes(b"original welcome")
            self.app.static_folder = folder
            for text, relative in FIXED_CLIPS.items():
                kind = "natural" if text == WELCOME else "flashhead"
                response = self.client.post("/room/speak", json={"text": text}, headers=headers)
                self.assertEqual(response.data, (robin / kind / relative).read_bytes())
            self.app.config["NATURAL_MOTION"] = False
            response = self.client.post("/room/speak", json={"text": WELCOME}, headers=headers)
            self.assertEqual(response.data, b"original welcome")

    def test_kokoro_voice_uses_only_kokoro_stock_clips(self):
        from robin.speech.speaking_avatar import FIXED_CLIPS, WELCOME
        headers = {**self.headers, "Accept": "video/webm"}
        self.app.config.update(FACE="flashhead", NATURAL_MOTION=True)
        with tempfile.TemporaryDirectory() as folder, patch("robin.speech.speaking_avatar.uses_kokoro", return_value=True), \
                patch("robin.speech.speaking_avatar.render_face", return_value=b"live face") as render, \
                patch("robin.speech.voice.Speech.speak", return_value=b"kokoro voice") as voice:
            robin = Path(folder) / "robin"
            for relative in FIXED_CLIPS.values():
                for kind in ("natural", "flashhead", "kokoro"):
                    clip = robin / kind / relative
                    clip.parent.mkdir(parents=True, exist_ok=True)
                    clip.write_bytes(kind.encode() + b" " + relative.name.encode())
            self.app.static_folder = folder
            for text, relative in FIXED_CLIPS.items():
                response = self.client.post("/room/speak", json={"text": text}, headers=headers)
                self.assertEqual(response.data, (robin / "kokoro" / relative).read_bytes())
            voice.assert_not_called()
            (robin / "kokoro" / FIXED_CLIPS[WELCOME]).unlink()
            response = self.client.post("/room/speak", json={"text": WELCOME}, headers=headers)
            self.assertEqual(response.data, b"live face")
            self.app.config["FACE"] = "ampixa"
            response = self.client.post("/room/speak", json={"text": list(FIXED_CLIPS)[1]}, headers=headers)
            self.assertEqual(response.data, b"live face")
            self.assertEqual(render.call_count, 2)

    def test_face_wait_grows_with_the_voice(self):
        import io, wave
        buffer = io.BytesIO()
        with wave.open(buffer, "wb") as sound:
            sound.setnchannels(1)
            sound.setsampwidth(2)
            sound.setframerate(22050)
            sound.writeframes(bytes(2 * 22050 * 30))
        headers = {**self.headers, "Accept": "video/webm"}
        with patch("robin.speech.voice.Speech.speak", return_value=buffer.getvalue()), patch("robin.speech.speaking_avatar.LocalConnection") as factory:
            factory.return_value.getresponse.return_value.status = 503
            self.client.post("/room/speak", json={"text": "A long new question?"}, headers=headers)
        self.assertAlmostEqual(factory.call_args.kwargs["timeout"], 75, places=1)

    def test_face_service_must_match_the_face_switch(self):
        from robin.speech.speaking_avatar import render_face
        logger = Mock()
        with patch("robin.speech.speaking_avatar.LocalConnection") as factory:
            reply = factory.return_value.getresponse.return_value
            reply.status, reply.read.return_value = 200, b"video"
            reply.getheader.side_effect = lambda name, default=None: default
            self.assertEqual(render_face(b"wav", logger, face="flashhead"), b"")
            self.assertEqual(render_face(b"wav", logger, face="ampixa"), b"video")
            reply.getheader.side_effect = lambda name, default=None: "flashhead"
            self.assertEqual(render_face(b"wav", logger, face="flashhead"), b"video")
            self.assertEqual(render_face(b"wav", logger, face="ampixa"), b"")

    @NEEDS_CLIPS
    def test_avatar_video_and_audio_clients(self):
        from robin.speech.speaking_avatar import WELCOME
        video = {**self.headers, "Accept": "video/webm"}
        response = self.client.post("/room/speak", json={"text": WELCOME}, headers=video)
        self.assertEqual((response.status_code, response.mimetype), (200, "video/webm"))
        self.assertTrue(response.data.startswith(bytes.fromhex("1a45dfa3")))
        with patch("robin.speech.voice.Speech.speak", return_value=b"wav") as voice:
            for flag, headers in [(True, self.headers), (False, video)]:
                self.app.config["SPEAKING_AVATAR"] = flag
                reply = self.client.post("/room/speak", json={"text": WELCOME}, headers=headers)
                self.assertEqual((reply.mimetype, reply.data), ("audio/wav", b"wav"))
            self.assertEqual(voice.call_count, 2)

    def test_avatar_uses_exact_audio_and_recovers_when_offline(self):
        headers = {**self.headers, "Accept": "video/webm"}
        text = "How did you use Python?"
        with patch("robin.speech.voice.Speech.speak", return_value=b"exact wav") as voice, patch("robin.speech.speaking_avatar.LocalConnection") as factory:
            connection = factory.return_value
            connection.getresponse.return_value.status = 200
            connection.getresponse.return_value.getheader.return_value = "flashhead"
            connection.getresponse.return_value.read.return_value = b"generated video"
            result = self.client.post("/room/speak", json={"text": text}, headers=headers)
            self.assertEqual((result.mimetype, result.data), ("video/webm", b"generated video"))
            voice.assert_called_once_with(text)
            connection.request.assert_called_once_with("POST", "/speak", b"exact wav",
                                                       {"Content-Type":"audio/wav", "X-Robin-Motion":"natural"})
            self.app.config["NATURAL_MOTION"] = False
            self.client.post("/room/speak", json={"text": text}, headers=headers)
            connection.request.assert_called_with("POST", "/speak", b"exact wav", {"Content-Type":"audio/wav"})
            connection.request.side_effect = ConnectionRefusedError()
            result = self.client.post("/room/speak", json={"text": text}, headers=headers)
            self.assertEqual((result.mimetype, result.data), ("audio/wav", b"exact wav"))

    def test_sound_in_the_start_marker_moves_the_first_phone_without_shifting_the_next(self):
        import struct
        from robin.speech.mouth_cues import first_sound_alignment
        from piper.voice import PhonemeAlignment
        timings = [PhonemeAlignment(symbol, (), duration) for symbol, duration in [("^",4),("ʃ",3),("u",6)]]
        sound = struct.pack("<7h",0,0,-600,800,700,600,500)
        aligned = first_sound_alignment(sound, timings)
        self.assertEqual([(t.phoneme,t.num_samples) for t in aligned], [("^",2),("ʃ",5),("u",6)])
        self.assertEqual(first_sound_alignment(bytes(14),timings), timings)
        timings[1] = PhonemeAlignment("b", (), 3)
        self.assertEqual(first_sound_alignment(sound,timings)[1].phoneme, "b")

    def test_voice_file_keeps_audio_and_timed_lip_shapes(self):
        import io
        import struct
        import wave
        from types import SimpleNamespace
        from robin.speech.mouth_cues import add_mouth_cues
        buf = io.BytesIO()
        with wave.open(buf, "wb") as writer:
            writer.setparams((1, 2, 16000, 0, "NONE", "not compressed"))
            writer.writeframes(bytes(32000))
        original = buf.getvalue()
        sounds = [SimpleNamespace(phoneme=s, num_samples=4000) for s in ("m", "u", "i", "a")]
        tagged = add_mouth_cues(original, sounds, 16000)
        with wave.open(io.BytesIO(tagged), "rb") as reader:
            self.assertEqual(reader.readframes(16000), bytes(32000))
        self.assertEqual(tagged[len(original):][:4], b"rbvs")
        size = struct.unpack_from("<I", tagged, len(original) + 4)[0]
        start = len(original) + 8
        self.assertEqual(list(struct.iter_unpack("<IB", tagged[start:start+size])),
                         [(0, 3), (250, 1), (500, 2), (750, 0)])
        self.assertEqual(add_mouth_cues(original, None, 16000), original)

    def test_final_lip_contact_survives_trailing_silence(self):
        from types import SimpleNamespace
        from robin.speech.mouth_cues import add_mouth_cues
        for sound in ("b", "p", "m", "t", "a"):
            phones = [SimpleNamespace(phoneme=s, num_samples=800) for s in ("a", sound, ".", "_", "$")]
            data = add_mouth_cues(b"RIFF" + bytes(4) + b"WAVE", phones, 16000)
            self.assertEqual(b"rbcl" in data, sound in ("b", "p", "m"))

    def test_jaw_cues_keep_small_consonants_and_open_vowels_separate(self):
        import struct
        from types import SimpleNamespace
        from robin.speech.mouth_cues import add_mouth_cues
        sounds = [SimpleNamespace(phoneme=s, num_samples=1600) for s in ("s", "i", "ː", "m", "a")]
        data = add_mouth_cues(b"RIFF" + bytes(4) + b"WAVE", sounds, 16000)
        old_size = struct.unpack_from("<I", data, 16)[0]
        start = 20 + old_size + old_size % 2
        self.assertEqual(data[start:start+4], b"rbm2")
        self.assertEqual(list(struct.iter_unpack("<IBB", data[start+8:])),
                         [(0, 2, 22), (100, 2, 48), (300, 3, 0), (400, 0, 80)])
        self.assertEqual(struct.unpack_from("<I", data, 4)[0], len(data)-8)

    def test_leading_vowel_can_prepare_the_mouth_but_a_closed_consonant_cannot(self):
        from types import SimpleNamespace
        from robin.speech.mouth_cues import add_mouth_cues
        for phone, opens in [("aɪ", True), ("o", True), ("m", False), ("b", False), ("p", False)]:
            phones = [SimpleNamespace(phoneme=s, num_samples=4000) for s in ("^", "ˈ", phone, "a")]
            tagged = add_mouth_cues(b"RIFF" + bytes(4) + b"WAVE", phones, 16000)
            self.assertEqual(b"rbop" in tagged, opens)

    def test_joined_words_keep_the_jaw_open_and_a_pause_closes_it(self):
        import struct
        from types import SimpleNamespace
        from robin.speech.mouth_cues import add_mouth_cues
        timings = [("a", 400), (" ", 400), ("i", 400), (" ", 2400), ("m", 400)]
        sounds = [SimpleNamespace(phoneme=sound, num_samples=n) for sound, n in timings]
        data = add_mouth_cues(b"RIFF" + bytes(4) + b"WAVE", sounds, 16000)
        start = data.index(b"rbm2")+8
        self.assertEqual(list(struct.iter_unpack("<IBB", data[start:])),
                         [(0, 0, 80), (25, 0, 38), (50, 2, 48), (75, 3, 0)])

    def test_dental_contact_has_its_own_exposure_in_the_live_voice(self):
        import struct
        from types import SimpleNamespace
        from robin.speech.mouth_cues import add_mouth_cues
        sounds = [SimpleNamespace(phoneme=s, num_samples=1600) for s in ("ð", "ɪ", "s", "f", "b")]
        data = add_mouth_cues(b"RIFF" + bytes(4) + b"WAVE", sounds, 16000)
        start = data.index(b"rbm3") + 8
        size = struct.unpack_from("<I", data, start-4)[0]
        self.assertEqual(list(struct.iter_unpack("<IBBB",data[start:start+size])),
                         [(0,2,22,42), (100,2,48,96), (200,2,22,96), (300,2,22,42), (400,3,0,0)])

    def test_thinking_sign_follows_the_progress_switch(self):
        self.assertIn(b'class="robin-thinking"', self.client.get(self.job + "/room").data)
        self.app.config["PROGRESS"] = False
        self.assertNotIn(b'class="robin-thinking"', self.client.get(self.job + "/room").data)

    def test_saved_room_selects_matching_portrait_sheet(self):
        for enabled, film in [(True, "speech"), (False, "robin")]:
            self.app.config["NATURAL_MOTION"] = enabled
            page = self.client.get(self.job + "/room").data
            self.assertIn(f'data-film="/static/robin/{film}.webm"'.encode(), page)
            self.assertIn(f'data-natural-motion="{int(enabled)}"'.encode(), page)

    def test_saved_job_entry_and_off_switch(self):
        self.assertIn(b"Meet the interviewer", self.client.get(self.job).data)
        room = self.client.get(self.job + "/room")
        self.assertIn(b"Use microphone", room.data)
        self.assertIn(b"FDE, API, SQL", room.data)
        self.assertIn(b"create a ticket", room.data)
        self.app.config["ROOM_ENABLED"] = False
        self.assertNotIn(b"Meet the interviewer", self.client.get(self.job).data)
        self.assertEqual(self.client.get(self.job + "/room").status_code, 404)
        self.assertEqual(self.client.post("/room/speak", headers=self.headers, json={"text":"Hi"}).status_code, 404)
        self.assertEqual(self.client.get(self.job + "/practice/1").status_code, 200)

    def test_question_origins_survive(self):
        q = {"text": "Describe your test", "origin": "Reported question", "source": "https://example.com/report"}
        pack = {"questions": [q, {"text":"example", "origin":"App wrote this for the job","source":None}]}
        self.assertEqual(questions_for({"role": "Forward Deployed Engineer"}, pack)[0], q)
        self.assertEqual(questions_for({"role": "Product Manager"}, pack), pack["questions"])

    def test_check_local_requests_and_audio_limits(self):
        self.assertEqual(self.client.post("/room/speak", json={"text":"Hi"}).status_code, 403)
        self.assertEqual(self.client.post("/room/hear", headers=self.headers, data=b"x",
                                         content_type="application/octet-stream").status_code, 400)
        self.assertEqual(self.client.post("/room/hear", headers=self.headers, data=b"x" * (PCM_LIMIT+2),
                                         content_type="application/octet-stream").status_code, 413)
        self.assertEqual(self.client.post("/room/speak", headers=self.headers, json={"text":"x"*1201}).status_code, 400)
        self.assertEqual(self.client.post("/room/hear", headers=self.headers, json={}).status_code, 415)
        h = {**self.headers, "Origin":"https://example.net"}
        self.assertEqual(self.client.post("/room/speak", headers=h, json={"text":"Hi"}).status_code, 403)

    def test_room_page_links_the_turn_check_only_when_on(self):
        with patch("robin.interview.room.TurnEnd.ready", return_value=True):
            self.assertIn(b'data-turn-end="/room/turn-end"', self.client.get(self.job + "/room").data)
            self.app.config["TURN_END"] = False
            self.assertNotIn(b"data-turn-end", self.client.get(self.job + "/room").data)

    @patch("robin.interview.room.Speech.hear", side_effect=OSError("missing model"))
    def test_missing_recognizer_allows_typed_input(self, _mock):
        self.app.config["ANSWER_READER"] = False
        r = self.client.post("/room/hear", headers=self.headers, data=b"00", content_type="application/octet-stream")
        self.assertEqual(r.status_code, 503)
        self.assertIn("type", r.json["error"])
        self.assertIn(b"room-answer", self.client.get(self.job+"/room").data)

    def test_coach_only_uses_a_real_quote(self):
        coach = Mock()
        coach.choose.return_value = {"focus":"own_part", "quote":"I led the work"}
        result = coach_turn(coach, "Engineer", "", "What happened?", "We did the work.")
        self.assertFalse(result["quote"])
        self.assertNotIn("led", result["follow"])
        coach.choose.return_value = {"focus":"result", "quote":"I wrote the test"}
        result = coach_turn(coach, "Engineer", "", "What happened?", "I wrote the test and shared it.")
        self.assertEqual(result["quote"], "I wrote the test")
        coach.choose.side_effect = OSError("offline")
        result = coach_turn(coach, "Engineer", "", "What happened?", "We fixed it.")
        self.assertEqual(result["mode"], "Prepared coaching prompt")

    def test_slow_model_uses_the_missing_detail_for_this_job_question(self):
        coach = Mock()
        coach.choose.side_effect = TimeoutError("busy")
        answer = "I used the system for the customer. " * 30
        for skill, focus in [("choice", "tradeoff"), ("ownership", "own_part"), ("discovery", "first_step")]:
            with self.subTest(skill=skill):
                result = coach_turn(coach, "Engineer", "", "Tell me more.", answer, fast=True, skill=skill)
                self.assertEqual(result["follow"], FOCUS[focus][0])
                self.assertEqual(result["mode"], "Prepared coaching prompt")
                self.assertEqual(coach.choose.call_args.args[-1], answer)
        with_reason = answer + "I used it instead of polling because it saved time."
        result = coach_turn(coach, "Engineer", "", "Why?", with_reason, fast=True, skill="choice")
        self.assertIn("change", result["follow"])
        for explicit in ("I chose Python instead of SQL because the team already knew Python. We saved 20 hours.",
                         "I considered SQL and Python. I chose Python because the team already knew it.",
                         "I chose Python because the team already knew it. The other option was SQL."):
            with self.subTest(answer=explicit):
                result = coach_turn(coach, "Engineer", "", "What options did you consider?", explicit, fast=True, skill="choice")
                self.assertIn("change", result["follow"])
                self.assertNotEqual(result["follow"], FOCUS["tradeoff"][0])

    def test_spoken_turn_can_spend_its_remaining_time_on_speech(self):
        address = self.job + "/room/feedback"
        data = {"index":0, "answer":"This was our team project."}
        with patch("robin.language_model.LocalCoach.choose", return_value={"focus":"first_step"}) as choose:
            self.assertEqual(self.client.post(address, headers=self.headers, json={**data, "coachWaitMs":0}).json["mode"],
                             "Prepared coaching prompt")
            choose.assert_not_called()
            with patch("robin.interview.coaching.time.monotonic", return_value=100):
                self.assertEqual(self.client.post(address, headers=self.headers, json={**data, "coachWaitMs":125}).json["mode"], "Local AI")
            self.assertEqual(choose.call_args.kwargs["deadline"], 100.125)
            for value in (True, -1, 751, "500"):
                self.assertEqual(self.client.post(address, headers=self.headers, json={**data, "coachWaitMs":value}).status_code, 400)
            self.app.config["FAST_TURNS"] = False
            self.client.post(address, headers=self.headers, json={**data, "coachWaitMs":0})
            self.assertNotIn("deadline", choose.call_args.kwargs)

    def test_rooms_prepare_speech_input_in_the_background_once(self):
        speech = Speech()
        reader = Mock(model=None)
        entered, release, done = threading.Event(), threading.Event(), threading.Event()
        workers = []
        def load_decoder():
            workers.append(threading.current_thread())
            entered.set()
            release.wait(2)
            speech.model = object()
        def load_words():
            reader.model = object()
            done.set()
        reader.warm.side_effect = load_words
        with patch.object(speech, "missing_files", return_value=[]), patch.object(speech, "new_decoder", side_effect=load_decoder) as load:
            speech.warm_input(reader)
            self.assertTrue(entered.wait(2))
            speech.warm_input(reader)
            release.set()
            self.assertTrue(done.wait(2))
            speech.warm_input(reader)
            load.assert_called_once()
            reader.warm.assert_called_once()
            self.assertFalse(workers[0].daemon)

    def test_cold_and_busy_models_stay_off_the_fast_path(self):
        coach = LocalCoach()
        with patch.object(coach, "warm") as warm, patch.object(coach, "start") as start, patch.object(coach, "call") as call:
            for lock_held in (False, True):
                if lock_held:
                    coach.process = Mock()
                    coach.process.poll.return_value = None
                    coach.lock.acquire()
                try:
                    with self.assertRaises(TimeoutError):
                        coach.choose("Engineer", "", "How?", "An answer", deadline=time.monotonic())
                finally:
                    if lock_held:
                        coach.lock.release()
            warm.assert_called_once_with()
            start.assert_not_called()
            call.assert_not_called()
            coach.process = None

    def test_model_receives_the_whole_confirmed_answer_and_background(self):
        coach = LocalCoach()
        answer = "a" * 3950 + " I wrote the rollback test."
        background = "b" * 1950 + " My recent work is SQL."
        result = {"choices": [{"message": {"content": '"result"'}}]}
        with patch.object(coach, "start"), patch.object(coach, "call", return_value=result) as call:
            coach.choose("Engineer", background, "What did you do?", answer)
        body = json.loads(call.call_args.args[1]["messages"][1]["content"])
        self.assertEqual((body["confirmed_answer"], body["background"]), (answer, background))

    @patch("robin.language_model.LocalCoach.choose", return_value={"focus":"own_part", "quote":"our team"})
    def test_feedback_only_uses_confirmed_turn_and_job(self, choose):
        address = self.job + "/room/feedback"
        data = {"index":0, "answer":"This was our team project.", "background":"I build software."}
        response = self.client.post(address, headers=self.headers, json=data)
        self.assertEqual(response.status_code, 200)
        role, background, question, answer = choose.call_args.args
        self.assertEqual((role,background,answer), ("FDE",data["background"],data["answer"]))
        self.assertIn("client", question)
        self.assertEqual(response.json["quote"], "our team")
        for extra in ({"index":True},{"index":10},{"answer":" "}, {"background":[]}, {"answer":"x"*4001}):
            self.assertEqual(self.client.post(address, headers=self.headers, json={**data, **extra}).status_code, 400)
        self.client.post(self.job+"/delete", data={"token":self.token})
        self.assertEqual(self.client.post(address, headers=self.headers, json=data).status_code, 404)


if __name__ == "__main__":
    unittest.main()
