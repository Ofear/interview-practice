"""Judge from the voice if a speaker finished the sentence (Smart Turn v3, local, CPU).

A pause alone cannot tell "I am done" from "I am looking for the next word". The model hears the
last 8 seconds of the answer and gives the chance that the turn is complete.
"""
import os
import threading

import numpy as np

from robin.models import model_dir

RATE = 16000
SECONDS = 8
MODEL_FILE = "smart-turn-v3/smart-turn-v3.2-cpu.onnx"


def last_seconds(samples):
    """The last 8 seconds, with silence added in front when the audio is shorter."""
    size = SECONDS * RATE
    samples = samples[-size:]
    return np.pad(samples, (size - len(samples), 0))


def features(samples):
    from faster_whisper.feature_extractor import FeatureExtractor
    samples = (samples - samples.mean()) / np.sqrt(samples.var() + 1e-7)
    mel = FeatureExtractor(feature_size=80, chunk_length=SECONDS)(samples, padding=0)
    return mel[:, :SECONDS * 100][np.newaxis].astype(np.float32)


class TurnEnd:
    def __init__(self, path=None):
        self.path = path or model_dir() / os.getenv("INTERVIEW_TURN_MODEL", MODEL_FILE)
        self.session = None
        self.lock = threading.Lock()

    def ready(self):
        return self.path.is_file()

    def load(self):
        if self.session is None:
            import onnxruntime
            options = onnxruntime.SessionOptions()
            options.inter_op_num_threads = 1
            options.intra_op_num_threads = 2
            self.session = onnxruntime.InferenceSession(str(self.path), sess_options=options,
                                                        providers=["CPUExecutionProvider"])

    def chance_complete(self, pcm):
        samples = np.frombuffer(pcm, dtype="<i2").astype(np.float32) / 32768
        if not samples.any():
            return 0.0
        with self.lock:
            self.load()
            result = self.session.run(None, {"input_features": features(last_seconds(samples))})
        return float(np.asarray(result[0]).reshape(-1)[0])
