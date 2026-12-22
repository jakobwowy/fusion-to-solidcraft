# SPDX-License-Identifier: Apache-2.0
"""The SolidCraft engine: one-off CLI calls and the long-lived session."""

import json
import os
import subprocess
import threading

from f2s import config
from f2s.config import QUIET_COMMANDS, READ_ONLY
from f2s.state import lockstep_checkpoints, lockstep_sessions, lockstep_stats, lockstep_timeline


def _cli_json(cli, args, cmds):
    """Run the CLI on a script. -> (parsed JSON, None) or (None, error), kept in the disk cache"""
    from f2s.verify import cache

    got = cache.call(
        "cli",
        cli,
        {"args": list(args), "commands": cmds},
        lambda: list(_cli_json_engine(cli, args, cmds)),
        keep=lambda v: cache.keepable(v[1])
        and not (v[1] or "").startswith(("TimeoutExpired", "OSError", "FileNotFound")),
    )
    return got[0], got[1]


def _cli_json_engine(cli, args, cmds):
    import tempfile

    fd, tmp = tempfile.mkstemp(suffix=".json")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump({"commands": cmds}, fh)
        p = subprocess.run(
            [cli, args[0], tmp] + list(args[1:]),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=config.LOCKSTEP_TIMEOUT_S,
            cwd=os.path.dirname(cli) or None,
        )
        txt = (p.stdout or "").strip()
        if not txt[:1] in ("{", "["):
            err = (p.stderr or p.stdout or "no output").strip().splitlines()
            return None, (err[0] if err else "no output")[:300]
        return json.loads(txt), None
    except subprocess.TimeoutExpired:
        return None, "timeout"
    except Exception as e:
        return None, f"{type(e).__name__}: {e}"
    finally:
        try:
            os.remove(tmp)
        except OSError:
            pass


def _prefix_key(cmds, n):
    import hashlib

    return hashlib.sha1(json.dumps(cmds[:n], sort_keys=True).encode("utf-8")).hexdigest()


class Checkpoints:
    """15 Dec: saved states of one translation thread's session, as SolidCraft design files.

    A .sc file holds SolidCraft's geometry cache: opening one, or building a few commands on it
    with `eval --in`, takes about a second where building the script from nothing took a minute
    (TopPlate: 1 s against 55 s). Kept: the last CHECKPOINTS_KEEP states, each with the number of
    commands it stands for and a hash of those commands, so a state is only used for a script
    that really begins with them.
    """

    def __init__(self):
        import tempfile

        self.dir = tempfile.mkdtemp(prefix="f2s-cp-")
        self.items = []  # [(n, key, path)], oldest first

    def find(self, cmds, at_most=None):
        """The saved state with the most of these commands. -> (n, path) or None"""
        top = len(cmds) if at_most is None else min(at_most, len(cmds))
        for n, key, path in sorted(self.items, reverse=True):
            if n <= top and os.path.isfile(path) and key == _prefix_key(cmds, n):
                return n, path
        return None

    def path_for(self, cmds, n):
        """Where the state after cmds[:n] is (or would be) kept. -> (path, known)"""
        key = _prefix_key(cmds, n)
        for m, k, path in self.items:
            if m == n and k == key and os.path.isfile(path):
                return path, True
        return os.path.join(self.dir, f"{n}-{key[:16]}.sc"), False

    def add(self, cmds, n, path):
        key = _prefix_key(cmds, n)
        self.items = [it for it in self.items if it[2] != path] + [(n, key, path)]
        while len(self.items) > max(1, config.CHECKPOINTS_KEEP):
            _n, _k, old = self.items.pop(0)
            try:
                os.remove(old)
            except OSError:
                pass

    def close(self):
        import shutil

        shutil.rmtree(self.dir, ignore_errors=True)
        self.items = []


def checkpoints():
    tid = threading.get_ident()
    cp = lockstep_checkpoints.get(tid)
    if cp is None:
        cp = lockstep_checkpoints[tid] = Checkpoints()
    return cp


def drop_checkpoints():
    cp = lockstep_checkpoints.pop(threading.get_ident(), None)
    if cp:
        cp.close()


def _renumber(err, shift):
    """An error of a script run on a saved state, with the step counted in the whole script."""
    import re

    if not shift or not isinstance(err, str):
        return err
    return re.sub(r"\bstep (\d+)", lambda m: f"step {int(m.group(1)) + shift}", err, count=1)


