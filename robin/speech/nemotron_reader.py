"""Live words while the user speaks, from NVIDIA's streaming Nemotron speech model (sherpa-onnx on the CPU)."""
import json
import os
import threading

import numpy as np

from robin.models import LIVE_MODEL_NAME as FOLDER, model_dir

RATE = 16000
FILES = ("encoder.int8.onnx", "decoder.int8.onnx", "joiner.int8.onnx", "tokens.txt")


class StreamingWords:
    """One recording. It has the same calls as a Vosk decoder, so LiveWords can use either one."""

    def __init__(self, model):
        self.model = model
        self.stream = model.create_stream()
        # A word that starts at the first sample can be lost. A short silence first keeps it.
        self.stream.accept_waveform(RATE, np.zeros(RATE // 2, dtype=np.float32))

    def AcceptWaveform(self, pcm):
        self.stream.accept_waveform(RATE, np.frombuffer(pcm, dtype="<i2").astype(np.float32) / 32768)
        self.decode()
        return False  # The partial result always holds all words so far.

    def PartialResult(self):
        return json.dumps({"partial": self.words()})

    def FinalResult(self):
        self.stream.accept_waveform(RATE, np.zeros(RATE // 2, dtype=np.float32))
        self.stream.input_finished()
        self.decode()
        return json.dumps({"text": self.words()})

    def decode(self):
        while self.model.is_ready(self.stream):
            self.model.decode_stream(self.stream)

    def words(self):
        return self.model.get_result(self.stream).strip()


class LiveReader:
    """Makes a new streaming decoder for each recording."""

    def __init__(self):
        self.model = None
        self.lock = threading.Lock()

    def ready(self):
        directory = model_dir() / FOLDER
        return os.getenv("INTERVIEW_LIVE_READER", "streaming") != "vosk" and all(
            (directory / name).is_file() for name in FILES)

    def new_decoder(self):
        with self.lock:
            if self.model is None:
                from sherpa_onnx import OnlineRecognizer
                directory = model_dir() / FOLDER
                parts = {part: str(directory / f"{part}.int8.onnx") for part in ("encoder", "decoder", "joiner")}
                self.model = OnlineRecognizer.from_transducer(
                    tokens=str(directory / "tokens.txt"), **parts, num_threads=2, feature_dim=128,
                    model_type="nemo_transducer")
        return StreamingWords(self.model)
