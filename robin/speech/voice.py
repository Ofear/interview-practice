"""Hear and speak on this computer. Audio is never written to disk."""
import io
import json
import logging
import os
import re
import threading
import wave

from robin.interview.coaching import FOCUS
from robin.models import model_dir
from robin.speech.kokoro_voice import RATE as KOKORO_RATE, KokoroVoice, PhonemeAlignment, as_pcm, available as kokoro_available
from robin.speech.mouth_cues import add_mouth_cues, first_sound_alignment
from robin.speech.nemotron_reader import LiveReader

KOKORO_VOLUME = .82


def load_voice():
    import onnx
    import onnxruntime
    from piper import PiperVoice
    from piper.config import PiperConfig
    from piper.patch_voice_with_alignment import add_alignment_output

    path = model_dir() / "voice.onnx"
    model = onnx.load(str(path))
    add_alignment_output(model)
    settings = onnxruntime.SessionOptions()
    # Keep CPU time for the mic and the face while Piper makes the first sound.
    settings.intra_op_num_threads = 4
    settings.inter_op_num_threads = 1
    settings.add_session_config_entry("session.intra_op.allow_spinning", "0")
    session = onnxruntime.InferenceSession(model.SerializeToString(), settings, providers=["CPUExecutionProvider"])
    config = PiperConfig.from_dict(json.loads(path.with_suffix(".onnx.json").read_text()))
    return PiperVoice(session=session, config=config)


class Speech:
    def __init__(self):
        self.input_lock = threading.Lock()
        self.input_warm_lock = threading.Lock()
        self.output_lock = threading.Lock()
        self.output_warm_lock = threading.Lock()
        self.model = None
        self.voice = None
        self.kokoro = None
        self.live_reader = LiveReader()
        self.prepared_audio = {}

    def warm_input(self, reader=None, greeting=None):
        readers = [item for item in (reader, greeting) if item is not None and item.ready()]
        input_ready = self.model is not None or self.live_reader.model is not None
        if input_ready and all(item.model is not None for item in readers):
            return
        if not self.input_warm_lock.acquire(blocking=False):
            return

        def load():
            try:
                if self.model is None and self.live_reader.model is None and "speech input" not in self.missing_files():
                    self.new_decoder()
                for item in readers:
                    item.warm()
            except Exception as error:
                logging.getLogger(__name__).warning("Could not prepare speech input (%s)", type(error).__name__)
            finally:
                self.input_warm_lock.release()

        # Let native speech libraries finish loading before the interpreter exits.
        threading.Thread(target=load, name="prepare-speech-input", daemon=False).start()

    def warm_output(self):
        """Load Kokoro before Robin's first line, so that line does not wait for it."""
        if not uses_kokoro() or self.kokoro is not None or not self.output_warm_lock.acquire(blocking=False):
            return

        def load():
            try:
                with self.output_lock:
                    if self.kokoro is None:
                        voice = KokoroVoice(kokoro_voice_name())
                        list(voice.sentences("Okay."))
                        self.kokoro = voice
            except Exception as error:
                logging.getLogger(__name__).warning("Could not prepare Robin's voice (%s)", type(error).__name__)
            finally:
                self.output_warm_lock.release()

        # Like warm_input: let the native voice library finish loading before the interpreter exits.
        try:
            threading.Thread(target=load, name="prepare-robin-voice", daemon=False).start()
        except RuntimeError:
            self.output_warm_lock.release()
            raise

    def missing_files(self):
        root = model_dir()
        missing = []
        if not (root / "vosk-model-small-en-us-0.15/am/final.mdl").is_file() and not self.live_reader.ready():
            missing.append("speech input")
        if not all((root / name).is_file() for name in ("voice.onnx", "voice.onnx.json")):
            missing.append("Robin’s voice")
        return missing

    def new_decoder(self):
        if self.live_reader.ready():
            return self.live_reader.new_decoder()
        from vosk import KaldiRecognizer, Model, SetLogLevel
        with self.input_lock:
            if self.model is None:
                SetLogLevel(-1)
                self.model = Model(str(model_dir() / "vosk-model-small-en-us-0.15"))
            return KaldiRecognizer(self.model, 16000)

    def hear(self, pcm):
        decoder = self.new_decoder()
        parts = []
        for offset in range(0, len(pcm), 8000):
            if decoder.AcceptWaveform(pcm[offset:offset + 8000]):
                parts.append(json.loads(decoder.Result())["text"])
        parts.append(json.loads(decoder.FinalResult())["text"])
        return " ".join(filter(None, parts))

    def speak(self, text, voice=None):
        from piper import SynthesisConfig
        from piper.voice import PhonemeAlignment
        with self.output_lock:
            if (text, voice) in self.prepared_audio:
                return self.prepared_audio[text, voice]
            if uses_kokoro(voice):
                result = self.kokoro_audio(text, voice)
                if any(text == follow for follow, _ in FOCUS.values()):
                    self.prepared_audio[text, voice] = result
                return result
            if self.voice is None:
                self.voice = load_voice()
            audio = io.BytesIO()
            rate = self.voice.config.sample_rate
            sounds = []
            with wave.open(audio, "wb") as target:
                target.setparams((1, 2, rate, 0, "NONE", ""))
                spoken = re.sub(r"\bAPI\b", "A-P-I", text).replace(" · ", ", ")
                for index, sentence in enumerate(self.voice.synthesize(spoken, SynthesisConfig(volume=.82), include_alignments=True)):
                    if index:
                        pause = round(rate * .14)
                        target.writeframes(bytes(pause * 2))
                        sounds.append(PhonemeAlignment(" ", (), pause))
                    pcm = sentence.audio_int16_bytes
                    target.writeframes(pcm)
                    sounds.extend(first_sound_alignment(pcm, sentence.phoneme_alignments or []))
            result = add_mouth_cues(audio.getvalue(), sounds, rate)
            if any(text == follow for follow, _ in FOCUS.values()):
                self.prepared_audio[text, voice] = result
            return result

    def kokoro_audio(self, text, voice=None):
        if self.kokoro is None:
            self.kokoro = KokoroVoice(kokoro_voice_name())
        audio = io.BytesIO()
        sounds = []
        with wave.open(audio, "wb") as target:
            target.setparams((1, 2, KOKORO_RATE, 0, "NONE", ""))
            spoken = re.sub(r"\bAPI\b", "A-P-I", text).replace(" · ", ", ")
            for index, (samples, timings) in enumerate(self.kokoro.sentences(spoken, voice)):
                if index:
                    pause = round(KOKORO_RATE * .14)
                    target.writeframes(bytes(pause * 2))
                    sounds.append(PhonemeAlignment(" ", (), pause))
                pcm = as_pcm(samples, KOKORO_VOLUME)
                target.writeframes(pcm)
                sounds.extend(first_sound_alignment(pcm, timings))
        return add_mouth_cues(audio.getvalue(), sounds, KOKORO_RATE)


def kokoro_voice_name():
    return os.getenv("INTERVIEW_KOKORO_VOICE", "af_heart")


def uses_kokoro(voice=None):
    return os.getenv("INTERVIEW_VOICE", "kokoro") == "kokoro" and kokoro_available(voice or kokoro_voice_name())
