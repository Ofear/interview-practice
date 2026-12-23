"""One-time setup for the offline English interview room on Linux x86-64."""
import fcntl
import hashlib
import os
import tarfile
import tempfile
from concurrent.futures import ThreadPoolExecutor
import zipfile
from pathlib import Path

import requests


def model_dir():
    default = Path(os.getenv("XDG_DATA_HOME", Path.home() / ".local/share")) / "avatar-interview" / "models"
    return Path(os.environ.get("INTERVIEW_MODELS", default))


PIPER = "https://huggingface.co/rhasspy/piper-voices/resolve/a2a2ad2739cb8a08e4fca97d6d08cd635d8333b7/en/en_US/ljspeech/medium/en_US-ljspeech-medium.onnx"
OLMO = "https://huggingface.co/bartowski/allenai_Olmo-3-7B-Instruct-GGUF/resolve/0d00999146ae9606a15cf049858a2ccf46fe0706/allenai_Olmo-3-7B-Instruct-Q4_K_M.gguf"

WORD_MODEL = "https://huggingface.co/Systran/faster-whisper-small.en/resolve/d1d751a5f8271d482d14ca55d9e2deeebbae577f/"
WORD_FILES = (
    ("config.json", "666a9605530ac1f61fa8177f3702b4dacec9966749e42610839fcc32661d5fae"),
    ("model.bin", "62b2a45b05ee59acb4a5341b33ee35e041395d378d418a18acfe4c9e768ee37a"),
    ("tokenizer.json", "929c5252409436dce1b38a75d1abbcb5e132d170d8e324e4e04ed915fa2d22df"),
    ("vocabulary.txt", "ff77588746d3a2595d32ab5b69ffd7b95ce2441ac57533cb66fc3eb575a115cf"),
)

FLUENT_MODEL = "https://huggingface.co/Systran/faster-distil-whisper-large-v3/resolve/c3058b475261292e64a0412df1d2681c06260fab/"
FLUENT_FILES = (
    ("config.json", "90c55f775cc4e0bb17293d0bf12f96557a486f20dea886fabd8e6075a3588b21"),
    ("model.bin", "b79368e19b6623813609431a6e5ee309a71506701ebc49fd7820e692dec7c5f5"),
    ("preprocessor_config.json", "7ccc62c6f2765af1f3b46c00c9b5894426835a05021c8b9c01eecb6dfb542711"),
    ("tokenizer.json", "6d8cbd7cd0d8d5815e478dac67b85a26bbe77c1f5e0c6d76d1ce2abc0e5f21ca"),
    ("vocabulary.json", "c69260f2ab26d659b7c398f9a2b2b48ed0df16c3b47d7326782fd9cba71690c1"),
)

CHECK_MODEL_NAME = "sherpa-onnx-nemo-parakeet-tdt-0.6b-v2-int8"
CHECK_URL = f"https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models/{CHECK_MODEL_NAME}.tar.bz2"
CHECK_SHA = "6fc4426b54aa549a0019b8a75b8dea59164e71790a37ac56a045ad57f915f714"
GREETING_MODEL = "sherpa-onnx-nemo-parakeet-tdt-0.6b-v3-int8"
GREETING_URL = f"https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models/{GREETING_MODEL}.tar.bz2"
GREETING_SHA = "a2bc508667e1016024d4a335627c1f3d866a0b9e70a2279fed299b18e756e3d1"

LIVE_MODEL_NAME = "sherpa-onnx-nemotron-speech-streaming-en-0.6b-560ms-int8-2026-04-25"
LIVE_URL = f"https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models/{LIVE_MODEL_NAME}.tar.bz2"
LIVE_SHA = "78e2b79fcf7271553a74402a76b771b09ea40117a39566a79f52235b23db6358"

KOKORO = "https://huggingface.co/onnx-community/Kokoro-82M-v1.0-ONNX/resolve/1939ad2a8e416c0acfeecc08a694d14ef25f2231/"
KOKORO_FILES = (
    ("model.onnx", "onnx/model.onnx", "8fbea51ea711f2af382e88c833d9e288c6dc82ce5e98421ea61c058ce21a34cb"),
    ("tokenizer.json", "tokenizer.json", "77a02c8e164413299b4b4c403b14f8e0e1c1b727db4d46a09d6327b861060a34"),
    ("voices/af_heart.bin", "voices/af_heart.bin", "d583ccff3cdca2f7fae535cb998ac07e9fcb90f09737b9a41fa2734ec44a8f0b"),
    ("voices/am_michael.bin", "voices/am_michael.bin", "1d1f21dd8da39c30705cd4c75d039d265e9bc4a2a93ed09bc9e1b1225eb95ba1"),
)

