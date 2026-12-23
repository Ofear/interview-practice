import io
import json
import os
import tempfile
import time
import unittest
import wave
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np

import kokoro_voice
import room_engine
from kokoro_voice import kokoro_tokens
from piper.voice import PhonemeAlignment
from room_engine import Speech
from streaming_words import LiveReader, StreamingWords

LINE = "Tell me about a project you are proud of."


def chunk_names(wav):
    names, at = [], 12
    while at + 8 <= len(wav):
        size = int.from_bytes(wav[at + 4:at + 8], "little")
        names.append(wav[at:at + 4])
        at += 8 + size + size % 2
    return names


def rate_and_seconds(wav):
    with wave.open(io.BytesIO(wav)) as sound:
        return sound.getframerate(), sound.getnframes() / sound.getframerate()


class KokoroSoundsTests(unittest.TestCase):
    def test_joined_sounds_use_the_kokoro_symbols(self):
        self.assertEqual(kokoro_tokens("haɪ"), [("h", ("h",)), ("I", ("a", "ɪ"))])
        self.assertEqual(kokoro_tokens("noʊ"), [("n", ("n",)), ("O", ("o", "ʊ"))])
        self.assertEqual(kokoro_tokens("dʒɑb"), [("ʤ", ("dʒ",)), ("ɑ", ("ɑ",)), ("b", ("b",))])
        self.assertEqual(kokoro_tokens("tʃeɪn"), [("ʧ", ("tʃ",)), ("A", ("e", "ɪ")), ("n", ("n",))])

    def test_single_sounds_follow_the_misaki_rules(self):
        symbols = lambda sounds: [symbol for symbol, _ in kokoro_tokens(sounds)]  # noqa: E731
        self.assertEqual(symbols("bɚ"), ["b", "ə", "ɹ"])
        self.assertEqual(symbols("bɛɾɚ"), ["b", "ɛ", "T", "ə", "ɹ"])
        self.assertEqual(symbols("miːʲ"), ["m", "i"])
        self.assertEqual(symbols("ʲə"), ["j", "ə"])
        self.assertEqual(symbols("wɜːk"), ["w", "ɜ", "ɹ", "k"])
        self.assertEqual(symbols("bʌtn\u0329"), ["b", "ʌ", "t", "ᵊ", "n"])
        self.assertEqual(kokoro_tokens("bʌtn\u0329")[3], ("ᵊ", ("ə",)), "the mouth opens like a short ə")
        self.assertEqual(symbols("ɹˈiːʲəl"), ["ɹ", "ˈ", "i", "j", "ə", "l"], "real: the y sound stays")
        self.assertEqual(symbols("lˈɪɾəl"), ["l", "ˈ", "ɪ", "T", "ᵊ", "l"], "little: misaki's ᵊl")
        self.assertEqual(symbols("dʒˈuːəlɚ"), ["ʤ", "ˈ", "u", "ə", "l", "ə", "ɹ"], "jeweler: ə + l before a vowel")
        self.assertEqual(symbols("həlˈoʊ"), ["h", "ə", "l", "ˈ", "O"], "hello: l before a stressed vowel")
        self.assertEqual(symbols("fjˈuːəl"), ["f", "j", "ˈ", "u", "ᵊ", "l"], "fuel: misaki's dictionary has fjˈuᵊl")
        self.assertEqual(symbols("klˈaɪənt"), ["k", "l", "ˈ", "I", "ə", "n", "t"], "client: aɪ stays one sound")
        self.assertEqual(symbols("ɪdˈɪə"), ["ɪ", "d", "ˈ", "i", "ə"])

    def test_mouth_shapes_follow_the_espeak_sounds(self):
        self.assertEqual(kokoro_tokens("bɚ"), [("b", ("b",)), ("ə", ("ə",)), ("ɹ", ("ɹ",))])
        self.assertEqual(kokoro_tokens("bɛɾ"), [("b", ("b",)), ("ɛ", ("ɛ",)), ("T", ("ɾ",))])
        self.assertEqual(kokoro_tokens("miːʲ"), [("m", ("m",)), ("i", ("i",))])

    def test_long_silence_is_cut_and_the_mouth_times_stay_right(self):
        rate = kokoro_voice.RATE
        voice = np.full(rate, .1, dtype=np.float32)
        audio = np.concatenate([np.zeros(round(rate * .3)), voice, np.zeros(round(rate * .5))]).astype(np.float32)
        parts = [round(rate * .25), round(rate * .1), round(rate * 1.1), round(rate * .15), round(rate * .2)]
        timings = [kokoro_voice.PhonemeAlignment(name, (), samples) for name, samples in zip("^ha.$", parts)]
        cut, times = kokoro_voice.without_long_silence(audio, timings)
        self.assertEqual(len(cut), sum(item.num_samples for item in times))
        self.assertAlmostEqual(len(cut) / rate, .04 + 1 + .18, places=2)
        self.assertEqual("".join(item.phoneme for item in times), "^ha.$")
        self.assertTrue(np.array_equal(cut[np.abs(cut) > 0], voice))
        lost = audio.size - cut.size
        self.assertEqual(sum(parts) - sum(item.num_samples for item in times), lost)
        silence = np.zeros(rate, dtype=np.float32)
        self.assertIs(kokoro_voice.without_long_silence(silence, timings)[0], silence)

    def test_each_voice_uses_its_own_file_and_the_same_model(self):
        voice = kokoro_voice.KokoroVoice.__new__(kokoro_voice.KokoroVoice)
        voice.vocab, voice.other_styles, used = {"h": 1}, {}, []
        voice.styles = np.zeros((5, 1, 256), dtype=np.float32)
        voice.phonemizer = SimpleNamespace(phonemize=lambda _language, _text: [["h"]])

        class Session:
            def run(self, outputs, inputs):
                used.append(float(inputs["style"][0, 0]))
                return np.zeros((1, 2400), dtype=np.float32), np.array([[1, 1, 0]], dtype=np.float32)
        voice.session = Session()
        with patch.object(kokoro_voice, "voice_styles", side_effect=lambda name: np.ones((5, 1, 256), dtype=np.float32)) as read:
            for name in (None, "am_michael", "am_michael", None):
                list(voice.sentences("h", name))
        self.assertEqual(used, [0, 1, 1, 0])
        read.assert_called_once_with("am_michael")

    def test_a_two_vowel_sound_moves_the_mouth_twice(self):
        voice = kokoro_voice.KokoroVoice.__new__(kokoro_voice.KokoroVoice)
        voice.vocab = {"h": 1, "I": 2}
        voice.styles = np.zeros((5, 1, 256), dtype=np.float32)

        class Session:
            def run(self, outputs, inputs):
                return np.zeros((1, 2400), dtype=np.float32), np.array([[1, 1, 2, 0]], dtype=np.float32)
        voice.session = Session()
        _, timings = voice.say([("h", ("h",)), ("I", ("a", "ɪ"))])
        self.assertEqual([(item.phoneme, item.num_samples) for item in timings],
                         [("^", 600), ("h", 600), ("a", 600), ("ɪ", 600), ("$", 0)])


