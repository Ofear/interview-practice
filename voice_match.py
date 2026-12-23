"""Numbers that describe a voice (WeSpeaker ResNet34, local, CPU). Two pieces of one voice give similar numbers.

The page keeps the numbers only during a call. They are saved on this computer when the user asks for it.
"""
import json
import os
import threading

import numpy as np
from flask import Blueprint, abort, current_app, jsonify, request

from setup_voice import VOICE_MODEL_FILE, model_dir

RATE = 16000
SHORTEST, LONGEST = .3, 4
NUMBERS = 256


class VoiceMatch:
    def __init__(self, path=None):
        self.path = path or model_dir() / VOICE_MODEL_FILE
        self.model = None
        self.lock = threading.Lock()

    def ready(self):
        return self.path.is_file()

    def numbers(self, pcm):
        samples = np.frombuffer(pcm, dtype="<i2").astype(np.float32) / 32768
        with self.lock:
            if self.model is None:
                from sherpa_onnx import SpeakerEmbeddingExtractor, SpeakerEmbeddingExtractorConfig
                self.model = SpeakerEmbeddingExtractor(SpeakerEmbeddingExtractorConfig(model=str(self.path), num_threads=2))
            stream = self.model.create_stream()
            stream.accept_waveform(RATE, samples)
            stream.input_finished()
            values = np.array(self.model.compute(stream))
        return values / (np.linalg.norm(values) or 1)


def saved_voice(conn):
    row = conn.execute("SELECT value FROM local_settings WHERE name='your_voice'").fetchone()
    return json.loads(row[0]) if row else None


def is_voice(data):
    if not isinstance(data, dict) or not isinstance(data.get("numbers"), list) or len(data["numbers"]) != NUMBERS:
        return False
    values = [*data["numbers"], data.get("power")]
    if not all(type(value) in (int, float) and -1 <= value <= 1 for value in values):
        return False
    return data["power"] > 0 and .9 < sum(value * value for value in data["numbers"]) < 1.1


def voice_routes(app, db):
    bp = Blueprint("voice", __name__)
    match = VoiceMatch()

    def is_on():
        return app.config["YOUR_VOICE"] and match.ready()

    app.jinja_env.globals.update(knows_voices=is_on, your_voice=lambda: saved_voice(db()))

    @bp.before_request
    def enabled():
        # A saved voice can always be deleted.
        if not is_on() and request.endpoint != "voice.forget":
            abort(404)

    @bp.post("/voice/numbers")
    def numbers():
        pcm = request.get_data()
        if request.mimetype != "application/octet-stream":
            abort(415)
        if len(pcm) % 2 or not SHORTEST <= len(pcm) / 2 / RATE <= LONGEST:
            abort(400)
        try:
            return jsonify(numbers=[round(float(value), 4) for value in match.numbers(pcm)])
        except Exception as error:
            current_app.logger.warning("Voice check unavailable (%s)", type(error).__name__)
            return jsonify(error="Voice check unavailable"), 503

    @bp.post("/voice/keep")
    def keep():
        data = request.get_json()
        if not is_voice(data):
            abort(400)
        value = json.dumps({"numbers": data["numbers"], "power": data["power"]})
        with db():
            db().execute("INSERT OR REPLACE INTO local_settings VALUES ('your_voice', ?)", (value,))
        return "", 204

    @bp.post("/voice/forget")
    def forget():
        with db():
            db().execute("DELETE FROM local_settings WHERE name='your_voice'")
        return "", 204

    return bp