def eval_from(cli, cmds, n, path):
    """Build cmds[n:] on the saved state of cmds[:n] and measure. -> (eval result, None) or (None, error)"""
    res, err = _cli_json_engine(cli, ["eval", "--in", path], cmds[n:])
    if err:
        return None, _renumber(err, n)
    if not isinstance(res, dict):
        return None, "no output"
    return res, None


def _run_error(res, err):
    """`run --results` reports a failing step as {results, error: {step, command, error}}."""
    if not err and isinstance(res, dict) and res.get("error"):
        e = res["error"]
        if isinstance(e, dict):
            return "error: step {} ({}): {}".format(e.get("step"), e.get("command"), e.get("error"))
        return str(e)
    return err


class PrefixRunner:
    """15 Dec: many builds of one script that share its beginning (attach_faces tries each
    sketch on a face: X-Belt-Tensioner spent 200 of 326 s building the whole script for each
    try). The state after the shared beginning is saved once, each saved state built on the one
    before it, and every try builds only what follows.

    run(args, cmds, i) answers as _cli_json(cli, args, cmds) would, except that the results of
    `run --results` are those of cmds[i:] only. Kept in the disk cache by the whole script.
    """

    def __init__(self, cli):
        self.cli = cli
        self.cps = Checkpoints()

    def state(self, cmds, i):
        """The saved state of cmds[:i], built on the nearest one before it. -> path or None"""
        path, known = self.cps.path_for(cmds, i)
        if known:
            return path
        best = self.cps.find(cmds, at_most=i)
        k, args = 0, ["run"]
        if best:
            k = best[0]
            args += ["--in", best[1]]
        res, err = _cli_json_engine(self.cli, args + ["--save", path, "--results"], cmds[k:i])
        if _run_error(res, err) or not os.path.isfile(path):
            return None
        self.cps.add(cmds, i, path)
        return path

    def run(self, args, cmds, i):
        from f2s.verify import cache

        def compute():
            p = self.state(cmds, i) if i > 0 else None
            if p is None:
                res, err = _cli_json_engine(self.cli, args, cmds)
                if not err and args[0] == "run" and isinstance(res, list):
                    res = res[i:]
                return [res, err]
            res, err = _cli_json_engine(self.cli, [args[0], "--in", p] + list(args[1:]), cmds[i:])
            return [res, _renumber(err, i)]

        got = cache.call(
            "cli-from",
            self.cli,
            {"args": list(args), "commands": cmds, "from": i},
            compute,
            keep=lambda v: cache.keepable(v[1])
            and not (v[1] or "").startswith(("TimeoutExpired", "OSError", "FileNotFound")),
        )
        return got[0], got[1]

    def close(self):
        self.cps.close()


