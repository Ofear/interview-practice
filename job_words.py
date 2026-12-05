"""Check possible job terms against the recording before showing the editable draft."""
import logging
import ctypes
from functools import lru_cache
import os
import re
import shutil
import subprocess
import threading
from difflib import SequenceMatcher
from pathlib import Path

from setup_voice import CHECK_MODEL_NAME, model_dir

TERMS = ["FDE", "API", "SQL", "Python", "TypeScript", "Kubernetes", "LLM", "RAG", "CRM", "CI/CD", "JavaScript",
         "PostgreSQL", "Docker", "Terraform", "Kafka", "AWS", "Azure", "React", "Node.js", "OAuth",
         "GraphQL", "database", "queue", "server", "algorithm", "software", "C++", "C#", ".NET",
         "Java", "Linux", "Rust", "Go", "billing", "ledger", "accrual", "reconciliation", "EBITDA", "IFRS"]


def terms_for(job):
    material = job["role"] + " " + job["details"]
    names = [term for term in TERMS if re.search(r"(?<!\w)" + re.escape(term) + r"(?!\w)", material,
                                                  0 if term == "Go" else re.I)]
    for word in re.findall(r"(?<!\w)[A-Za-z][A-Za-z0-9.+#/-]{1,30}", material):
        word = word.rstrip("./-")
        if re.fullmatch(r"[A-Z]{2,8}\d*|[A-Za-z]+[a-z][A-Z][a-zA-Z0-9]*", word):
            names.append(word)
    seen = set()
    unique = []
    for name in names:
        if name.casefold() not in seen:
            seen.add(name.casefold())
            unique.append(name)
    return unique[:16]


def clean_words(words):
    if not isinstance(words, list) or len(words) > 16:
        raise ValueError("Invalid job words")
    for word in words:
        if not isinstance(word, str) or not re.fullmatch(r"[\w.+#/ -]{1,40}", word) or not word.strip():
            raise ValueError("Invalid job word")
    return tuple(dict.fromkeys(word.strip() for word in words))


def normalized(token):
    return token.casefold().strip(' ,"!?;:“”()').rstrip(".")


@lru_cache(maxsize=256)
def pronunciation(word):
    tool = shutil.which("espeak-ng") or shutil.which("espeak")
    if not tool:
        return ""
    try:
        return subprocess.check_output([tool,"-q","--ipa","-v","en-us","--",word],
                                       timeout=.3, stderr=subprocess.DEVNULL, text=True).strip()
    except (OSError, subprocess.SubprocessError):
        return ""


def isolated_term(text, other, terms, draft):
    word, check = normalized(text), normalized(other)
    if not word or len(word.split()) != 1 or has_negation([word,check]):
        return text
    names = {normalized(t):t for t in terms}
    if word in names or word == "sequel" and check == "sql":
        return text
    readings = (word, normalized(draft))
    if word != normalized(draft) and check in names and any(
            w[:1] == check[:1] and SequenceMatcher(None,w,check).ratio() >= .5 for w in readings):
        return names[check]
    if word == check and re.fullmatch("[a-z]",word):
        sound = pronunciation(word)
        matches = [t for t in terms if sound and sound == pronunciation(t)]
        if len(matches) == 1:
            return matches[0]
    return text


def job_spans(words, names):
    spans = []
    for name in names:
        tokens = name.split()
        for i in range(len(words)-len(tokens)+1):
            if words[i:i+len(tokens)] == tokens:
                spans.append((i, i+len(tokens)))
    return spans


def touches_name(spans, left, right):
    return any(left < stop and right > start for start, stop in spans)


