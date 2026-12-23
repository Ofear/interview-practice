import ctypes
import os
import re
import tempfile
import threading
import time
import unittest
import wave
from difflib import SequenceMatcher
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from uuid import uuid4

import numpy as np

from robin.app import create_app
from robin.models import CHECK_MODEL_NAME, GREETING_MODEL, LIVE_MODEL_NAME, model_dir
from robin.setup_models import install_readers
from robin.speech.answer_reader import (
    LONGEST_PIECE, NAME_CHECK_MODEL, RATE, TOOL_WORDS, AnswerReader, NameCheck, checked_places, pieces, starts_sentence,
    with_missed_names, word_key)
from tests.sample_plans import use_sample_model

# Private recordings stay on your computer: git does not save this folder.
SOUNDS = Path(__file__).with_name("sounds")
SAMPLE_VOICE = SOUNDS / "sample-voice.wav"
OWN_VOICE = SOUNDS / "own-voice.wav"
ROOM_CUT_PART = SOUNDS / "room-cut-part.wav"


def graphics_card():
    try:
        import ctranslate2
        for library in ("libcublas.so.12", "libcudnn.so.9"):
            ctypes.CDLL(library)
        return ctranslate2.get_cuda_device_count() > 0
    except (ImportError, OSError):
        return False


def tone(seconds, loud=.3):
    return (loud * np.sin(np.arange(int(seconds * RATE)) * .2)).astype(np.float32)


