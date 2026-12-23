"""Read a spoken answer with the local Parakeet model (sherpa-onnx on the CPU).

On real accented English it loses far fewer words than the Vosk draft and the Whisper merge
(Technical interview rounds/evidence/speech-accent-results.md).
"""
import ctypes
import difflib
import logging
import os
import re
import threading
import time
import unicodedata
from concurrent.futures import ThreadPoolExecutor

import numpy as np

from robin.models import CHECK_MODEL_NAME, model_dir
from robin.speech.job_words import TERMS

RATE = 16000
MODEL_NAME = CHECK_MODEL_NAME
FILES = ("encoder.int8.onnx", "decoder.int8.onnx", "joiner.int8.onnx", "tokens.txt")
LONGEST_PIECE = 20 * RATE
SEARCH_WINDOW = 4 * RATE
STEP = RATE // 100
TOOL_WORDS = ("Jest", "Grafana", "Kafka", "React", "Redux", "TypeScript", "JavaScript", "Python", "Kubernetes",
              "Docker", "Terraform", "PostgreSQL", "Postgres", "Redis", "MongoDB", "MySQL", "GraphQL", "Webpack",
              "Vite", "Kotlin", "Scala", "Elasticsearch", "GitHub", "Jenkins", "Prometheus", "Datadog", "Sentry",
              "Playwright", "Cypress", "Storybook", "Angular", "Tailwind", "Figma", "Jira", "Wix", "LangChain",
              "OpenAI", "Django", "FastAPI", "PyTorch", "NumPy", "pytest", "OAuth", "Azure", "AWS", "API", "SQL",
              "LLM")
NAME_CHECK_MODEL = "job-whisper-small-en"
MOST_REPLACED = 4
MOST_ADDED = 8
MOST_READS = 8
ONE_NAME = re.compile(r"[A-Za-z][A-Za-z0-9.]+[A-Za-z0-9]")
ALIKE = 0.7
VERY_ALIKE = 0.85
CHECK_WAIT = 1.0
LONGEST_CHECK_WAIT = 3.0
COMMON_JOB_WORDS = {term for term in TERMS if term.islower() and term not in TOOL_WORDS}
COMMON_WORD_LIMIT = 10000


def quietest_point(samples, start, stop):
    """The 10 ms window with the least sound between start and stop."""
    window = samples[start:stop]
    count = len(window) // STEP
    if count == 0:
        return stop
    powers = (window[:count * STEP].reshape(count, STEP) ** 2).mean(axis=1)
    return start + int(powers.argmin()) * STEP


def pieces(samples):
    """Cut long audio only in the quietest moment near each 20 s mark, never inside a word."""
    result, start = [], 0
    while len(samples) - start > LONGEST_PIECE:
        cut = quietest_point(samples, start + LONGEST_PIECE - SEARCH_WINDOW, start + LONGEST_PIECE)
        result.append(samples[start:cut])
        start = cut
    result.append(samples[start:])
    return result


def word_key(word):
    return re.sub(r"[^\w']", "", word).casefold()


def with_missed_names(plain, checked, places, normally_small=lambda word: True):
    """Keep the plain text. Take a short part of the checked text only where it holds a checked name the plain text
    missed. places maps each checked name's word place to the words heard there without hints.

    When Parakeet heard exactly those words too, two readers agree, so the words stay ("unit test", not "unit Jest";
    "in Paris", not "in Prisma"). A capital letter inside a sentence shows Parakeet heard a name when the word is
    normally written small ("with Just") or is about one letter away from a tool name ("Cubernetes", also two
    words joined: "Java Script"), not for "Kira", "Gentry" or "Reddit". places holds None where a tool name was
    heard with its letters in another order ("with jets"): there is no real word to keep."""
    old, new = plain.split(), checked.split()
    if not old:
        return plain
    old_keys, new_keys = [word_key(w) for w in old], [word_key(w) for w in new]
    missed = {place: heard for place, heard in places.items() if new_keys[place] not in old_keys}
    matcher = difflib.SequenceMatcher(None, old_keys, new_keys, autojunk=False)
    result = []
    for kind, old_start, old_end, new_start, new_end in matcher.get_opcodes():
        inside = [heard for place, heard in missed.items() if new_start <= place < new_end]
        names_here = new_keys[new_start:new_end]
        span = old_keys[old_start:old_end]
        close = bool(span) and (all(one_letter_away(key, names_here) for key in span)
                                or one_letter_away("".join(span), names_here))
        small_word = all(map(normally_small, old_keys[old_start:old_end]))
        named = heard_as_name(old, old_start, old_end) and (small_word or close)
        both_heard = tuple(old_keys[old_start:old_end]) in inside and not named
        short = old_end - old_start <= MOST_REPLACED and new_end - new_start <= MOST_ADDED
        take = kind != "equal" and inside and short and not both_heard
        result += new[new_start:new_end] if take else old[old_start:old_end]
    return " ".join(result)