def merge_terms(draft, reading, terms, neutral_read=None):
    old = draft.split()
    new = reading.split()
    names = {normalized(word): word for word in terms}
    left, right = [normalized(w) for w in old], [normalized(w) for w in new]
    known = job_spans(left, names)
    hinted = job_spans(right, names)
    edits = SequenceMatcher(None, left, right, autojunk=False).get_opcodes()
    neutral = None
    result = []
    repaired_names = set()
    for tag, i, j, a, b in edits:
        term = names.get(" ".join(right[a:b]))
        whole = term
        if tag == "replace" and not term:
            for start, stop in hinted:
                if start <= a < b <= stop:
                    whole = names[" ".join(right[start:stop])]
                    spelling = whole.split()
                    term = " ".join(spelling[a-start:b-start])
                    break
        if tag == "equal":
            result.extend(old[i:j])
        elif touches_name(known, i, j):
            result.extend(old[i:j])
        elif tag == "replace" and term and j - i <= b - a + 1:
            # "Sequel" is a real word as well as a common way to say SQL.
            existing = set(left[i:j]).intersection(names)
            if (existing - set(right[a:b]) or has_negation(left[i:j]) != has_negation(right[a:b])
                    or (left[i:j] == ["sequel"] and normalized(term) == "sql")):
                result.extend(old[i:j])
            else:
                result.append(term)
                if whole and " " in whole:
                    repaired_names.add(whole)
        elif (neutral_read and tag == "replace" and j == i + 1 and b == a + 1
              and i > 0 and j < len(left) and a > 0 and b < len(right)
              and left[i-1] == right[a-1] and left[j] == right[b]):
            # Two readings of the sound must agree on the word and its two neighbours.
            if neutral is None:
                neutral = neutral_read()
            phrase = right[a-1:b+1]
            supported = any(neutral[n:n+3] == phrase for n in range(len(neutral)-2))
            protected = left[i] in names or has_negation(left[i:j]) != has_negation(right[a:b])
            result.append(right[a] if supported and not protected else old[i])
        else:
            result.extend(old[i:j])
    text = " ".join(result)
    for name in repaired_names:
        text = re.sub(r"(?<!\w)" + re.escape(name) + r"(?!\w)", lambda _: name, text, flags=re.I)
    return text


def has_negation(words):
    return any(word in ("no", "not", "never", "without", "cannot") or word.endswith(("n't", "n’t")) for word in words)


def clear_reading(draft, parts, terms):
    """Restore words and punctuation only from a clear independent reading of this audio."""
    spoken = [word for part in parts for word in (part.words or [])]
    if not spoken or not draft.strip():
        return None
    old = [normalized(w) for w in draft.split()]
    new = [normalized(w.word) for w in spoken]
    names = {normalized(term) for term in terms}
    old_names, new_names = job_spans(old, names), job_spans(new, names)
    alignment = SequenceMatcher(None, old, new, autojunk=False)
    if alignment.ratio() < .64:
        return None
    result = []
    restored = False
    kept_draft = False
    for change, left, right, start, end in alignment.get_opcodes():
        if change == "equal":
            result.extend(w.word.strip() for w in spoken[start:end])
            continue
        protected = (touches_name(old_names, left, right)
                     or has_negation(old[left:right]) != has_negation(new[start:end])
                     or old[left:right] == ["sequel"] and new[start:end] == ["sql"]
                     or touches_name(new_names, start, end))
        if protected or change == "delete" or any(w.probability < .75 for w in spoken[start:end]):
            kept_draft = True
            result.extend(draft.split()[left:right])
        else:
            restored = True
            result.extend(w.word.strip() for w in spoken[start:end])
    if kept_draft:
        return " ".join(result) if restored else None
    return " ".join(part.text.strip() for part in parts).strip()


def fluent_reading(draft, parts, terms):
    """Use clear acoustic phrases even when the fast live captions lost several words."""
    if not parts or any(p.avg_logprob < -.80 or p.no_speech_prob > .5 for p in parts):
        return None
    words = [w for part in parts for w in (part.words or [])]
    if not words:
        return None
    text = " ".join(p.text.strip() for p in parts)
    old = [normalized(w) for w in draft.split()]
    new = [normalized(w.word) for w in words]
    names = {normalized(t) for t in terms}
    old_names, new_names = job_spans(old, names), job_spans(new, names)
    def negative_phrases(tokens):
        return [tokens[max(0,i-2):i+4] for i,token in enumerate(tokens) if has_negation([token])]
    if negative_phrases(old) != negative_phrases(new):
        # The same "not" can attach to a different action even if its count is unchanged.
        return None
    for change, left, right, a, b in SequenceMatcher(None,old,new,autojunk=False).get_opcodes():
        if change != "equal" and (touches_name(old_names,left,right) or touches_name(new_names,a,b)):
            return clear_reading(draft,parts,terms)
    if "sequel" in old and "sql" in new:
        return clear_reading(draft,parts,terms)
    return text