class KokoroPartsTests(unittest.TestCase):
    def test_a_long_sentence_is_said_in_parts_at_word_breaks(self):
        word = [("w", "w"), ("ɜ", "ɜ"), ("d", "d"), (" ", " ")]
        tokens = (word * 200)[:-1]
        said = list(kokoro_voice.parts(tokens))
        self.assertTrue(all(len(part) <= kokoro_voice.MOST_TOKENS for part in said))
        self.assertEqual(sum(len(part) for part in said) + len(said) - 1, len(tokens))
        self.assertTrue(all(part[-1][0] != " " and part[0][0] == "w" for part in said))

    def test_a_long_part_with_no_word_break_is_cut_at_the_limit(self):
        tokens = [("a", "a")] * (kokoro_voice.MOST_TOKENS + 5)
        self.assertEqual([len(part) for part in kokoro_voice.parts(tokens)], [kokoro_voice.MOST_TOKENS, 5])

    def test_a_short_sentence_is_one_part(self):
        self.assertEqual(list(kokoro_voice.parts([("a", "a")])), [[("a", "a")]])


class FakeKokoro:
    def __init__(self, voice):
        self.voice = voice

    def sentences(self, text, voice=None):
        loudness = 0.1 if voice else 0.3
        for _ in text.split(". "):
            sounds = [PhonemeAlignment("^", (), 1200), PhonemeAlignment("m", (), 1200),
                      PhonemeAlignment("a", (), 2400), PhonemeAlignment("$", (), 1200)]
            yield np.full(6000, loudness, dtype=np.float32), sounds