ASSETS = (
    ("voice.onnx", PIPER, "6f52a751e2349abe7a76735eb09dc1875298c77ea2342ffd2fef79ff81b87f22"),
    ("voice.onnx.json", PIPER + ".json", "141d612cc0a95ed7efc1ca936b845c2364967f2e9217c5dbfcf69fc4d6c65860"),
    ("vosk-model-small-en-us-0.15", "https://alphacephei.com/vosk/models/vosk-model-small-en-us-0.15.zip",
     "30f26242c4eb449f948e42cb302dd7a686cb29a3423a8367f99ff41780942498"),
    ("llama", "https://github.com/ggml-org/llama.cpp/releases/download/b12893/llama-b12893-bin-ubuntu-x64.tar.gz",
     "ec55865f74568770797eee6cf421b3856895f97a9a75b8c6b89ce78569155f76"),
    ("llama-vulkan", "https://github.com/ggml-org/llama.cpp/releases/download/b12893/llama-b12893-bin-ubuntu-vulkan-x64.tar.gz",
     "710bc36ffa46c861f5589535a2a986e70c4f36d4a884b0bd0112f90c2a6fda2c"),
    ("focus.gguf", "https://huggingface.co/HuggingFaceTB/SmolLM2-360M-Instruct-GGUF/resolve/"
     "593b5a2e04c8f3e4ee880263f93e0bd2901ad47f/smollm2-360m-instruct-q8_0.gguf",
     "48ab3034d0dd401fbc721eb1df3217902fee7dab9078992d66431f09b7750201"),
    ("spoken.gguf", "https://huggingface.co/Qwen/Qwen2.5-1.5B-Instruct-GGUF/resolve/"
     "91cad51170dc346986eccefdc2dd33a9da36ead9/qwen2.5-1.5b-instruct-q4_k_m.gguf",
     "6a1a2eb6d15622bf3c96857206351ba97e1af16c30d7a74ee38970e434e9407e"),
    ("olmo.gguf", OLMO, "f20a42d5d72d467c11aebd2de940389c4ad9511febf14957dbcfd3789bedf3bf"),
)
SPOKEN_QWEN = ("spoken-qwen3.5-2b.gguf", "https://huggingface.co/unsloth/Qwen3.5-2B-GGUF/resolve/"
               "f6d5376be1edb4d416d56da11e5397a961aca8ae/Qwen3.5-2B-Q4_K_M.gguf",
               "aaf42c8b7c3cab2bf3d69c355048d4a0ee9973d48f16c731c0520ee914699223")

VOICE_MODEL_FILE = "speaker-resnet34/model.onnx"
VOICE_MODEL = ("https://github.com/k2-fsa/sherpa-onnx/releases/download/speaker-recongition-models/"
               "wespeaker_en_voxceleb_resnet34_LM.onnx")
VOICE_MODEL_SHA = "ce2c5db3fb2c438f1d58de35577c951bc27ea0d41ef74968de4a480a1a59e39b"


def install_language_model(root, url, checksum):
    size = 4_471_601_792
    block = 32 * 1024 * 1024
    staging = root / ".olmo-download"
    staging.mkdir(exist_ok=True)
    partial = staging / "model.part"
    fd = os.open(partial, os.O_CREAT | os.O_RDWR, 0o600)
    try:
        os.posix_fallocate(fd, 0, size)

        def fetch(offset):
            marker = staging / str(offset)
            if marker.exists():
                return
            end = min(offset + block, size) - 1
            for attempt in range(3):
                try:
                    with requests.get(url + "?part=" + str(offset), headers={"Range": f"bytes={offset}-{end}"},
                                      stream=True, timeout=(12, 35)) as reply:
                        reply.raise_for_status()
                        if reply.headers.get("Content-Range") != f"bytes {offset}-{end}/{size}":
                            raise OSError("Model server returned the wrong part")
                        pos = offset
                        for chunk in reply.iter_content(1024 * 1024):
                            if pos + len(chunk) > end + 1 or os.pwrite(fd, chunk, pos) != len(chunk):
                                raise OSError("Unexpected model part length")
                            pos += len(chunk)
                        if pos != end + 1:
                            raise OSError("Incomplete model part")
                    marker.touch()
                    return
                except (requests.RequestException, OSError):
                    if attempt == 2:
                        raise

        with ThreadPoolExecutor(max_workers=6) as pool:
            list(pool.map(fetch, range(0, size, block)))
    finally:
        os.close(fd)
    with partial.open("rb") as file:
        if hashlib.file_digest(file, "sha256").hexdigest() != checksum:
            for marker in staging.glob("[0-9]*"):
                marker.unlink()
            raise ValueError("Language model failed its file check. Run setup again.")
    partial.rename(root / "olmo.gguf")
    for marker in staging.glob("[0-9]*"):
        marker.unlink()
    staging.rmdir()


