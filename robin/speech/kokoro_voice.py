"""Robin's Kokoro voice on the CPU, with the time of each sound for the mouth cues."""
import json
import os
import re

import numpy as np
from piper.voice import PhonemeAlignment

from robin.models import model_dir

FOLDER = "kokoro-82m"
RATE = 24000
SAMPLES_PER_STEP = 600  # Kokoro makes 25 ms of sound for each duration step.
STEP_OUTPUT = "/encoder/Clip_output_0"
MOST_TOKENS = 510
# Kokoro adds about 0.3 s of silence before a sentence and 0.5 s after it. People pause less when they speak.
SILENCE_BEFORE, SILENCE_AFTER = round(RATE * .04), round(RATE * .18)
QUIET_LEVEL = .004
# Kokoro learned its sounds from the misaki symbols. These rules follow misaki's espeak fallback
# (github.com/hexgrad/misaki, misaki/espeak.py, American English). Each row: espeak sounds -> misaki symbol,
# then the mouth shapes for the mouth cues (a sound like "aɪ" moves the mouth twice).
JOINED_SOUNDS = [
    ("aɪ", "I", ("a", "ɪ")), ("aʊ", "W", ("a", "ʊ")), ("eɪ", "A", ("e", "ɪ")), ("ɔɪ", "Y", ("ɔ", "ɪ")),
    ("oʊ", "O", ("o", "ʊ")), ("dʒ", "ʤ", ("dʒ",)), ("tʃ", "ʧ", ("tʃ",)),
]
SINGLE_SOUNDS = {"e": "A", "ɚ": "əɹ", "r": "ɹ", "x": "k", "ç": "k", "ɐ": "ə", "ɬ": "l", "ɾ": "T", "ʔ": "t",
                 "o": "ɔ", "ʲ": "", "ː": "", "̃": ""}


def kokoro_tokens(sounds):
    """espeak sounds -> list of (Kokoro symbol, sound for the mouth)."""
    text = "".join(sounds).replace("ɜːɹ", "ɜɹ").replace("ɜː", "ɜɹ")
    text = re.sub("(?<![aeɔ])ɪə", "iə", text)  # not inside "aɪə" ("client"), where ɪ belongs to aɪ
    text = re.sub("(?<!ʲ)əl(?![ˈˌ]?[aeiouɑɐæɛɪʊʌɔəɚɜɝ])", "ᵊl", text)  # "little", but not "real" (ʲəl)
    text = re.sub("(\\S)\u0329", "ᵊ\\1", text)  # a sound that is a syllable alone, like the "n" in "button"
    tokens, index = [], 0
    while index < len(text):
        pair = next((item for item in JOINED_SOUNDS if text.startswith(item[0], index)), None)
        if pair:
            tokens.append((pair[1], pair[2]))
            index += len(pair[0])
            continue
        sound = text[index]
        symbols = SINGLE_SOUNDS.get(sound, sound)
        if sound == "ʲ" and text[index + 1:index + 2] in ("o", "ə"):
            symbols = "j"
        for symbol in symbols:
            mouth = symbol if sound == "ɚ" else "ə" if sound == "ᵊ" else sound
            tokens.append((symbol, (mouth,)))
        index += 1
    return tokens


class KokoroVoice:
    def __init__(self, voice="af_heart", threads=max(4, min(8, (os.cpu_count() or 8) // 4))):
        import onnx
        import onnxruntime
        from piper.phonemize_espeak import EspeakPhonemizer

        root = model_dir() / FOLDER
        model = onnx.load(str(root / "model.onnx"))
        model.graph.output.append(onnx.helper.make_tensor_value_info(STEP_OUTPUT, onnx.TensorProto.FLOAT, None))
        settings = onnxruntime.SessionOptions()
        settings.intra_op_num_threads = threads
        settings.inter_op_num_threads = 1
        settings.add_session_config_entry("session.intra_op.allow_spinning", "0")
        self.session = onnxruntime.InferenceSession(model.SerializeToString(), settings,
                                                    providers=["CPUExecutionProvider"])
        self.vocab = json.loads((root / "tokenizer.json").read_text())["model"]["vocab"]
        self.styles = voice_styles(voice)
        self.other_styles = {}
        self.phonemizer = EspeakPhonemizer()

    def sentences(self, text, voice=None):
        """Each sentence as (audio samples as float, list of Sound). The model is the same for all voices."""
        if voice and voice not in self.other_styles:
            self.other_styles[voice] = voice_styles(voice)
        styles = self.other_styles[voice] if voice else self.styles
        for sounds in self.phonemizer.phonemize("en-us", text):
            tokens = [token for token in kokoro_tokens(sounds) if token[0] in self.vocab]
            for part in parts(tokens):
                if any(symbol.strip() for symbol, _ in part):
                    yield self.say(part, styles)

    def say(self, tokens, styles=None):
        ids = [0, *(self.vocab[symbol] for symbol, _ in tokens), 0]
        styles = self.styles if styles is None else styles
        style = styles[min(len(tokens), len(styles) - 1)]
        audio, steps = self.session.run(None, {"input_ids": np.array([ids], dtype=np.int64), "style": style,
                                               "speed": np.array([1.0], dtype=np.float32)})
        mouths = [("^",), *(mouth for _, mouth in tokens), ("$",)]
        timings = []
        for shapes, step in zip(mouths, steps.ravel()):
            samples = int(step) * SAMPLES_PER_STEP
            for index, shape in enumerate(shapes):
                part = samples // len(shapes) + (samples % len(shapes) if index == 0 else 0)
                timings.append(PhonemeAlignment(shape, (), part))
        return without_long_silence(audio.ravel(), timings)


def voice_styles(voice):
    return np.fromfile(model_dir() / FOLDER / "voices" / f"{voice}.bin", dtype=np.float32).reshape(-1, 1, 256)


def without_long_silence(audio, timings):
    """Cut the silence at both ends, and take the same time away from the mouth shapes there."""
    loud = np.flatnonzero(np.abs(audio) > QUIET_LEVEL)
    if not loud.size:
        return audio, timings
    start = max(0, int(loud[0]) - SILENCE_BEFORE)
    end = max(0, len(audio) - int(loud[-1]) - SILENCE_AFTER)
    timings = shorter(timings, start)
    timings = shorter(timings[::-1], end)[::-1]
    return audio[start:len(audio) - end], timings


def shorter(timings, samples):
    """Take this many samples away from the first mouth shapes."""
    result = []
    for timing in timings:
        cut = min(samples, timing.num_samples)
        samples -= cut
        result.append(PhonemeAlignment(timing.phoneme, (), timing.num_samples - cut))
    return result


def parts(tokens):
    """Kokoro takes at most MOST_TOKENS per call. Split a longer sentence at the last word break."""
    while len(tokens) > MOST_TOKENS:
        spaces = [index for index, (symbol, _) in enumerate(tokens[:MOST_TOKENS]) if symbol == " "]
        cut = spaces[-1] if spaces else MOST_TOKENS
        yield tokens[:cut]
        tokens = tokens[cut + 1 if spaces else cut:]
    yield tokens


def available(voice="af_heart"):
    root = model_dir() / FOLDER
    return all((root / name).is_file() for name in ("model.onnx", "tokenizer.json", f"voices/{voice}.bin"))


def as_pcm(audio, volume):
    return (np.clip(audio * volume, -1, 1) * 32767).astype("<i2").tobytes()
