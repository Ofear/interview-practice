"""Where the model files are, and their names."""
import os
from pathlib import Path

CHECK_MODEL_NAME = "sherpa-onnx-nemo-parakeet-tdt-0.6b-v2-int8"
GREETING_MODEL = "sherpa-onnx-nemo-parakeet-tdt-0.6b-v3-int8"
LIVE_MODEL_NAME = "sherpa-onnx-nemotron-speech-streaming-en-0.6b-560ms-int8-2026-04-25"
VOICE_MODEL_FILE = "speaker-resnet34/model.onnx"


def model_dir():
    default = Path(os.getenv("XDG_DATA_HOME", Path.home() / ".local/share")) / "avatar-interview" / "models"
    return Path(os.environ.get("INTERVIEW_MODELS", default))