class VoiceSwitchTests(unittest.TestCase):
    def speak(self, text, voice=None):
        environment = {} if voice is None else {"INTERVIEW_VOICE": voice}
        with patch.dict(os.environ, environment), patch.object(room_engine, "kokoro_available", return_value=True), \
                patch.object(room_engine, "KokoroVoice", FakeKokoro):
            return Speech().speak(text)

    def test_kokoro_is_the_default_voice_and_keeps_mouth_cues(self):
        with patch.dict(os.environ):
            os.environ.pop("INTERVIEW_VOICE", None)
            wav = self.speak("One. Two")
        rate, seconds = rate_and_seconds(wav)
        self.assertEqual(rate, 24000)
        self.assertAlmostEqual(seconds, (6000 * 2 + round(24000 * .14)) / 24000, places=3)
        self.assertIn(b"rbvs", chunk_names(wav))
        self.assertIn(b"rbm2", chunk_names(wav))

    def test_switch_off_gives_the_piper_voice(self):
        with patch.dict(os.environ, {"INTERVIEW_VOICE": "piper"}), patch.object(room_engine, "kokoro_available", return_value=True):
            self.assertFalse(room_engine.uses_kokoro())

    def test_missing_kokoro_files_give_the_piper_voice(self):
        with patch.dict(os.environ, {"INTERVIEW_VOICE": "kokoro"}), patch.object(room_engine, "kokoro_available", return_value=False):
            self.assertFalse(room_engine.uses_kokoro())

    def test_a_missing_voice_file_gives_the_piper_voice(self):
        with patch.dict(os.environ, {"INTERVIEW_VOICE": "kokoro", "INTERVIEW_KOKORO_VOICE": "no_such_voice"}):
            self.assertFalse(room_engine.uses_kokoro())

    def test_warm_output_loads_kokoro_once_before_the_first_line(self):
        speech = Speech()
        with patch.object(room_engine, "kokoro_available", return_value=True), patch.object(room_engine, "KokoroVoice", FakeKokoro), \
                patch.dict(os.environ, {"INTERVIEW_VOICE": "kokoro"}), patch("room_engine.threading.Thread") as thread:
            thread.side_effect = lambda target, **_: type("Now", (), {"start": staticmethod(target)})()
            speech.warm_output()
            first = speech.kokoro
            speech.warm_output()
        self.assertIsInstance(first, FakeKokoro)
        self.assertIs(speech.kokoro, first)
        self.assertEqual(thread.call_count, 1)

    def test_a_failed_warm_up_is_logged_and_tried_again_later(self):
        speech = Speech()
        with patch.object(room_engine, "kokoro_available", return_value=True), \
                patch.dict(os.environ, {"INTERVIEW_VOICE": "kokoro"}), patch("room_engine.threading.Thread") as thread:
            thread.side_effect = lambda target, **_: type("Now", (), {"start": staticmethod(target)})()
            with patch.object(room_engine, "KokoroVoice", side_effect=OSError("no model")), \
                    self.assertLogs("room_engine", "WARNING"):
                speech.warm_output()
            self.assertIsNone(speech.kokoro)
            with patch.object(room_engine, "KokoroVoice", FakeKokoro):
                speech.warm_output()
        self.assertIsInstance(speech.kokoro, FakeKokoro)

    def test_room_warm_up_prepares_the_voice(self):
        from app import create_app
        with tempfile.TemporaryDirectory() as folder, patch.object(Speech, "warm_output") as warm, \
                patch.object(Speech, "warm_input"), patch("room_engine.LocalCoach.warm"):
            app = create_app(Path(folder) / "jobs.sqlite3", web_enabled=False)
            client = app.test_client()
            client.get("/")
            with client.session_transaction() as state:
                token = state["token"]
            self.assertEqual(client.post("/room/warm", headers={"X-Room-Token": token}).status_code, 204)
        warm.assert_called_once()

    def test_one_voice_warm_up_at_a_time_and_python_waits_for_it(self):
        speech = Speech()
        with patch.object(room_engine, "kokoro_available", return_value=True), \
                patch.dict(os.environ, {"INTERVIEW_VOICE": "kokoro"}), patch("room_engine.threading.Thread") as thread:
            speech.warm_output()
            speech.warm_output()
        thread.assert_called_once()
        self.assertIs(thread.call_args.kwargs["daemon"], False)

    def test_the_warm_lock_is_free_again_when_no_thread_can_start(self):
        speech = Speech()
        with patch.object(room_engine, "kokoro_available", return_value=True), patch.dict(os.environ, {"INTERVIEW_VOICE": "kokoro"}), \
                patch("room_engine.threading.Thread", side_effect=RuntimeError("can't start new thread")):
            with self.assertRaises(RuntimeError):
                speech.warm_output()
        self.assertFalse(speech.output_warm_lock.locked())

    def test_warm_output_does_nothing_with_the_piper_voice(self):
        speech = Speech()
        with patch.dict(os.environ, {"INTERVIEW_VOICE": "piper"}), patch("room_engine.threading.Thread") as thread:
            speech.warm_output()
        thread.assert_not_called()

    def test_prepared_follow_up_lines_are_kept(self):
        follow = room_engine.FOCUS["result"][0]
        speech = Speech()
        with patch.object(room_engine, "kokoro_available", return_value=True), patch.object(room_engine, "KokoroVoice", FakeKokoro), \
                patch.dict(os.environ, {"INTERVIEW_VOICE": "kokoro"}):
            first = speech.speak(follow)
            self.assertIs(speech.speak(follow), first)
            self.assertNotEqual(speech.speak(follow, "am_michael"), first)


