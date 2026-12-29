"""Asks the camera reader where you look. It runs only after you switch it on, and no picture is saved."""
import json
import logging
import os
import shutil
import subprocess
import threading
from contextlib import contextmanager
from pathlib import Path

LARGEST_PICTURE = 120_000
IDLE_SECONDS = 300
LONGEST_READ = 15  # Seconds to load the reader, and for each picture.
READER = Path(__file__).parents[2] / "face" / "look_reader.py"


def data_folder():
    return Path(os.getenv("XDG_DATA_HOME", Path.home() / ".local/share")) / "avatar-interview"


def reader_files():
    folder = data_folder() / "ampixa"
    return (Path(os.getenv("INTERVIEW_LOOK_PYTHON", folder / "venv/bin/python")),
            Path(os.getenv("INTERVIEW_LOOK_MODEL", folder / "weights/common/face_landmarker.task")))


def python_folders(python):
    """The reader's Python and the Python behind it. Never a folder that holds the user's own files, such as ~/.local."""
    folders = [python.parents[1]]
    while python.is_symlink():
        python = python.parent / os.readlink(python)
        folders.append(python.parents[1])
    return [str(folder) for folder in folders if not folder.is_relative_to("/usr") and not data_folder().is_relative_to(folder)]


def reader_command():
    """MediaPipe sends usage numbers to Google. In this box the reader has no network, cannot save a file, and sees only
    its own Python, the system libraries and the model file.

    One of its libraries needs a folder to write in. That folder is in memory and goes away with the reader."""
    python, model = reader_files()
    if not (python.parents[1] / "pyvenv.cfg").is_file():
        python = python.resolve()  # A link such as ~/.local/bin/python3 is not a Python folder.
    seen = [*python_folders(python), str(READER), str(model)]
    return [shutil.which("bwrap"), "--unshare-all", "--die-with-parent", "--new-session", "--clearenv",
            "--ro-bind", "/usr", "/usr", "--symlink", "usr/lib", "/lib", "--symlink", "usr/lib64", "/lib64",
            "--ro-bind-try", "/etc/ld.so.cache", "/etc/ld.so.cache", "--ro-bind", "/sys/devices/system/cpu", "/sys/devices/system/cpu", "--dev", "/dev", "--proc", "/proc",
            *[word for path in seen for word in ("--ro-bind", path, path)],
            "--tmpfs", "/tmp/reader", "--setenv", "MPLCONFIGDIR", "/tmp/reader", "--setenv", "HOME", "/tmp/reader",
            "--cap-drop", "ALL", "--", str(python), "-I", str(READER), str(model)]


class LookReader:
    def __init__(self):
        self.lock = threading.Lock()
        self.process = None
        self.idle_timer = None

    def ready(self):
        return bool(shutil.which("bwrap")) and READER.is_file() and all(path.is_file() for path in reader_files())

    def start(self):
        if self.process and self.process.poll() is None:
            return
        self.process = subprocess.Popen(reader_command(), stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        with self.time_limit():
            self.answer()

    @contextmanager
    def time_limit(self):
        """A stuck reader is stopped. Then answer() gets an empty line, and the next picture starts a new reader."""
        limit = threading.Timer(LONGEST_READ, self.process.kill)
        limit.start()
        try:
            yield
        finally:
            limit.cancel()

    def answer(self):
        line = self.process.stdout.readline()
        if not line:
            self.close()
            raise OSError("The camera reader stopped")
        return json.loads(line)

    def read(self, picture):
        with self.lock:
            self.start()
            self.close_later()
            with self.time_limit():
                self.process.stdin.write(len(picture).to_bytes(4, "big") + picture)
                self.process.stdin.flush()
                return self.answer()

    def close_later(self):
        if self.idle_timer:
            self.idle_timer.cancel()
        self.idle_timer = threading.Timer(IDLE_SECONDS, self.close_when_idle)
        self.idle_timer.daemon = True
        self.idle_timer.start()

    def close_when_idle(self):
        with self.lock:
            self.close()

    def close(self):
        process, self.process = self.process, None
        if process:
            process.kill()
            process.wait()
            process.stdin.close()
            process.stdout.close()


def look_answer(reader, picture):
    """The direction for one picture, or None when the reader does not work."""
    try:
        return reader.read(picture)
    except (OSError, ValueError) as error:
        logging.getLogger(__name__).warning("Camera reader unavailable (%s)", type(error).__name__)
        return None
