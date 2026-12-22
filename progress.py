"""Real steps of a long question build, so the page can show what Robin does while the person waits."""
from contextlib import contextmanager
from contextvars import ContextVar
import threading
import time

_runs = {}
_lock = threading.Lock()
_current = ContextVar("progress_key", default=None)


@contextmanager
def tracking(key):
    """Record the steps of the work inside this block under key. Forget them at the end."""
    if not key:
        yield
        return
    with _lock:
        _runs[key] = {"started": time.monotonic(), "steps": []}
    token = _current.set(key)
    try:
        yield
    finally:
        _current.reset(token)
        with _lock:
            _runs.pop(key, None)


def step(text):
    key = _current.get()
    if key is None:
        return
    with _lock:
        if key in _runs:
            _runs[key]["steps"].append(text)


def snapshot(key):
    with _lock:
        run = _runs.get(key)
        if not run:
            return None
        return {"steps": list(run["steps"]), "seconds": round(time.monotonic() - run["started"])}