@unittest.skipUnless(kokoro_voice.available(), "Kokoro model files are not installed")
class RealKokoroTests(unittest.TestCase):
    def test_sound_times_cover_the_whole_audio(self):
        voice = kokoro_voice.KokoroVoice()
        samples, timings = next(voice.sentences(LINE))
        self.assertEqual(sum(item.num_samples for item in timings), len(samples))
        self.assertGreater(len(samples) / kokoro_voice.RATE, 1.0)

    def test_speech_reader_hears_the_kokoro_line(self):
        from answer_reader import AnswerReader
        reader = AnswerReader()
        if not reader.ready():
            self.skipTest("Parakeet model is not installed")
        with patch.dict(os.environ, {"INTERVIEW_VOICE": "kokoro"}):
            wav = Speech().speak(LINE)
        with wave.open(io.BytesIO(wav)) as sound:
            audio = np.frombuffer(sound.readframes(sound.getnframes()), dtype="<i2").astype(np.float32)
        audio = np.pad(audio, kokoro_voice.RATE // 4)  # a recording has quiet around the words
        at_16k = np.interp(np.arange(0, len(audio), 1.5), np.arange(len(audio)), audio).astype("<i2")
        self.assertEqual(reader.read(at_16k.tobytes()).lower().strip(".").replace(",", ""), LINE.lower().strip("."))


class FakeStreamingModel:
    def __init__(self):
        self.samples = 0
        self.finished = False
        self.waiting = 0
        self.decoded = 0

    def create_stream(self):
        model = self

        class Stream:
            def accept_waveform(self, rate, samples):
                model.samples += len(samples)
                model.waiting += 1

            def input_finished(self):
                model.finished = True
        return Stream()

    def is_ready(self, stream):
        return self.waiting > 0

    def decode_stream(self, stream):
        self.waiting -= 1
        self.decoded += 1

    def get_result(self, stream):
        return " hello robin " if not self.finished else " hello robin i am ready "


class StreamingWordsTests(unittest.TestCase):
    def test_same_calls_as_a_vosk_decoder(self):
        model = FakeStreamingModel()
        words = StreamingWords(model)
        self.assertEqual(model.samples, 8000, "half a second of silence comes first")
        self.assertFalse(words.AcceptWaveform(bytes(3200)))
        self.assertEqual(model.samples, 8000 + 1600)
        self.assertEqual(model.decoded, 2, "the lead silence and the new part are decoded")
        self.assertEqual(json.loads(words.PartialResult()), {"partial": "hello robin"})
        self.assertEqual(json.loads(words.FinalResult()), {"text": "hello robin i am ready"})
        self.assertTrue(model.finished)

    def test_switch_off_uses_vosk(self):
        with patch.dict(os.environ, {"INTERVIEW_LIVE_READER": "vosk"}):
            self.assertFalse(LiveReader().ready())
        speech = Speech()
        with patch.object(speech.live_reader, "ready", return_value=False), patch("vosk.Model") as model, \
                patch("vosk.KaldiRecognizer") as recognizer:
            speech.new_decoder()
        model.assert_called_once()
        recognizer.assert_called_once()

    def test_speech_input_is_ready_with_only_the_streaming_model(self):
        speech = Speech()
        with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ, {"INTERVIEW_MODELS": folder}), \
                patch.object(speech.live_reader, "ready", return_value=True):
            self.assertNotIn("speech input", speech.missing_files())
        with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ, {"INTERVIEW_MODELS": folder}), \
                patch.object(speech.live_reader, "ready", return_value=False):
            self.assertIn("speech input", speech.missing_files())

    def test_warm_input_stops_early_once_the_streaming_model_is_loaded(self):
        speech = Speech()
        speech.live_reader.model = object()
        with patch("room_engine.threading.Thread") as thread:
            speech.warm_input()
        thread.assert_not_called()

    def test_switch_on_uses_the_streaming_reader(self):
        speech = Speech()
        with patch.object(speech.live_reader, "ready", return_value=True), \
                patch.object(speech.live_reader, "new_decoder", return_value="parakeet") as streaming:
            self.assertEqual(speech.new_decoder(), "parakeet")
        streaming.assert_called_once()