class PiecesTests(unittest.TestCase):
    def test_short_answer_stays_whole(self):
        samples = tone(12)
        self.assertEqual([len(p) for p in pieces(samples)], [len(samples)])

    def test_long_answer_is_cut_in_the_quiet_moment(self):
        samples = np.concatenate([tone(18), np.zeros(RATE // 2, dtype=np.float32), tone(25)])
        parts = pieces(samples)
        self.assertEqual(sum(len(p) for p in parts), len(samples))
        self.assertTrue(all(len(p) <= LONGEST_PIECE for p in parts))
        cut = len(parts[0])
        self.assertTrue(18 * RATE <= cut <= 18.5 * RATE)


class FakeModel:
    """Stands in for the Parakeet reader: says the given text for every piece."""
    def __init__(self, text):
        self.text = text
        self.hotwords = []

    def create_stream(self, hotwords=None):
        self.hotwords.append(hotwords)
        return SimpleNamespace(accept_waveform=lambda rate, samples: None, result=SimpleNamespace(text=self.text))

    def decode_stream(self, stream):
        pass


class FakeChecker(NameCheck):
    """Stands in for the Whisper name check: hears one text with hints and one without."""
    def __init__(self, hinted, unhinted):
        super().__init__(Path("unused"))
        self.hinted, self.unhinted = hinted, unhinted
        self.hints = []

    RARE = {"jets", "widget", "jess", "kira", "reddit", "peyton", "i'm", "it's"}

    def common(self, word):
        return word.lower() not in self.RARE

    def normally_small(self, word):
        return word.lower() not in self.RARE | {"paris", "milan"}

    def text(self, samples, hints):
        self.hints.append(hints)
        if isinstance(self.hinted, Exception):
            raise self.hinted
        return self.hinted if hints else self.unhinted


def at(text, name, heard=("jets",)):
    return {place: heard for place, word in enumerate(text.split()) if word_key(word) == word_key(name)}


class OnlyNoiseTests(unittest.TestCase):
    def test_room_noise_without_words_does_not_wait_for_the_name_check(self):
        reader, asked = AnswerReader(), threading.Event()

        class SlowChecker:
            def check(self, _piece, _names):
                asked.wait(5)
                return "", {}

            def normally_small(self, _word):
                return True
        reader.checker = SlowChecker()
        with patch.object(reader, "plain_text", return_value=""):
            start = time.monotonic()
            self.assertEqual(reader.read_with_names([np.ones(1600, dtype=np.float32)], ["Jest"]), [""])
        self.assertLess(time.monotonic() - start, .5)
        asked.set()


class NameCheckTests(unittest.TestCase):
    def reader(self, plain, hinted, unhinted):
        reader = AnswerReader(boost=True)
        reader.model, reader.checker = FakeModel(plain), FakeChecker(hinted, unhinted)
        return reader

    def test_a_missed_name_replaces_only_its_short_part(self):
        self.assertEqual(with_missed_names("I wrote a unit test with Jets widget, added a toggle.",
                                           "I wrote a unit test with Jest. We just added a toggle.", at("I wrote a unit test with Jest. We just added a toggle.", "Jest")),
                         "I wrote a unit test with Jest. We just added a toggle.")
        self.assertEqual(with_missed_names("I wrote a unit test with just added a feature toggle.",
                                           "I wrote a unit test with Jest. We just added a feature toggle.", at("I wrote a unit test with Jest. We just added a feature toggle.", "Jest")),
                         "I wrote a unit test with Jest. We just added a feature toggle.")
        self.assertEqual(with_missed_names("I wrote a unit test widget widget a feature toggle.",
                                           "I wrote a unit test with Jest. We just added a feature toggle.", at("I wrote a unit test with Jest. We just added a feature toggle.", "Jest")),
                         "I wrote a unit test with Jest. We just added a feature toggle.")

    def test_a_name_is_taken_only_at_its_checked_place(self):
        hinted = "Jets is new. I Jest did it"
        self.assertEqual(with_missed_names("Jets is new. I did it", "Jest is new. I Jest did it", {0: ("jet",)}),
                         "Jest is new. I did it")
        self.assertEqual(with_missed_names("jets is new", hinted, {}), "jets is new")

    def test_words_the_check_drops_stay(self):
        plain = "I know what you mean. So we got sidetracked onto Jira I think."
        self.assertEqual(with_missed_names(plain, "I know what you mean.", at("I know what you mean.", "Jira")), plain)

    def test_a_long_change_or_a_name_already_there_is_not_taken(self):
        plain = "we ran the old red jets widget tests"
        self.assertEqual(with_missed_names(plain, "we ran Jest tests", at("we ran Jest tests", "Jest")), plain)
        self.assertEqual(with_missed_names("ran the Jest suite", "ran Jest Jest suite", at("ran Jest Jest suite", "Jest")), "ran the Jest suite")
        many = "we ran Jest " + "and more words " * 3 + "tests"
        self.assertEqual(with_missed_names("we ran it tests", many, at(many, "Jest")), "we ran it tests")

    def test_empty_plain_text_stays_empty(self):
        self.assertEqual(with_missed_names("", "Yeah Jest", at("Yeah Jest", "Jest")), "")

    def test_a_name_counts_only_when_heard_alike_at_the_same_place_without_hints(self):
        self.assertEqual(checked_places("test with Jest. We just added", "test with jets. We just added", ["Jest"]), {2: ("jets",)})
        self.assertEqual(checked_places("we used Grafana here", "we used graph and a here", ["Grafana"]), {2: ("graph", "and", "a")})
        self.assertEqual(checked_places("we used Jest here", "we used Jest here", ["Jest"]), {2: ("jest",)})
        self.assertEqual(checked_places("Yeah, Python, Fig, I guess", "Yeah, high than thick, I guess", ["Python"]), {})
        self.assertEqual(checked_places("the Azure components", "the actual components", ["Azure"]), {})
        self.assertEqual(checked_places("Jest is new. I Jest did it", "jets is new. I quickly did it", ["Jest"]), {0: ("jets",)})

    def test_tool_names_and_the_jobs_own_names_are_checked(self):
        reader = self.reader("", "", "")
        names = reader.names_to_check(("Zorvalio", "Python", "software", "AI", "Voice check", "CI/CD", ".NET"))
        self.assertIn("Jest", names)
        self.assertEqual(names[:2], ["Zorvalio", "Python"])
        self.assertEqual(names.count("Python"), 1)
        for skipped in ("software", "AI", "Voice check", "CI/CD", ".NET"):
            self.assertNotIn(skipped, names)

    def test_reader_keeps_the_plain_text_and_adds_the_missed_name(self):
        reader = self.reader("I wrote tests with Jets widget, added a toggle.",
                             "I wrote tests with Jest, added a toggle.", "I wrote tests with jets, added a toggle.")
        answer = np.concatenate([tone(18), np.zeros(RATE // 2, dtype=np.float32), tone(10)])
        text = reader.read((answer * 32767).astype("<i2").tobytes(), ("Zorvalio",))
        self.assertEqual(text, "I wrote tests with Jest, added a toggle. I wrote tests with Jest, added a toggle.")
        self.assertEqual(reader.model.hotwords, [None, None])
        hints = [hint for hint in reader.checker.hints if hint]
        self.assertEqual(len(hints), 2)
        self.assertIn("Jest", hints[0].split(", "))
        self.assertIn("Zorvalio", hints[0].split(", "))
        self.assertEqual(reader.checker.hints.count(None), 2)

    def test_a_name_only_the_hints_heard_is_not_added(self):
        reader = self.reader("Yeah, hide and seek, I guess.", "Yeah, Python, Fig, I guess.", "Yeah, high than thick, I guess.")
        self.assertEqual(reader.read((tone(3) * 32767).astype("<i2").tobytes()), "Yeah, hide and seek, I guess.")

    def test_name_check_failure_keeps_the_plain_text(self):
        reader = self.reader("I wrote tests with Jets widget.", RuntimeError("whisper failed"), "")
        with self.assertLogs("robin.speech.answer_reader", "WARNING") as logs:
            self.assertEqual(reader.read((tone(3) * 32767).astype("<i2").tobytes()), "I wrote tests with Jets widget.")
        self.assertIn("whisper failed (RuntimeError)", logs.output[0])

    def test_a_late_name_check_is_not_waited_for(self):
        reader = self.reader("I wrote tests with Jets widget.", "I wrote tests with Jest.", "I wrote tests with jets.")
        checking = reader.checker.check

        def slow_check(samples, names):
            time.sleep(1)
            return checking(samples, names)
        reader.checker.check = slow_check
        started = time.perf_counter()
        with patch("robin.speech.answer_reader.CHECK_WAIT", 0.1), self.assertLogs("robin.speech.answer_reader", "WARNING") as logs:
            text = reader.read((tone(3) * 32767).astype("<i2").tobytes())
        self.assertEqual(text, "I wrote tests with Jets widget.")
        self.assertIn("no answer in time (TimeoutError)", logs.output[0])
        self.assertLess(time.perf_counter() - started, 0.8)

    def test_a_long_answer_waits_longer_for_a_slow_name_check(self):
        """A 90 s answer has 5 pieces. Whisper's retries on one piece took 2.6 s instead of 0.25 s (14.wav)."""
        self.assertEqual([AnswerReader.check_wait(count) for count in (1, 2, 3, 6)], [1.0, 2.0, 3.0, 3.0])
        reader = self.reader("I wrote tests with Jets widget.", "I wrote tests with Jest.", "I wrote tests with jets.")
        checking = reader.checker.check

        def slow_check(samples, names):
            time.sleep(0.3)
            return checking(samples, names)
        reader.checker.check = slow_check
        with patch("robin.speech.answer_reader.CHECK_WAIT", 0.2):
            long_text = reader.read((tone(45) * 32767).astype("<i2").tobytes())
            with self.assertLogs("robin.speech.answer_reader", "WARNING"):
                short_text = reader.read((tone(3) * 32767).astype("<i2").tobytes())
        self.assertEqual(long_text.split(" I wrote")[0], "I wrote tests with Jest.")
        self.assertEqual(short_text, "I wrote tests with Jets widget.")

    def test_a_rare_word_both_readers_heard_is_a_name_heard_badly(self):
        """Cut part of a real call: Parakeet "with jets" in lower case; Whisper without hints also "jets"."""
        reader = self.reader("I wrote a unit test with jets.", "I wrote a unit, test with Jest.", "I wrote a unit test with jets.")
        self.assertEqual(reader.read((tone(3) * 32767).astype("<i2").tobytes()), "I wrote a unit test with Jest.")
        reader = self.reader("I wrote a unit test.", "I wrote a unit Jest.", "I wrote a unit test.")
        self.assertEqual(reader.read((tone(3) * 32767).astype("<i2").tobytes()), "I wrote a unit test.")

    def test_whisper_gets_half_a_second_of_quiet_on_both_sides(self):
        """Real cut parts that end right after "Jest" lost the name without quiet after it."""
        heard = []
        checker = NameCheck(Path("unused"))
        checker.model = SimpleNamespace(transcribe=lambda samples, **options: (heard.append(samples) or [], None))
        checker.text(tone(2), "Jest")
        self.assertEqual(len(heard[0]), len(tone(2)) + RATE)
        self.assertFalse(heard[0][:RATE // 2].any() or heard[0][-RATE // 2:].any())

    def test_the_warm_up_reads_plain_silence_like_before(self):
        """Padded silence at warm-up ran out of graphics memory while the other models load."""
        heard = []

        def transcribe(samples, hotwords, **options):
            def parts():  # Whisper does the work only when the parts are read
                heard.append((len(samples), hotwords))
                yield SimpleNamespace(text="")
            return parts(), None
        checker = NameCheck(Path("unused"))
        checker.model = SimpleNamespace(transcribe=transcribe)
        checker.warm()
        self.assertEqual(sorted(heard, key=str), sorted([(RATE // 2, ", ".join(TOOL_WORDS)), (RATE // 2, None)], key=str))

    def test_a_rare_capital_word_spelled_like_a_hint_name_is_that_name(self):
        """Real cut parts: even with the hint, Whisper wrote "with Jets." with a capital letter."""
        reader = self.reader("I wrote a unit test with jets.", "I wrote a unit test with Jets.", "I wrote a unit test with jets.")
        self.assertEqual(reader.read((tone(3) * 32767).astype("<i2").tobytes()), "I wrote a unit test with Jest.")
        for hinted, unhinted in (("We wrote a Test plan.", "We wrote a test plan."), ("Jets are fast.", "jets are fast."),
                                 ("We saw the New York Jets.", "We saw the New York Jets.")):
            checker = FakeChecker("", "")
            self.assertEqual(checker.with_names_spelled_right(hinted, unhinted, ["Jest"]), hinted)
        self.assertEqual(FakeChecker("", "").with_names_spelled_right("it is Quite good", "it is quite good", ["Quiet"]),
                         "it is Quite good")

    @unittest.skipUnless((model_dir() / NAME_CHECK_MODEL / "tokenizer.json").is_file(), "needs the name check model")
    def test_whisper_word_numbers_tell_common_words_from_rare_ones(self):
        from tokenizers import Tokenizer
        checker = NameCheck(Path("unused"))
        checker.model = SimpleNamespace(hf_tokenizer=Tokenizer.from_file(str(model_dir() / NAME_CHECK_MODEL / "tokenizer.json")))
        for word in ("test", "just", "actual", "seek", "paris"):
            self.assertTrue(checker.common(word), word)
        for word in ("jets", "widget", "kafka", "milan", "i'm"):
            self.assertFalse(checker.common(word), word)
        self.assertTrue(checker.normally_small("just"))
        self.assertFalse(checker.normally_small("paris"))

    @unittest.skipUnless((model_dir() / NAME_CHECK_MODEL / "tokenizer.json").is_file(), "needs the name check model")
    def test_real_names_and_short_forms_stay_with_the_real_word_list(self):
        """Checkers' cases: all three readers heard the real word, so it must not become a tool name."""
        from tokenizers import Tokenizer
        tokenizer = Tokenizer.from_file(str(model_dir() / NAME_CHECK_MODEL / "tokenizer.json"))
        names = ["Jest", "Jira", "Python", "Kotlin", "Figma", "Cypress", "Redis", "Sentry", "Vite", "Spark", "Quiet", "Nest",
                 "Kubernetes", "Postgres", "Supabase", "Jasmine",
                 "Jenkins", "JavaScript", "OpenAI"]
        for plain, hinted, expected in (
                ("We met Kira and Peyton in Cyprus.", "We met Jira and Python in Cypress.", "We met Kira and Peyton in Cyprus."),
                ("I used Six Sigma, Reddit and Gentry with Vito.", "I used Six Figma, Redis and Sentry with Vite.",
                 "I used Six Sigma, Reddit and Gentry with Vito."),
                ("We trained neural nets daily.", "We trained neural Nest daily.", "We trained neural nets daily."),
                ("We run Cubernetes and Postgress.", "We run Kubernetes and Postgres.", "We run Kubernetes and Postgres."),
                ("We use Jenkens daily.", "We use Jenkins daily.", "We use Jenkins daily."),
                ("I wrote Java Script with Open AI.", "I wrote JavaScript with OpenAI.", "I wrote JavaScript with OpenAI."),
                ("and I'm just going home", "and Jest going home", "and I'm just going home"),
                ("so it's just fine", "so Jest fine", "so it's just fine"),
                ("I wrote a unit test with jets.", "I wrote a unit test with Jets.", "I wrote a unit test with Jest."),
                ("We watched the New York Jets win.", "We watched the New York Jest win.",
                 "We watched the New York Jets win."),
                ("I read about Rosa Parks today.", "I read about Rosa Spark today.", "I read about Rosa Parks today."),
                ("we went to the parks today", "we went to the Spark today", "we went to the parks today"),
                ("we went to the parks today", "we went to the Parks today", "we went to the parks today"),
                ("We met the Sparks team.", "We met the Spark team.", "We met the Sparks team."),
                ("We moved to Supabace.", "We moved to Supabase.", "We moved to Supabace."),
                ("We gave Catherine Kubernetis access.", "We gave Katherine Kubernetes access.",
                 "We gave Catherine Kubernetis access."),
                ("I met Yasmine today.", "I met Jasmine today.", "I met Yasmine today."),
                ('I wrote tests ("jets" mostly).', 'I wrote tests ("Jest" mostly).', 'I wrote tests ("Jest" mostly).'),
                ('I use React ("jets" mostly).', 'I use React ("Jest" mostly).', 'I use React ("Jest" mostly).'),
                ("it is quite good", "it is Quiet good", "it is quite good"),
                ("it is quite good", "it is Quite good", "it is quite good")):
            reader = AnswerReader(boost=True)
            reader.model, reader.checker = FakeModel(plain), NameCheck(Path("unused"))
            reader.checker.model = SimpleNamespace(hf_tokenizer=tokenizer)
            reader.checker.text = lambda samples, hints, hinted=hinted, plain=plain: hinted if hints else plain
            reader.names_to_check = lambda words: names
            self.assertEqual(reader.read((tone(3) * 32767).astype("<i2").tobytes()), expected, plain)
        checker = NameCheck(Path("unused"))
        checker.model = SimpleNamespace(hf_tokenizer=tokenizer)
        self.assertEqual(checker.with_names_spelled_right("we went to the Parks today", "we went to the parks today",
                                                          ["Spark"]), "we went to the Parks today")
        self.assertEqual(checker.with_names_spelled_right("unit test with Jets.", "unit test with jets.", ["jest", "Jest"]),
                         "unit test with Jest.")
        # A capital without hints may be a real name, so the word stays; small letters (also after a quote) do not.
        for plain, unhinted, fixed in (("I wrote tests with Jets.", "I wrote tests with Jets.", False),
                                       ("I love the Jets.", "I love the Jets.", False),
                                       ('I use React "Jets" daily.', 'I use React "Jets" daily.', False),
                                       ("We watched the game, Jets won.", "We watched the game. Jets won.", False),
                                       ('I use React "jets" daily.', 'I use React "jets" daily.', True)):
            reader = AnswerReader(boost=True)
            reader.model, reader.checker = FakeModel(plain), checker
            hinted = plain.replace("Jets", "Jest").replace("jets", "Jest")
            checker.text = lambda samples, hints, hinted=hinted, unhinted=unhinted: hinted if hints else unhinted
            reader.names_to_check = lambda words: names
            self.assertEqual(reader.read((tone(3) * 32767).astype("<i2").tobytes()), hinted if fixed else plain, plain)
        plain = "New York Jets and fighter jets flew."
        reader = AnswerReader(boost=True)
        reader.model, reader.checker = FakeModel(plain), checker
        checker.text = lambda samples, hints: "New York Jest and fighter jets flew." if hints else plain
        reader.names_to_check = lambda words: names
        self.assertEqual(reader.read((tone(3) * 32767).astype("<i2").tobytes()), plain)

    def test_a_name_the_user_saved_and_quotes_stay(self):
        reader = self.reader("I worked on the Jets app.", "I worked on the Jest app.", "I worked on the jets app.")
        reader.names_to_check = lambda words: ["Jets", "Jest"]
        self.assertEqual(reader.read((tone(3) * 32767).astype("<i2").tobytes()), "I worked on the Jets app.")
        checker = FakeChecker("", "")
        self.assertEqual(checker.with_names_spelled_right('tests with Jets".', 'tests with jets".', ["Jets", "Jest"]),
                         'tests with Jets".')
        self.assertEqual(checker.with_names_spelled_right('tests with Jets".', 'tests with jets".', ["Jest"]),
                         'tests with Jest".')
        names = self.reader("", "", "").names_to_check(("Next.js", "Go", "C#"))
        self.assertEqual(names[0], "Next.js")
        self.assertNotIn("Go", names)

    def test_a_sentence_can_end_inside_quotes(self):
        self.assertTrue(starts_sentence(['said', '"go."', 'Jets'], 2))
        self.assertTrue(starts_sentence(['(done.)', 'Jets'], 1))
        self.assertTrue(starts_sentence(['[done.]', 'Jets'], 1))
        self.assertFalse(starts_sentence(['tests,', 'e.g.', 'Jets'], 2))
        self.assertFalse(starts_sentence(['said', '"go"', 'Jets'], 2))
        self.assertFalse(starts_sentence(['"', 'Jets'], 1))

    def test_words_the_user_typed_are_checked_even_in_lower_case(self):
        reader = self.reader("", "", "")
        names = reader.names_to_check(("svelte", "database", "Database", "software", "Zorvalio", "pytest"))
        self.assertEqual(names[:3], ["svelte", "Zorvalio", "pytest"])
        self.assertNotIn("database", names)
        self.assertNotIn("Database", names)
        self.assertNotIn("software", names)

    def test_no_graphics_card_turns_the_name_check_off(self):
        reader = AnswerReader(boost=True)
        reader.model = FakeModel("I wrote tests with Jets widget.")
        with patch.object(NameCheck, "on_graphics_card", return_value=None), \
                patch("faster_whisper.WhisperModel") as made, self.assertLogs("robin.speech.answer_reader", "WARNING") as logs:
            text = reader.read((tone(3) * 32767).astype("<i2").tobytes())
        self.assertEqual(text, "I wrote tests with Jets widget.")
        self.assertIsNone(reader.checker)
        made.assert_not_called()
        self.assertIn("RuntimeError", logs.output[0])

    def test_a_common_word_next_to_a_name_stays(self):
        plain = "I wrote a unit test for it."
        hinted = "I wrote a unit Jest for it."
        self.assertEqual(with_missed_names(plain, hinted, checked_places(hinted, plain, ["Jest"])), plain)
        self.assertEqual(with_missed_names("Okay, I just added it.", "Okay, I Jest added it.",
                                           checked_places("Okay, I Jest added it.", "Okay, I just added it.", ["Jest"])),
                         "Okay, I just added it.")
        self.assertEqual(with_missed_names("and I'm just going home", "and Jest going home",
                                           checked_places("and Jest going home", "and I'm just going home", ["Jest"])),
                         "and I'm just going home")
        for plain, hinted, unhinted, expected in (
                ("unit test with Jets we just added", "unit test with Jest we just added",
                 "unit test with jets we just added", "unit test with Jest we just added"),
                ("unit test with Jets widget, added", "unit test with Jest. We just added",
                 "unit test with jets. We just added", "unit test with Jest. We just added"),
                ("Jets are fast.", "Jest are fast.", "jets are fast.", "Jets are fast."),
                ("We met in Paris and Milan.", "We met in Prisma and Milan.", "We met in Paris and Milan.",
                 "We met in Paris and Milan."),
                ("I wrote it with Just.", "I wrote it with Jest.", "I wrote it with just.", "I wrote it with Jest."),
                ("and I'm just going home", "and Jest going home", "and I'm just going home", "and I'm just going home"),
                ("I met Kira on Reddit with Jess and Peyton.", "I met Jira on Redis with Jest and Python.",
                 "I met Kira on Reddit with Jess and Peyton.", "I met Kira on Reddit with Jess and Peyton."),
                ("I met Kira on Reddit with Jess.", "I met Kira on Reddit with Jess.",
                 "I met Kira on Reddit with Jess.", "I met Kira on Reddit with Jess.")):
            reader = self.reader(plain, hinted, unhinted)
            reader.names_to_check = lambda words: ["Jest", "Prisma", "Jira", "Redis", "Python"]
            self.assertEqual(reader.read((tone(3) * 32767).astype("<i2").tobytes()), expected, plain)

    def test_name_check_that_cannot_load_keeps_the_plain_reader(self):
        reader = AnswerReader(boost=True)
        reader.model = FakeModel("I wrote tests with Jets widget.")
        with patch("robin.speech.answer_reader.NameCheck.load", side_effect=RuntimeError("no memory")) as load, \
                self.assertLogs("robin.speech.answer_reader", "WARNING"):
            first = reader.read((tone(3) * 32767).astype("<i2").tobytes())
        self.assertEqual(first, "I wrote tests with Jets widget.")
        self.assertEqual(reader.read((tone(3) * 32767).astype("<i2").tobytes()), "I wrote tests with Jets widget.")
        self.assertIsNone(reader.checker)
        self.assertEqual(load.call_count, 1)

    def test_switch_off_reads_like_before(self):
        reader = AnswerReader()
        reader.model = FakeModel("I wrote tests with Jets widget.")
        with patch("robin.speech.answer_reader.NameCheck") as made:
            text = reader.read((tone(3) * 32767).astype("<i2").tobytes(), ("Zorvalio",))
        self.assertEqual(text, "I wrote tests with Jets widget.")
        made.assert_not_called()
        self.assertEqual(reader.names_to_check(("Zorvalio",)), [])

    def test_room_switch_sets_the_check_only_for_the_answer_reader(self):
        for value, boost in ((None, True), ("1", True), ("0", False)):
            environment = {key: text for key, text in os.environ.items() if key != "INTERVIEW_TOOL_WORDS"}
            if value is not None:
                environment["INTERVIEW_TOOL_WORDS"] = value
            with tempfile.TemporaryDirectory() as folder, patch.dict("os.environ", environment, clear=True), \
                    patch("robin.interview.room.AnswerReader", wraps=AnswerReader) as made:
                create_app(Path(folder) / "jobs.sqlite3", web_enabled=False)
            self.assertEqual(made.call_args_list[0].kwargs, {"boost": boost})
            self.assertEqual(made.call_args_list[1].kwargs, {})


class SpeechSetupTests(unittest.TestCase):
    def test_cpu_install_includes_both_readers_and_respects_the_switch(self):
        with patch.dict("os.environ", {"INTERVIEW_SPEECH_DEVICE":"cpu"}, clear=True), \
                patch("robin.setup_models.install") as install:
            install_readers(Path("models"))
            self.assertEqual([c.args[1] for c in install.call_args_list], [CHECK_MODEL_NAME, GREETING_MODEL, LIVE_MODEL_NAME])
            install.reset_mock()
            with patch.dict("os.environ", {"INTERVIEW_GREETING_MODEL":"0", "INTERVIEW_LIVE_READER":"vosk"}):
                install_readers(Path("models"))
            self.assertEqual([c.args[1] for c in install.call_args_list], [CHECK_MODEL_NAME])
            install.reset_mock()
            with patch.dict("os.environ", {"INTERVIEW_LIVE_READER":"vosk"}):
                install_readers(Path("models"))
            self.assertEqual([c.args[1] for c in install.call_args_list], [CHECK_MODEL_NAME, GREETING_MODEL])


class QuietDecoder:
    """Stands in for the small Vosk model, so the test does not need its files."""
    def AcceptWaveform(self, pcm):
        return False

    def PartialResult(self):
        return '{"partial": ""}'

    def FinalResult(self):
        return '{"text": ""}'


class RoomUsesAnswerReaderTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        decoder = patch("robin.speech.voice.Speech.new_decoder", side_effect=QuietDecoder)
        decoder.start()
        self.addCleanup(decoder.stop)
        self.app = create_app(Path(folder.name) / "jobs.sqlite3", web_enabled=False)
        self.client = self.app.test_client()
        self.client.get("/")
        with self.client.session_transaction() as state:
            self.headers = {"X-Room-Token": state["token"]}
        for target in ("ready", "read"):
            patcher = patch(f"robin.interview.room.AnswerReader.{target}",
                            return_value=True if target == "ready" else "the whole answer")
            setattr(self, target, patcher.start())
            self.addCleanup(patcher.stop)

    def hear(self):
        return self.client.post("/room/hear", headers=self.headers,
                                content_type="application/octet-stream", data=b"abcd")

    def live(self, number, mode, data, recording="1" * 36):
        headers = {**self.headers, "X-Recording": recording, "X-Part": str(number), "X-Mode": mode}
        return self.client.post("/room/live-words", headers=headers,
                                content_type="application/octet-stream", data=data)

    def test_hear_uses_only_the_answer_reader(self):
        with patch("robin.interview.room.Speech.hear") as vosk, patch("robin.interview.room.JobWordReader.read") as whisper:
            self.assertEqual(self.hear().json["text"], "the whole answer")
        self.read.assert_called_once_with(b"abcd", ())
        vosk.assert_not_called()
        whisper.assert_not_called()

    def test_short_greeting_keeps_the_pause_between_two_words(self):
        reader = AnswerReader()
        phrase = np.array([1100, 900, 0, 0, 0, -200, -1500], dtype='<i2')
        reader.read_greeting(np.pad(phrase, (9600, 12000)).tobytes())
        self.read.assert_called_once_with(np.pad(phrase, (3200, 1600)).tobytes())
        self.assertEqual(reader.read_greeting(bytes(200)), "")

    def test_english_welcome_falls_back_if_the_reader_changes_alphabet(self):
        reader = AnswerReader()
        audio = np.full(8000, 512, dtype="<i2").tobytes()
        self.read.return_value = "Хай купа."
        self.assertEqual(reader.read_greeting(audio), "")
        self.read.return_value = "Hello, José."
        self.assertEqual(reader.read_greeting(audio), "Hello, José.")

    def test_welcome_uses_the_normal_reader_when_the_extra_one_is_cold(self):
        headers = {**self.headers, "X-Interview-Phase":"welcome"}
        response = self.client.post("/room/hear", headers=headers,
                                    content_type="application/octet-stream", data=b"abcd")
        self.assertEqual(response.json["text"], "the whole answer")
        self.read.assert_called_once_with(b"abcd", ())

    def test_hear_gives_the_jobs_words_to_the_answer_reader(self):
        use_sample_model(self)
        with self.client.session_transaction() as state:
            token = state["token"]
        job = self.client.post("/jobs", data={"company": "Example", "role": "Engineer", "details": "Use Python.",
                                              "entry": uuid4().hex, "token": token}).location
        response = self.client.post(job + "/room/hear", headers=self.headers,
                                    content_type="application/octet-stream", data=b"abcd")
        self.assertEqual(response.json["text"], "the whole answer")
        self.read.assert_called_once_with(b"abcd", ("Example", "Python"))

    def test_live_end_reads_every_part_of_the_audio(self):
        with patch("robin.interview.room.JobWordReader.read") as whisper:
            self.assertEqual(self.live(0, "more", b"aaaa").status_code, 200)
            self.read.assert_not_called()
            self.assertEqual(self.live(1, "end", b"bb").json["text"], "the whole answer")
        self.read.assert_called_once_with(b"aaaabb", ())
        whisper.assert_not_called()

    def test_reader_failure_lets_the_candidate_type(self):
        self.read.side_effect = RuntimeError("model failed")
        response = self.hear()
        self.assertEqual(response.status_code, 503)
        self.assertIn("type", response.json["error"])

    def test_switch_off_keeps_the_old_reading(self):
        self.app.config["ANSWER_READER"] = False
        with patch("robin.interview.room.Speech.hear", return_value="draft"), patch("robin.interview.room.JobWordReader.ready", return_value=True), \
                patch("robin.interview.room.JobWordReader.read", return_value="old words") as whisper:
            self.assertEqual(self.hear().json["text"], "old words")
        whisper.assert_called_once()
        self.read.assert_not_called()

    def test_missing_model_files_keep_the_old_reading(self):
        self.ready.return_value = False
        with patch("robin.interview.room.Speech.hear", return_value="draft"), patch("robin.interview.room.JobWordReader.ready", return_value=False):
            self.assertEqual(self.hear().json["text"], "draft")
        self.read.assert_not_called()


@unittest.skipUnless(AnswerReader().ready() and SAMPLE_VOICE.is_file(), "local Parakeet model or sample voice missing")
class RealModelTests(unittest.TestCase):
    def test_reads_a_recorded_answer(self):
        with wave.open(str(SAMPLE_VOICE)) as audio:
            pcm = audio.readframes(audio.getnframes())
        expected = re.findall(r"[a-z']+", SAMPLE_VOICE.with_suffix(".txt").read_text().lower())
        heard = re.findall(r"[a-z']+", AnswerReader().read(pcm).lower())
        self.assertGreater(len(expected), 300)
        self.assertGreater(SequenceMatcher(None, expected, heard, autojunk=False).ratio(), .9)

    def test_silence_gives_no_words(self):
        self.assertEqual(AnswerReader().read(np.zeros(RATE, dtype="<i2").tobytes()), "")

    def test_name_check_changes_nothing_on_a_meeting_answer_and_is_fast(self):
        with wave.open(str(SAMPLE_VOICE)) as audio:
            pcm = audio.readframes(audio.getnframes())
        reader = AnswerReader(boost=True)
        reader.warm()
        started = time.perf_counter()
        checked = reader.read(pcm)
        took = time.perf_counter() - started
        self.assertEqual(checked, AnswerReader().read(pcm))
        self.assertLess(took, len(pcm) / 2 / RATE / 4)

    @unittest.skipUnless(OWN_VOICE.is_file() and ROOM_CUT_PART.is_file(), "the user's own voice stays on the user's computer only")
    @unittest.skipUnless(graphics_card(), "the name check needs the graphics card (run with the service's LD_LIBRARY_PATH)")
    def test_name_check_writes_a_rare_tool_name_in_the_whole_line_and_in_the_rooms_cut_part(self):
        for path in (OWN_VOICE, ROOM_CUT_PART):
            with wave.open(str(path)) as audio:
                pcm = audio.readframes(audio.getnframes())
            self.assertNotIn("Jest", AnswerReader().read(pcm))
            with patch("robin.speech.answer_reader.CHECK_WAIT", 30):
                self.assertIn("with Jest", AnswerReader(boost=True).read(pcm))


if __name__ == "__main__":
    unittest.main()