class Session:
    """Crosslink 2026-11-16 (evening): one open SolidCraft design per translation thread.

    `solidcraft-cli eval` builds the whole script from nothing at every check and measures every
    body: 47 s for an assembly of 2,400 bodies, 35 s even when only the changed bodies are
    measured, at each of 55 steps. SolidCraft's headless session (`solidcraft-cli mcp
    --headless`) keeps the design open instead: a check applies only the commands that are new,
    takes back with undo the ones the script no longer has, and measures the bodies the engine
    says those commands created or changed. A step then costs milliseconds.

    What is kept: the commands applied, the design's fingerprint after each (timeline, body and
    sketch names), how many undo steps each took, and the last measurement of every body. If
    undo does not lead back to the recorded fingerprint, the session starts a new design and
    applies the script again. The finished script is still built from nothing by `run --save`
    and measured in full by `verify`, so the session only speeds up the steps in between.
    """

    def __init__(self, cli):
        self.cli = cli
        self.proc = subprocess.Popen(
            [cli, "mcp", "--headless", "--allow-any-path"],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            cwd=os.path.dirname(cli) or None,
        )
        self.buf, self.rid = b"", 0
        # Windows' select() takes sockets only: on a pipe it fails with "OSError: [WinError 10093]
        # Either the application has not called WSAStartup", so every check fell back to `eval`.
        # There a thread reads the pipe into a queue and rpc() waits on the queue instead.
        self.chunks = None
        if os.name == "nt":
            import queue

            self.chunks = queue.Queue()
            threading.Thread(target=self._pump, daemon=True).start()
        self.rpc(
            "initialize",
            {
                "protocolVersion": "2024-11-05",
                "capabilities": {},
                "clientInfo": {"name": "crosslink-translator", "version": "1"},
            },
        )
        self.proc.stdin.write(
            json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}).encode() + b"\n"
        )
        self.proc.stdin.flush()
        self.fresh()

    def fresh(self):
        self.applied, self.undos, self.touched = [], [], []
        self.cache, self.stale, self.all_stale = {}, set(), False
        self.fps = [None]
        self.fps[0] = self.fingerprint()[0]

    def save(self):
        """Keep the design as it stands as a checkpoint. -> its path, or None"""
        n = len(self.applied)
        cps = checkpoints()
        path, known = cps.path_for(self.applied, n)
        if known:
            return path
        _r, err = self.call("save", {"path": path})
        if err or not os.path.isfile(path):
            return None
        cps.add(self.applied, n, path)
        st = lockstep_stats.setdefault(threading.get_ident(), {})
        st["checkpoints_saved"] = st.get("checkpoints_saved", 0) + 1
        return path

    def restore(self, cmds, n, path):
        """Open the saved state of cmds[:n] in place of the design. -> True, or False"""
        _r, err = self.call("open", {"path": path})
        if err:
            return False
        self.fresh()
        fp = self.fps[0]
        # what came before the opened state cannot be undone: a later step back below n opens
        # a checkpoint again or starts over
        self.applied = list(cmds[:n])
        self.undos, self.touched = [None] * n, [None] * n
        self.fps = [None] * n + [fp]
        self.all_stale = True
        st = lockstep_stats.setdefault(threading.get_ident(), {})
        st["checkpoints_opened"] = st.get("checkpoints_opened", 0) + 1
        return True

    def start_over(self, cmds):
        """The design goes back to the best checkpoint for cmds, or to nothing."""
        best = checkpoints().find(cmds)
        if best and self.restore(cmds, *best):
            return
        _r, err = self.call("new_design", {})
        if err:
            raise RuntimeError("new_design: " + err)
        self.fresh()

    def close(self):
        try:
            self.proc.kill()
            self.proc.wait(timeout=10)
        except Exception:
            pass

    def _pump(self):
        """Windows only: move the session's output into self.chunks; b"" when it ends."""
        fd = self.proc.stdout.fileno()
        while True:
            try:
                chunk = os.read(fd, 1 << 20)
            except OSError:
                chunk = b""
            self.chunks.put(chunk)
            if not chunk:
                return

    def _read(self, fd, left):
        """The next output of the session, waiting at most `left` seconds. -> bytes (b"" at its end)"""
        if self.chunks is not None:
            import queue

            try:
                return self.chunks.get(timeout=left)
            except queue.Empty:
                raise TimeoutError("timeout")
        import select

        if not select.select([fd], [], [], left)[0]:
            raise TimeoutError("timeout")
        return os.read(fd, 1 << 20)

    def rpc(self, method, params, timeout=None):
        import time

        timeout = timeout or config.LOCKSTEP_TIMEOUT_S  # read at call time: --verify-timeout changes it
        self.rid += 1
        self.proc.stdin.write(
            json.dumps({"jsonrpc": "2.0", "id": self.rid, "method": method, "params": params}).encode("utf-8")
            + b"\n"
        )
        self.proc.stdin.flush()
        end, fd = time.time() + timeout, self.proc.stdout.fileno()
        while True:
            while b"\n" in self.buf:
                line, self.buf = self.buf.split(b"\n", 1)
                if not line.strip():
                    continue
                msg = json.loads(line.decode("utf-8"))
                if msg.get("id") == self.rid:
                    return msg
            left = end - time.time()
            if left <= 0:
                raise TimeoutError("timeout")
            chunk = self._read(fd, left)
            if not chunk:
                raise RuntimeError("the SolidCraft session ended")
            self.buf += chunk

    def call(self, tool, args):
        """-> (result, None) or (None, the engine's error text)"""
        msg = self.rpc("tools/call", {"name": tool, "arguments": args})
        if "error" in msg:
            return None, str((msg["error"] or {}).get("message"))
        res = msg.get("result") or {}
        text = "".join(c.get("text") or "" for c in res.get("content") or [])
        if res.get("isError"):
            return None, text
        try:
            return json.loads(text), None
        except ValueError:
            return {"text": text}, None

    def ex(self, command, params=None):
        return self.call("execute", {"command": command, "params": params or {}})

    def fingerprint(self):
        doc, err = self.ex("document.inspect", {"bodies": "names", "timeline": "summary"})
        if err:
            raise RuntimeError("document.inspect: " + err)
        fp = (
            tuple((t.get("id"), t.get("name")) for t in doc.get("timeline") or []),
            tuple(doc.get("bodies") or []),
            # with each sketch's curve count: an undo that takes back a curve shows (22 Dec)
            tuple(
                (sk.get("name"), sk.get("curves")) if isinstance(sk, dict) else sk
                for sk in doc.get("sketches") or []
            ),
            doc.get("active_sketch")
            if not isinstance(doc.get("active_sketch"), dict)
            else doc["active_sketch"].get("name"),
            len(doc.get("params") or []),
        )
        return fp, doc.get("undo") or 0

    def touch(self, i):
        t = self.touched[i]
        if t is None:
            self.all_stale = True
        else:
            self.stale |= t

    def back_to(self, k):
        """Undo down to the first k commands. -> True, or False when undo did not get there"""
        steps = 0
        for i in range(len(self.applied) - 1, k - 1, -1):
            if self.undos[i] is None:
                return False
            steps += self.undos[i]
            self.touch(i)
        for _ in range(steps):
            _r, err = self.call("undo", {})
            if err:
                return False
        if self.fingerprint()[0] != self.fps[k]:
            return False
        del self.applied[k:], self.undos[k:], self.touched[k:], self.fps[k + 1 :]
        return True

    def apply(self, c):
        """One more command. -> None or the error, worded as the CLI words a script's"""
        name = c.get("command") or ""
        before = self.fingerprint()
        res, err = self.ex(name, c.get("params") or {})
        if err:
            now = self.fingerprint()
            if now[0] != before[0]:
                if now[1] == before[1] and _only_sketch_closed(before[0], now[0]):
                    # 22 Dec, SolidCraft 0.69.1: a refused feature command (solid.hole with
                    # from_position on a face) still finishes the open sketch, and that is no undo
                    # step: undo took back the sketch's last curve instead (InductiveProbeHalter
                    # lost the line that splits Skizze2 in two). Open the sketch again.
                    _r, uerr = self.ex("sketch.edit", {"sketch": before[0][3]})
                elif now[1] == before[1]:
                    raise RuntimeError("a refused command changed the design without an undo step")
                else:
                    # 15 Dec: take it back once; only if that fails is the design lost
                    _r, uerr = self.call("undo", {})
                if uerr or self.fingerprint()[0] != before[0]:
                    raise RuntimeError("a refused command left something behind")
            return f"error: step {len(self.applied) + 1} ({name}): {err}"
        after = self.fingerprint()
        if name.startswith(READ_ONLY):
            n, t = 0, set()
        else:
            n = after[1] - before[1]
            if n < 1:
                # the undo history is full (it holds 200 steps) or the count did not move
                n = 1 if after[1] >= 200 else (0 if after[0] == before[0] else None)
            res = res if isinstance(res, dict) else {}
            if name == "body.rename":
                t = {(c.get("params") or {}).get("body"), (c.get("params") or {}).get("name")}
            elif any(k in res for k in ("created_bodies", "changed_bodies", "removed_bodies")):
                t = (
                    set(res.get("created_bodies") or [])
                    | set(res.get("changed_bodies") or [])
                    | set(res.get("removed_bodies") or [])
                )
            elif name.startswith(QUIET_COMMANDS):
                t = set()
            else:
                t = None  # not known what it changed: measure everything
        self.applied.append(c)
        self.undos.append(n)
        self.touched.append(t)
        self.fps.append(after[0])
        self.touch(len(self.applied) - 1)
        return None

    def build(self, cmds):
        """Bring the open design to this script and measure. -> (bodies, timeline, None) or (None, None, error)"""
        k = 0
        while k < len(self.applied) and k < len(cmds) and self.applied[k] == cmds[k]:
            k += 1
        if k < len(self.applied) and not self.back_to(k):
            self.start_over(cmds)
        elif not self.applied and len(cmds) > 1:
            best = checkpoints().find(cmds)
            if best:
                self.restore(cmds, *best)  # a new session: open the last state instead of replaying
        for c in cmds[len(self.applied) :]:
            err = self.apply(c)
            if err:
                return None, None, err
        got, err = self.ex("inspect.measure", {"names_only": True})
        if err:
            raise RuntimeError("inspect.measure: " + err)
        world = got.get("bodies") or []
        names = [b.get("name") for b in world]
        if len(set(names)) != len(names):
            raise RuntimeError("two bodies of one name")
        if self.all_stale:
            self.cache = {}
        need = [
            b["name"]
            for b in world
            if b["name"] not in self.cache or b["name"] in self.stale or b.get("definition") in self.stale
        ]
        for i in range(0, len(need), 400):
            got, err = self.ex("inspect.measure", {"bodies": need[i : i + 400]})
            if err:
                raise RuntimeError("inspect.measure: " + err)
            for b in got.get("bodies") or []:
                self.cache[b.get("name")] = b
        if any(nm not in self.cache for nm in names):
            raise RuntimeError("a body was not measured")
        self.cache = {nm: self.cache[nm] for nm in names}
        self.stale, self.all_stale = set(), False
        doc, err = self.ex("document.inspect", {"bodies": False})
        if err:
            raise RuntimeError("document.inspect: " + err)
        st = lockstep_stats.setdefault(threading.get_ident(), {})
        st["session"] = st.get("session", 0) + 1
        st["measured"] = st.get("measured", 0) + len(need)
        return [self.cache[nm] for nm in names], doc.get("timeline") or [], None