@unittest.skipUnless(LiveReader().ready(), "Streaming Parakeet model is not installed")
class RealStreamingWordsTests(unittest.TestCase):
    def test_live_words_while_speaking_and_at_the_end(self):
        from live_words import LiveWords
        with patch.dict(os.environ, {"INTERVIEW_VOICE": "piper"}):
            wav = Speech().speak(LINE)
        with wave.open(io.BytesIO(wav)) as sound:
            rate = sound.getframerate()
            audio = np.frombuffer(sound.readframes(sound.getnframes()), dtype="<i2").astype(np.float32)
        at_16k = np.interp(np.arange(0, len(audio), rate / 16000), np.arange(len(audio)), audio).astype("<i2").tobytes()
        live = LiveWords(Speech().new_decoder, 10 * 16000 * 2)
        parts = [at_16k[start:start + 8000] for start in range(0, len(at_16k), 8000)]
        shown = [live.read("call", number, part, False) for number, part in enumerate(parts)]
        final = live.read("call", len(parts), b"", True)
        self.assertTrue(any(text for text in shown[:-1]), "words appear while the user speaks")
        self.assertEqual(final.lower().strip(".").replace(",", ""), LINE.lower().strip("."))

    def test_live_words_are_faster_than_speech(self):
        with patch.dict(os.environ, {"INTERVIEW_VOICE": "piper"}):
            wav = Speech().speak(LINE + " " + LINE)
        with wave.open(io.BytesIO(wav)) as sound:
            rate = sound.getframerate()
            audio = np.frombuffer(sound.readframes(sound.getnframes()), dtype="<i2").astype(np.float32)
        speech = np.interp(np.arange(0, len(audio), rate / 16000), np.arange(len(audio)), audio).astype("<i2").tobytes()
        seconds_of_speech = len(speech) / 32000
        words = Speech().new_decoder()
        started = time.perf_counter()
        for start in range(0, len(speech), 8000):
            words.AcceptWaveform(speech[start:start + 8000])
            words.PartialResult()
        words.FinalResult()
        self.assertLess(time.perf_counter() - started, seconds_of_speech)