def check_uncertain_words(parts, text, alternative, terms, interval=None):
    """Check close sounds. Articles need two readings; names and negation are protected."""
    words = [w for part in parts for w in part.words or ()]
    shown = text.split()
    heard = [normalized(w) for w in shown]
    timing = [normalized(w.word) for w in words]
    word_map = {}
    for tag, left, right, a, b in SequenceMatcher(None, heard, timing, autojunk=False).get_opcodes():
        if right-left == b-a:
            word_map.update(zip(range(left,right), words[a:b]))
    alt = [normalized(w) for w in alternative.split()]
    names = job_spans(heard, {normalized(t) for t in terms})
    first, last = 0, len(heard)
    if interval is not None:
        begin, finish = interval
        included = [i for i,w in word_map.items() if begin <= (w.start+w.end)/2 <= finish]
        if not included:
            return text
        first, last = min(included), max(included)+1
    for tag, left, right, start, end in SequenceMatcher(None, heard[first:last], alt, autojunk=False).get_opcodes():
        left += first
        right += first
        if tag != "replace" or right-left != end-start or left == first or right == last:
            continue
        for i, other in zip(range(left,right), alt[start:end]):
            old = heard[i]
            if i not in word_map or touches_name(names,i,i+1) or has_negation([old,other]):
                continue
            probability = word_map[i].probability
            neighbour = word_map.get(i-1)
            if old in {"a","an","the"} and other in {"a","an","the"} and normalized(word_map[i].word) == other:
                shown[i] = re.sub(re.escape(old), other, shown[i], count=1, flags=re.I)
                continue
            weak_start = neighbour and normalized(neighbour.word) in {"a","an","the"} and neighbour.probability < .65
            similar = ((probability < .85 or weak_start and probability < .95)
                       and min(len(old),len(other)) >= 3 and old[:2] == other[:2]
                       and SequenceMatcher(None, old, other).ratio() >= .55)
            if not similar or old in {"a", "an", "the"}:
                continue
            shown[i] = re.sub(re.escape(old), lambda _: other, shown[i], count=1, flags=re.I)
    return " ".join(shown)