def install(root, name, url, checksum):
    target = root / name
    if target.exists():
        return
    print(f"Setting up {name} ...", flush=True)
    if name == "olmo.gguf":
        return install_language_model(root, url, checksum)
    with tempfile.TemporaryDirectory(dir=root) as tmp:
        folder = Path(tmp)
        file = folder / "download"
        digest = hashlib.sha256()
        with requests.get(url, stream=True, timeout=(12, 90)) as response:
            response.raise_for_status()
            with file.open("wb") as out:
                for chunk in response.iter_content(1024 * 1024):
                    out.write(chunk)
                    digest.update(chunk)
        if digest.hexdigest() != checksum:
            raise ValueError(f"File check failed for {name}.")
        if url.endswith(".zip"):
            with zipfile.ZipFile(file) as archive:
                archive.extractall(folder)
            (folder / name).rename(target)
        elif url.endswith(".tar.bz2"):
            with tarfile.open(file) as archive:
                archive.extractall(folder, filter="data")
            (folder/name).rename(target)
        elif url.endswith(".tar.gz"):
            with tarfile.open(file) as archive:
                archive.extractall(folder, filter="data")
            next(folder.rglob("llama-server")).parent.rename(target)
        else:
            file.rename(target)


def install_readers(root):
    answers = os.getenv("INTERVIEW_ANSWER_READER", "1") != "0"
    recheck = (os.getenv("INTERVIEW_FLUENT_SPEECH", "1") != "0"
               and os.getenv("INTERVIEW_SPEECH_DEVICE") != "cpu"
               and os.getenv("INTERVIEW_WORD_RECHECK", "1") != "0")
    if answers or recheck:
        install(root, CHECK_MODEL_NAME, CHECK_URL, CHECK_SHA)
    if answers and os.getenv("INTERVIEW_GREETING_MODEL", GREETING_MODEL) == GREETING_MODEL:
        install(root, GREETING_MODEL, GREETING_URL, GREETING_SHA)
    if os.getenv("INTERVIEW_LIVE_READER", "streaming") != "vosk":
        install(root, LIVE_MODEL_NAME, LIVE_URL, LIVE_SHA)


def install_kokoro(root):
    folder = root / "kokoro-82m"
    (folder / "voices").mkdir(mode=0o700, parents=True, exist_ok=True)
    for name, path, checksum in KOKORO_FILES:
        install(folder, name, KOKORO + path, checksum)


if __name__ == "__main__":
    root = model_dir()
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    with (root / ".setup.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        for asset in ASSETS:
            install(root, *asset)
        words = root / "job-whisper-small-en"
        words.mkdir(mode=0o700, exist_ok=True)
        for name, checksum in WORD_FILES:
            install(words, name, WORD_MODEL + name, checksum)
        if os.getenv("INTERVIEW_FLUENT_SPEECH", "1") != "0" and os.getenv("INTERVIEW_SPEECH_DEVICE") != "cpu":
            fluent = root / "job-whisper-distil-en"
            fluent.mkdir(mode=0o700, exist_ok=True)
            for name, checksum in FLUENT_FILES:
                install(fluent, name, FLUENT_MODEL + name, checksum)
        install_readers(root)
        if os.getenv("INTERVIEW_VOICE", "kokoro") == "kokoro":
            install_kokoro(root)
        if (os.getenv("INTERVIEW_SPOKEN_FILE") or SPOKEN_QWEN[0]) == SPOKEN_QWEN[0]:
            install(root, *SPOKEN_QWEN)
        if os.getenv("INTERVIEW_YOUR_VOICE", "1") != "0":
            (root / VOICE_MODEL_FILE).parent.mkdir(mode=0o700, exist_ok=True)
            install(root, VOICE_MODEL_FILE, VOICE_MODEL, VOICE_MODEL_SHA)
    print(f"Local room models ready in {root}.")