class PraiseFilterTests(unittest.TestCase):
    def line(self, kind, text, new_rules=True):
        from interviewer import checked_line
        return checked_line(kind, {"message": {"content": text}, "finish_reason": "stop"}, "", new_rules)

    def test_praise_before_the_follow_up_is_dropped(self):
        self.assertEqual(self.line("probe", "That's great. What's your role in the payment gateway?"),
                         "What's your role in the payment gateway?")
        self.assertEqual(self.line("probe", "That's a good first step, but check the logs. What's the error code?"),
                         "What's the error code?")
        self.assertEqual(self.line("probe", "Okay, that's a solid start. What's your own part?"), "What's your own part?")
        self.assertEqual(self.line("probe", "That sounds like a good fix. Why did payments appear twice?"),
                         "Why did payments appear twice?")
        self.assertEqual(self.line("probe", "Thanks, that is great. What did you check?"), "What did you check?")
        self.assertEqual(self.line("probe", "That’s great. What was your role?"), "What was your role?")

    def test_a_neutral_reaction_stays(self):
        self.assertEqual(self.line("probe", "I see you chose the manual fix. Why that one?"),
                         "I see you chose the manual fix. Why that one?")
        self.assertEqual(self.line("probe", "Got it. How did you check it?"), "Got it. How did you check it?")
        self.assertEqual(self.line("probe", "I see good results came only after the fix. What did you change?"),
                         "I see good results came only after the fix. What did you change?")
        self.assertEqual(self.line("probe", "No problem. Good luck is not a plan. What now?"),
                         "No problem. Good luck is not a plan. What now?")
        self.assertEqual(self.line("probe", "Good point. Why that one?"), "Why that one?")
        for praise in ("Very good.", "Great, thanks.", "Good catch.", "Smart move.", "Excellent, thank you.", "Good thinking!"):
            self.assertEqual(self.line("probe", praise + " Why that one?"), "Why that one?", praise)
        self.assertEqual(self.line("probe", "Great teams test first. Why?"), "Great teams test first. Why?")

    def test_a_sentence_with_praise_and_other_words_stays_whole(self):
        for line in ("Great, so you cache the results. How long do they live?", "Great idea, but the team rejected it. Why?",
                     "Impressive, you scaled it to a million users. How?", "Nice work environments matter. Why did you leave?",
                     "Great, iOS is the slow part. Why?", "Good, but the cache can go stale. How would you handle that?",
                     "Good point about latency but the cache can go stale under heavy write load. Why?",
                     "Good call on Postgres since you needed strong joins across tables. Why not MySQL?",
                     "Good thinking there is no single answer. Why?", "Nice, Redis Cluster. Why that one?",
                     "Great point about the ledger. Why?", "Nice work, Sam. Why?"):
            self.assertEqual(self.line("probe", line), line)

    def test_old_models_keep_the_old_rules(self):
        from interviewer import reply_messages
        job = {"role": "Engineer", "details": ""}
        data = {"answer": "I checked it.", "prompt": "What would you check?"}
        self.assertEqual(self.line("probe", "That's great. What did you check?", False), "That's great. What did you check?")
        self.assertNotIn("again", reply_messages("probe", job, "What would you check?", "", data)[0]["content"])
        self.assertIn("Never ask the interview question again.",
                      reply_messages("probe", job, "What would you check?", "", data, new_rules=True)[0]["content"])

    def test_only_the_new_live_model_gets_the_new_rules(self):
        from unittest.mock import Mock
        self.assertTrue(room_engine.new_reply_rules(room_engine.LocalCoach("spoken-qwen3.5-2b.gguf")))
        for old in ("spoken.gguf", "olmo.gguf", "focus.gguf"):
            self.assertFalse(room_engine.new_reply_rules(room_engine.LocalCoach(old)), old)
        self.assertFalse(room_engine.new_reply_rules(Mock()))

    def test_the_reply_path_uses_the_rules_of_the_model_that_writes(self):
        import threading
        from unittest.mock import Mock
        from practice_dialogue import practice_turn
        job = {"role": "Engineer", "details": "Payments team."}
        question = {"text": "What would you check after a payment timeout?", "skill": "recovery"}
        data = {"answer": "I would check the ledger and then call the bank to compare the two records.",
                "phase": "main", "prompt": question["text"]}
        said = {}
        for filename in ("spoken-qwen3.5-2b.gguf", "olmo.gguf"):
            model = Mock(filename=filename)
            model.lock = threading.Lock()
            model.call.side_effect = lambda path, request, timeout=0: (
                {"choices": [{"message": {"content": "answer"}, "finish_reason": "stop"}]} if "max_tokens" in request and request["max_tokens"] <= 12
                else {"choices": [{"message": {"content": "That's great. How did you compare them?"}, "finish_reason": "stop"}]})
            reply = practice_turn(model, job, question, dict(data))
            said[filename] = reply.get("say", "")
            prompt = model.call.call_args_list[-1].args[1]["messages"][0]["content"]
            self.assertEqual("Never ask the interview question again." in prompt, filename.startswith("spoken"), filename)
        self.assertEqual(said, {"spoken-qwen3.5-2b.gguf": "How did you compare them?",
                                "olmo.gguf": "That's great. How did you compare them?"})

    def test_only_follow_up_questions_are_changed(self):
        self.assertEqual(self.line("explain", "Good question. It means the team you would join."),
                         "Good question. It means the team you would join.")