class JobWordReader:
    def __init__(self, directory=None):
        self.clear_speech = os.getenv("INTERVIEW_CLEAR_SPEECH", "1") != "0"
        self.directory = Path(directory) if directory else model_dir() / "job-whisper-small-en"
        legacy = model_dir() / "job-whisper"
        if directory is None and not self.ready() and all((legacy / name).is_file() for name in self.files):
            self.directory = legacy
        large = model_dir() / "job-whisper-distil-en"
        self.fluent = (directory is None and self.clear_speech
                       and os.getenv("INTERVIEW_FLUENT_SPEECH", "1") != "0"
                       and os.getenv("INTERVIEW_SPEECH_DEVICE") != "cpu"
                       and all((large / name).is_file() for name in self.fluent_files))
        self.fallback_directory = self.directory
        if self.fluent:
            self.directory = large
        self.warmed = False
        self.word_check = None
        self.check_dir = model_dir() / CHECK_MODEL_NAME
        self.check_enabled = (self.fluent and os.getenv("INTERVIEW_WORD_RECHECK", "1") != "0"
                              and all((self.check_dir / name).is_file() for name in
                                      ("encoder.int8.onnx", "decoder.int8.onnx", "joiner.int8.onnx", "tokens.txt")))
        self.lock = threading.Lock()
        self.model = None
        self.try_gpu = os.getenv("INTERVIEW_SPEECH_DEVICE", "auto") != "cpu"

    files = ("config.json", "model.bin", "tokenizer.json", "vocabulary.txt")

    fluent_files = ("config.json", "model.bin", "tokenizer.json", "vocabulary.json", "preprocessor_config.json")

    def ready(self):
        files = self.fluent_files if getattr(self, "fluent", False) else self.files
        return all((self.directory / name).is_file() for name in files)

    def load_model(self):
        if self.model is None:
            from faster_whisper import WhisperModel
            if self.try_gpu:
                try:
                    import ctranslate2
                    if ctranslate2.get_cuda_device_count():
                        for library in ("libcublas.so.12", "libcudnn.so.9"):
                            ctypes.CDLL(library)
                        self.model = WhisperModel(str(self.directory), device="cuda", compute_type="int8_float16",
                                                  local_files_only=True)
                        return
                except (OSError, RuntimeError, ValueError):
                    pass
            if self.fluent:
                self.fluent = False
                self.check_enabled = False
                self.word_check = None
                self.directory = self.fallback_directory
            self.model = WhisperModel(str(self.directory), device="cpu", compute_type="int8", cpu_threads=4,
                                      local_files_only=True)

    def load_check(self):
        if self.check_enabled and self.word_check is None:
            try:
                from sherpa_onnx import OfflineRecognizer
                paths = {k: str(self.check_dir / (k + ".int8.onnx")) for k in ("encoder","decoder","joiner")}
                self.word_check = OfflineRecognizer.from_transducer(**paths, tokens=str(self.check_dir/"tokens.txt"),
                    num_threads=3, feature_dim=128, model_type="nemo_transducer")
            except (ImportError, OSError, RuntimeError, ValueError):
                self.check_enabled = False

    def recheck(self, samples, parts, text, terms, draft):
        words = [w for part in parts for w in part.words or ()]
        if not self.check_enabled:
            return text
        uncertain = [w for w in words if w.probability < .75]
        single = bool(terms and len(text.split()) == 1 and len(samples) <= 3*16000
                      and normalized(text) not in {normalized(t) for t in terms})
        if not uncertain and not single:
            return text
        self.load_check()
        if not self.word_check:
            return text
        try:
            stream = self.word_check.create_stream()
            import numpy as np
            start, stop = 0, len(samples)
            if len(samples) > 14*16000:
                focus = min(uncertain, key=lambda w:w.probability)
                start = max(0, int((focus.start-1.4)*16000))
                stop = min(len(samples), int((focus.end+1.6)*16000))
            clip = samples[start:stop]
            audio = clip if single else np.pad(clip, (1600,3200))
            stream.accept_waveform(16000, audio)
            self.word_check.decode_stream(stream)
            if single:
                return isolated_term(text,stream.result.text,terms,draft)
            return check_uncertain_words(parts,text,stream.result.text,terms,(start/16000,stop/16000))
        except (ValueError, OSError, RuntimeError):
            return text

    def warm(self):
        with self.lock:
            self.load_model()
            self.load_check()
            if self.fluent and not self.warmed:
                import numpy as np
                silence = np.zeros(8000, dtype=np.float32)
                parts, _ = self.model.transcribe(silence, language="en", beam_size=1, temperature=0)
                list(parts)
                if self.word_check:
                    stream = self.word_check.create_stream()
                    stream.accept_waveform(16000, silence)
                    self.word_check.decode_stream(stream)
                self.warmed = True

    def read(self, pcm, draft, terms):
        if not self.ready() or (not self.fluent and (not draft.strip() or not terms)):
            return draft
        try:
            import numpy as np
            with self.lock:
                self.load_model()
                samples = np.frombuffer(pcm, dtype="<i2").astype(np.float32) / 32768
                def transcribe(hints, align_words=False):
                    parts, _ = self.model.transcribe(samples, language="en", beam_size=3, temperature=0,
                        hotwords=hints, without_timestamps=not align_words, word_timestamps=align_words,
                        condition_on_previous_text=False)
                    return [p for p in parts if p.avg_logprob > -1 and p.no_speech_prob < 0.65]

                neutral = transcribe(None, align_words=True) if self.clear_speech else []
                if self.clear_speech:
                    clear = (fluent_reading if self.fluent else clear_reading)(draft, neutral, terms)
                    if not draft.strip() and clear:
                        confident = [w for part in neutral for w in part.words if w.probability >= .85]
                        if not confident or not samples.size or np.max(np.abs(samples)) < .008:
                            return draft
                if not terms:
                    return self.recheck(samples, neutral, clear, terms, draft) if self.fluent and clear else (clear or draft)
                reading = " ".join(p.text.strip() for p in transcribe(", ".join(terms) + "."))
                def clear_words():
                    words = [w for part in (neutral or transcribe(None, align_words=True)) for w in part.words]
                    supported = []
                    for i, word in enumerate(words):
                        neighbours = min(words[i-1].probability, words[i+1].probability) if 0 < i < len(words)-1 else 0
                        clear = (word.probability >= .90 or word.probability >= .75 and neighbours >= .90
                                 or word.probability >= .60 and neighbours >= .95)
                        supported.append(normalized(word.word) if clear else None)
                    return supported

                checked = merge_terms(clear if self.clear_speech and clear else draft, reading, terms, clear_words)
                if self.fluent and neutral and len(samples) <= 3*16000:
                    unhinted = " ".join(part.text.strip() for part in neutral)
                    if (normalized(unhinted) == normalized(draft) and normalized(checked) != normalized(draft)
                            and normalized(checked) in {normalized(t) for t in terms}):
                        checked = unhinted
                return self.recheck(samples, neutral, checked, terms, draft) if self.fluent and neutral else checked
        except (ImportError, OSError, ValueError, RuntimeError) as exc:
            if isinstance(exc, RuntimeError):
                with self.lock:
                    if self.try_gpu and getattr(getattr(self.model, "model", None), "device", "") == "cuda":
                        self.try_gpu = False
                        self.model = None
                        retry = True
                    else:
                        retry = False
                if retry:
                    return self.read(pcm, draft, terms)
            logging.getLogger(__name__).warning("Job word check unavailable (%s)", type(exc).__name__)
            return draft