def _only_sketch_closed(before, now):
    """True when two fingerprints differ only in that a sketch was open before and none is now."""
    return before[3] is not None and now[3] is None and before[:3] == now[:3] and before[4:] == now[4:]


def _second_opinion(cli, s, cmds, st):
    """15 Dec: the session refused a command. A new engine process builds the rest of the
    script on the session's saved state (the commands before the refused one), so the step is
    judged by an engine that did not go through the session's history, and the script is not
    built again from nothing (TopControlBox: 31 refusals, each a full build of up to 900
    commands with Fusion's state files, most of a 42-minute run).
    -> (bodies, None), (None, error), or None (no checkpoint: the full build decides)
    """
    j = len(s.applied)
    path = s.save()
    if path is None:
        return None
    cps = checkpoints()
    nxt, _known = cps.path_for(cmds, len(cmds))
    res, err = _cli_json_engine(cli, ["run", "--in", path, "--save", nxt, "--results"], cmds[j:])
    err = _run_error(res, err)
    if err:
        st["refusal_confirmed"] = st.get("refusal_confirmed", 0) + 1
        return None, _renumber(err, j)
    st["refusal_overruled"] = st.get("refusal_overruled", 0) + 1
    if not os.path.isfile(nxt):
        return None
    cps.add(cmds, len(cmds), nxt)
    # the session goes on from the state the other engine built
    if not s.restore(cmds, len(cmds), nxt):
        end_session()
        return None
    bodies, tl, err = s.build(cmds)
    if err:
        return None
    lockstep_timeline[threading.get_ident()] = tl
    return [b for b in bodies if b.get("measured_by") != "mesh"], None