def one_letter_away(key, names_here):
    """"cubernetes" and "kubernetes": the same word as a built-in tool name but for about one letter. Own words are
    left out: they can be real names or job words ("Jasmine", "Spark")."""
    tool_keys = {word_key(name) for name in TOOL_WORDS}
    return any(name in tool_keys and difflib.SequenceMatcher(None, key, name).ratio() >= VERY_ALIKE
               for name in names_here)


def heard_as_name(words, start, end):
    """A word has a capital letter inside a sentence, so the reader heard a name there."""
    for place in range(start, end):
        is_i = word_key(words[place]).split("'")[0] == "i"
        if words[place][0].isupper() and not is_i and not starts_sentence(words, place):
            return True
    return False


SHORT_FORMS = {"e.g.", "i.e.", "etc.", "vs.", "mr.", "mrs.", "ms.", "dr."}


def starts_sentence(words, place):
    if place == 0:
        return True
    before = words[place - 1].rstrip("\"')]”’»")
    return before[-1:] in (".", "?", "!") and before.lower() not in SHORT_FORMS


def spelled_alike(key, heard):
    """The words heard at that place, alone or together, are spelled almost like the name ("jets" for "jest")."""
    return any(difflib.SequenceMatcher(None, key, word).ratio() >= ALIKE for word in [*heard, "".join(heard)])


def same_letters(key, name_key):
    """"jets" and "jest": the same letters in another order. "Jess", "Kira" or "Reddit" are other words."""
    return key.isalpha() and key != name_key and sorted(key) == sorted(name_key)


def name_with_same_letters(word, names):
    """The name with the same letters as the word ("Jest" for "Jets"). None when the word is itself one of them."""
    keys = {word_key(name) for name in names}
    if word_key(word) in keys:
        return None
    return next((name for name in names if same_letters(word_key(word), word_key(name))), None)


def unhinted_at_places(words, unhinted_words):
    """For each hinted word place, the places of the words the reading without hints has there (lined up like
    checked_places)."""
    keys, unhinted_keys = [word_key(word) for word in words], [word_key(word) for word in unhinted_words]
    at = {}
    for kind, old_start, old_end, new_start, new_end in difflib.SequenceMatcher(
            None, unhinted_keys, keys, autojunk=False).get_opcodes():
        for place in range(new_start, new_end):
            same = old_start + place - new_start
            at[place] = [same] if kind == "equal" else list(range(old_start, old_end))
    return at


def written_small_there(unhinted_words, places):
    """Without hints Whisper wrote the word in small letters. A capital ("New York Jets", "I love the Jets") may be
    a real name, so the word stays."""
    return bool(places) and not any(starts_with_capital(unhinted_words[place]) for place in places)


def starts_with_capital(word):
    first = re.search(r"[A-Za-z]", word)
    return bool(first) and first.group().isupper()


def checked_places(hinted, unhinted, names):
    """Word places in the hinted text with a name that the reading without hints heard almost the same there,
    each with the words heard there without hints."""
    wanted = {word_key(name) for name in names}
    old, new = [word_key(w) for w in unhinted.split()], [word_key(w) for w in hinted.split()]
    places = {}
    for kind, old_start, old_end, new_start, new_end in difflib.SequenceMatcher(None, old, new, autojunk=False).get_opcodes():
        for place in range(new_start, new_end):
            heard = [old[old_start + place - new_start]] if kind == "equal" else old[old_start:old_end]
            if new[place] in wanted and spelled_alike(new[place], heard):
                places[place] = tuple(heard)
    return places