class SpokenModelTests(unittest.TestCase):
    def test_new_model_is_used_when_its_file_exists(self):
        with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ, {"INTERVIEW_MODELS": folder}):
            os.environ.pop("INTERVIEW_SPOKEN_FILE", None)
            self.assertEqual(room_engine.spoken_file(), "spoken.gguf")
            (Path(folder) / room_engine.NEW_SPOKEN_FILE).write_bytes(b"")
            self.assertEqual(room_engine.spoken_file(), room_engine.NEW_SPOKEN_FILE)
            with patch.dict(os.environ, {"INTERVIEW_SPOKEN_FILE": "spoken.gguf"}):
                self.assertEqual(room_engine.spoken_file(), "spoken.gguf")

    def start_command(self, filename):
        with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ, {"INTERVIEW_MODELS": folder}), \
                patch("room_engine.subprocess.Popen") as popen, patch.object(room_engine.LocalCoach, "call"):
            (Path(folder) / filename).write_bytes(b"")
            popen.return_value.poll.return_value = None
            coach = room_engine.LocalCoach(filename)
            coach.start()
            command = [str(part) for part in popen.call_args.args[0]]
            coach.process = None
            coach.close()
            return command

    def test_old_files_keep_the_chatml_format(self):
        command = self.start_command("spoken.gguf")
        self.assertIn("--no-jinja", command)
        self.assertNotIn("--reasoning", command)

    def test_new_files_use_their_own_format_without_thinking(self):
        command = self.start_command(room_engine.NEW_SPOKEN_FILE)
        self.assertIn("--jinja", command)
        self.assertEqual(command[command.index("--reasoning") + 1], "off")
        self.assertEqual(json.loads(command[command.index("--chat-template-kwargs") + 1])["enable_thinking"], False)


if __name__ == "__main__":
    unittest.main()