def end_session():
    s = lockstep_sessions.pop(threading.get_ident(), None)
    if s:
        s.close()


def _lockstep_session(cli, cmds):
    """-> (bodies, None), or None when the session could not do it or refused (a fresh build decides)"""
    tid = threading.get_ident()
    try:
        s = lockstep_sessions.get(tid)
        if s is None:
            s = lockstep_sessions[tid] = Session(cli)
        bodies, tl, err = s.build(cmds)
        if err:
            # 15 Dec: SolidCraft 0.64's session refuses some steps a fresh build makes
            # (AbsaugungKugelVentil Fase5: after a refused fillet and the STEP import that
            # replaced it, the session found the body failing the kernel's check; a fresh eval
            # builds the chamfer, 0.0014 % from Fusion's volume). The session's word on a
            # failure is therefore not final: a second engine decides.
            st = lockstep_stats.setdefault(tid, {})
            st["session_refused"] = st.get("session_refused", 0) + 1
            if config.FULL_ON_REFUSAL:
                return None
            return _second_opinion(cli, s, cmds, st)
        lockstep_timeline[tid] = tl
        return [b for b in bodies if b.get("measured_by") != "mesh"], None
    except Exception as e:
        end_session()
        st = lockstep_stats.setdefault(tid, {})
        st["session_failed"] = st.get("session_failed", 0) + 1
        st["session_error"] = f"{type(e).__name__}: {e}"[:200]
        return None