class NameCheck:
    """Small Whisper with the names as hint words. It hears rare names, like "Jest", that Parakeet misses."""
    def __init__(self, directory=None):
        self.directory = directory or model_dir() / NAME_CHECK_MODEL
        self.model = None

    def load(self):
        if self.model is None:
            from faster_whisper import WhisperModel
            self.model = self.on_graphics_card(WhisperModel)
            if self.model is None:
                raise RuntimeError("No graphics card: on the CPU the check comes too late and slows the answer")

    def on_graphics_card(self, WhisperModel):
        if os.getenv("INTERVIEW_SPEECH_DEVICE", "auto") == "cpu":
            return None
        try:
            import ctranslate2
            if not ctranslate2.get_cuda_device_count():
                return None
            for library in ("libcublas.so.12", "libcudnn.so.9"):
                ctypes.CDLL(library)
            return WhisperModel(str(self.directory), device="cuda", compute_type="int8_float16", local_files_only=True)
        except (OSError, RuntimeError, ValueError):
            return None

    def check(self, samples, names):
        """The text heard with the names as hints, and the places of names also heard without hints.

        Hints alone can make Whisper hear a name that was not said ("hide and seek" -> "Python, Fig")."""
        with ThreadPoolExecutor(max_workers=2) as pool:
            hinted = pool.submit(self.text, samples, ", ".join(names))
            unhinted = pool.submit(self.text, samples, None)
            hinted_text = self.with_names_spelled_right(hinted.result(), unhinted.result(), names)
            places = checked_places(hinted_text, unhinted.result(), names)
        words = hinted_text.split()
        unhinted_words = unhinted.result().split()
        at = unhinted_at_places(words, unhinted_words)
        return hinted_text, {place: None if self.heard_badly(words, place, heard, names,
                                                             written_small_there(unhinted_words, at.get(place, [])))
                             else heard for place, heard in places.items()}

    def heard_badly(self, words, place, heard, names, small):
        """Without hints Whisper heard a tool name with its letters in another order, in small letters ("jets" for
        "Jest"), and that word is rare, so there is no real word to keep. Only for the built-in tool names: own
        words can be normal words ("Nest", "Spark"). A capital without hints ("New York Jets"), a sentence start in
        this text, or a word that is itself a hint name (the user saved "Jets") keeps it."""
        if len(heard) != 1 or heard[0] in {word_key(name) for name in names} or not small:
            return False
        tool = word_key(words[place]) in {word_key(name) for name in TOOL_WORDS}
        return (tool and same_letters(heard[0], word_key(words[place])) and not self.common(heard[0])
                and not starts_sentence(words, place))

    def with_names_spelled_right(self, hinted, unhinted, names):
        """Even with the hint, Whisper sometimes writes a tool name with its letters in another order: "with Jets",
        while without hints it wrote "with jets". The hint made it a name, so it is the tool name with the same
        letters. A word Whisper writes with a capital also without hints ("New York Jets") stays, and own words
        are never used here ("parks" never becomes a saved "Spark")."""
        words, unhinted_words = hinted.split(), unhinted.split()
        name_keys = {word_key(name) for name in names}
        for place, there in unhinted_at_places(words, unhinted_words).items():
            word = words[place]
            same_word = len(there) == 1 and word_key(unhinted_words[there[0]]) == word_key(word)
            small = same_word and written_small_there(unhinted_words, there)
            name = None if word_key(word) in name_keys else name_with_same_letters(word, TOOL_WORDS)
            if small and name and heard_as_name(words, place, place + 1) and not self.common(word_key(word)):
                words[place] = re.sub(r"[A-Za-z0-9']+", name, word, count=1)
        return " ".join(words)

    def common(self, word):
        """Whisper's word list gives common words low numbers: "test" 1332, "Paris" 6342; "jets" is 20792."""
        return self.common_form(word.lower()) or self.common_form(word.capitalize())

    def normally_small(self, word):
        """"just" is a common word in small letters. "Paris" is common only with a capital letter."""
        return self.common_form(word.lower())

    def common_form(self, form):
        tokens = self.model.hf_tokenizer.encode(" " + form, add_special_tokens=False).ids
        return len(tokens) == 1 and tokens[0] < COMMON_WORD_LIMIT

    def text(self, samples, hints):
        # Quiet on both sides: a part cut right after a word ("with Jest|") lost the name without it.
        return self.read(np.pad(samples, (RATE // 2, RATE // 2)), hints)

    def read(self, samples, hints):
        parts, _ = self.model.transcribe(samples, language="en", beam_size=1, hotwords=hints,
                                         condition_on_previous_text=False, without_timestamps=True)
        return " ".join(part.text.strip() for part in parts)

    def warm(self):
        """Both readings of 0.5 s of plain silence, as before. Padded silence here ran out of graphics memory
        while the other models load (fresh starts: 4 of 4 failed, plain silence 0 of 3)."""
        silence = np.zeros(RATE // 2, dtype=np.float32)
        with ThreadPoolExecutor(max_workers=2) as pool:
            list(pool.map(lambda hints: self.read(silence, hints), (", ".join(TOOL_WORDS), None)))


class AnswerReader:
    def __init__(self, directory=None, boost=False):
        self.directory = directory or model_dir() / os.getenv("INTERVIEW_ANSWER_MODEL", MODEL_NAME)
        self.model = None
        self.boost = boost
        self.checker = None
        self.lock = threading.Lock()

    def ready(self):
        return all((self.directory / name).is_file() for name in FILES)

    def load(self):
        if self.model is None:
            from sherpa_onnx import OfflineRecognizer
            parts = {part: str(self.directory / f"{part}.int8.onnx") for part in ("encoder", "decoder", "joiner")}
            self.model = OfflineRecognizer.from_transducer(
                **parts, tokens=str(self.directory / "tokens.txt"), num_threads=4, feature_dim=128,
                model_type="nemo_transducer")
        if self.boost and self.checker is None:
            try:
                checker = NameCheck()
                checker.load()
                self.checker = checker
            except Exception as error:
                logging.getLogger(__name__).warning("Name check off: %s (%s)", error, type(error).__name__)
                self.boost = False

    def warm(self):
        with self.lock:
            self.load()
            stream = self.model.create_stream()
            stream.accept_waveform(RATE, np.zeros(RATE // 2, dtype=np.float32))
            self.model.decode_stream(stream)
            if self.checker:
                self.checker.warm()

    def read_greeting(self, pcm):
        # A short greeting can have more room silence than speech. Keep the pauses between words.
        samples = np.frombuffer(pcm, dtype="<i2")
        edges = np.flatnonzero(np.abs(samples.astype(np.int32)) > 98)
        if not edges.size:
            return ""
        phrase = samples[edges[0]:edges[-1]+1]
        text = self.read(np.pad(phrase, (RATE // 5, RATE // 10)).tobytes())
        # The extra reader is multilingual. Let the English reader handle a language mismatch.
        if any(ch.isalpha() and "LATIN" not in unicodedata.name(ch, "") for ch in text):
            return ""
        return text

    def read(self, pcm, words=()):
        samples = np.frombuffer(pcm, dtype="<i2").astype(np.float32) / 32768
        if not samples.size or not samples.any():
            return ""
        with self.lock:
            self.load()
            names = self.names_to_check(words)
            parts = pieces(samples)
            texts = self.read_with_names(parts, names) if names else [self.plain_text(piece) for piece in parts]
        return " ".join(text for text in texts if text)

    def names_to_check(self, words):
        """The job's own one-word names first, so long hints never cut them, then tool names.
        Common job words ("database", "server") are not names. A lower-case word the user typed ("svelte") is."""
        if self.checker is None:
            return []
        job_names = [word for word in words if ONE_NAME.fullmatch(word) and word.casefold() not in COMMON_JOB_WORDS]
        return list(dict.fromkeys([*job_names, *TOOL_WORDS]))

    def read_with_names(self, parts, names):
        """Read each piece with Parakeet and the name check, all at the same time.

        After Parakeet is done the answer waits for the check at most check_wait seconds; a late check is not used."""
        pool = ThreadPoolExecutor(max_workers=min(MOST_READS, 2 * len(parts)))
        try:
            plain = [pool.submit(self.plain_text, piece) for piece in parts]
            checked = [pool.submit(self.checker.check, piece, names) for piece in parts]
            texts = [text.result() for text in plain]
            if not any(texts):
                return texts  # Only room noise. The name check would try again and again.
            deadline = time.monotonic() + self.check_wait(len(parts))
            small = self.checker.normally_small
            return [self.merged(text, later, deadline, small) for text, later in zip(texts, checked)]
        finally:
            pool.shutdown(wait=False, cancel_futures=True)

    @staticmethod
    def check_wait(piece_count):
        """One second for a short part. A long answer has more 20 s pieces, and Whisper retries a piece it read
        badly (2.6 s instead of 0.25 s), so it waits up to LONGEST_CHECK_WAIT."""
        return min(CHECK_WAIT * piece_count, LONGEST_CHECK_WAIT)

    @staticmethod
    def merged(plain, later, deadline, normally_small):
        try:
            hinted, places = later.result(timeout=max(0, deadline - time.monotonic()))
            return with_missed_names(plain, hinted, places, normally_small)
        except Exception as error:
            reason = str(error) or "no answer in time"
            logging.getLogger(__name__).warning("Name check not used for this part: %s (%s)", reason,
                                                type(error).__name__)
            return plain

    def plain_text(self, piece):
        stream = self.model.create_stream()
        stream.accept_waveform(RATE, np.pad(piece, (1600, 3200)))
        self.model.decode_stream(stream)
        return stream.result.text.strip()

