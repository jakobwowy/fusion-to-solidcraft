# SPDX-License-Identifier: Apache-2.0
"""A disk cache for what the SolidCraft engine answers.

Nearly all of a translation's time is spent in the engine: building the script so far after
each step, taking Fusion's states, attaching sketches to faces, the final build. For the same
commands, the same engine build and the same files those commands read, the engine gives the
same answer, so an answer is kept under a hash of exactly that and handed back the next time.
A change to the translator then costs engine time only for the designs and steps whose commands
it changed.

What goes into the key: GENERATION, the kind of call and its arguments, the commands with every path to an
existing file replaced by the hash of that file's content (a design tried from a folder of
links hits the answers of the corpus run), and the CLI binary (path, size, modification time).
What is never kept: timeouts, crashes of the session, anything that raised.

Engine time: every answer is kept with the seconds the engine took for it, and a hit charges
those seconds to the thread's engine clock (`clock()`) as a live call charges what it took. A
pass with a time budget (attaching sketches to faces) reads that clock instead of the wall
clock, so it decides the same with answers from the cache as it did when they were computed.

F2S_CACHE=0 (or --no-cache) turns the cache off; F2S_CACHE=<folder> puts it elsewhere than
~/.cache/f2s-engine. F2S_CACHE_TRACE=<file> writes every miss with its payload there.
"""

import hashlib
import json
import os
import shutil
import tempfile
import threading
import time

_lock = threading.Lock()
_local = threading.local()
_file_hashes = {}  # (path, size, mtime_ns) -> sha256 of the content
_cli_ids = {}  # cli path -> identity string
stats = {"hit": 0, "miss": 0, "stored": 0}

NOT_KEPT = ("timeout",)


def folder():
    v = os.environ.get("F2S_CACHE", "")
    if v == "0":
        return None
    return v or os.path.join(os.path.expanduser("~"), ".cache", "f2s-engine")


def disable():
    os.environ["F2S_CACHE"] = "0"


def clock():
    """Engine seconds this thread has spent so far, live or replayed from the cache."""
    return getattr(_local, "t", 0.0)


def _charge(seconds):
    _local.t = clock() + float(seconds or 0.0)


def keepable(err):
    return not (isinstance(err, str) and err.strip().lower() in NOT_KEPT)


def _cli_id(cli):
    got = _cli_ids.get(cli)
    if got is None:
        p = os.path.realpath(shutil.which(cli) or cli)
        try:
            st = os.stat(p)
            got = f"{p}|{st.st_size}|{st.st_mtime_ns}"
        except OSError:
            got = str(cli)
        _cli_ids[cli] = got
    return got


def _file_hash(path):
    try:
        st = os.stat(path)
    except OSError:
        return None
    k = (os.path.realpath(path), st.st_size, st.st_mtime_ns)
    h = _file_hashes.get(k)
    if h is None:
        d = hashlib.sha256()
        with open(path, "rb") as fh:
            for chunk in iter(lambda: fh.read(1 << 20), b""):
                d.update(chunk)
        h = _file_hashes[k] = d.hexdigest()
    return h


def _content_named(obj):
    """The payload with every string that names an existing file replaced by its content hash."""
    if isinstance(obj, dict):
        return {k: _content_named(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_content_named(v) for v in obj]
    if isinstance(obj, str) and ("/" in obj or os.sep in obj) and len(obj) < 1024 and os.path.isfile(obj):
        return "file:" + (_file_hash(obj) or "?")
    return obj


# Raise when a change to how the translator drives the engine makes it answer the same commands
# differently, so answers kept before it are not handed back. 22 Dec: the lockstep session undid
# the wrong step after a refusal under SolidCraft 0.69.1, and its answers stayed in the cache.
GENERATION = 2


def key(kind, cli, payload):
    """-> hex key, or None when the cache is off."""
    if folder() is None:
        return None
    body = json.dumps(
        [GENERATION, kind, _cli_id(cli), _content_named(payload)], sort_keys=True, separators=(",", ":")
    )
    return hashlib.sha256(body.encode("utf-8")).hexdigest()


def _path(k, ext=".json"):
    return os.path.join(folder() or "", k[:2], k + ext)


def _write(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(path), suffix=".tmp")
    with os.fdopen(fd, "wb") as fh:
        fh.write(data)
    os.replace(tmp, path)


def _load(k):
    try:
        with open(_path(k), encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return None


def call(kind, cli, payload, compute, keep=lambda _value: True, saves=None):
    """The engine's answer for this call: from the cache, or compute() and keep it.

    compute() -> a JSON-able value. keep(value) says whether it may be kept (not a timeout).
    saves: a file compute() writes (a saved design); it is kept with the answer and copied back
    on a hit. -> value
    """
    k = key(kind, cli, payload)
    if k is not None:
        hit = _load(k)
        if hit is not None and (not saves or not hit.get("saved") or _get_file(k, saves)):
            with _lock:
                stats["hit"] += 1
            _charge(hit.get("s"))
            return hit.get("v")
        with _lock:
            stats["miss"] += 1
        trace = os.environ.get("F2S_CACHE_TRACE")
        if trace:
            with _lock, open(trace, "a", encoding="utf-8") as fh:
                fh.write(json.dumps({"kind": kind, "payload": payload}, default=str)[:20000] + "\n")
    t0 = time.monotonic()
    value = compute()
    took = time.monotonic() - t0
    _charge(took)
    if k is not None and keep(value):
        try:
            saved = bool(saves and os.path.isfile(saves))
            if saves and saved:
                with open(saves, "rb") as fh:
                    _write(_path(k, ".blob"), fh.read())
            _write(_path(k), json.dumps({"v": value, "s": took, "saved": saved}).encode("utf-8"))
            with _lock:
                stats["stored"] += 1
        except (OSError, TypeError, ValueError):
            pass
    return value


def _get_file(k, dst):
    src = _path(k, ".blob")
    if not os.path.isfile(src):
        return False
    shutil.copyfile(src, dst)
    return True
