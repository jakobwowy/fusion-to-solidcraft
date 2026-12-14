# SPDX-License-Identifier: Apache-2.0
import os
import tempfile
import time
import unittest

from f2s.verify import cache


class EngineCache(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.old = os.environ.get("F2S_CACHE")
        os.environ["F2S_CACHE"] = self.dir
        self.runs = 0

    def tearDown(self):
        if self.old is None:
            os.environ.pop("F2S_CACHE", None)
        else:
            os.environ["F2S_CACHE"] = self.old

    def compute(self, value=None):
        def f():
            self.runs += 1
            return value if value is not None else {"bodies": [], "err": None}

        return f

    def test_second_call_comes_from_the_cache(self):
        cmds = [{"command": "solid.box", "params": {"x": 1}}]
        a = cache.call("lockstep", "cli", cmds, self.compute())
        b = cache.call("lockstep", "cli", cmds, self.compute())
        self.assertEqual(a, b)
        self.assertEqual(self.runs, 1)

    def test_key_follows_commands(self):
        a = cache.key("lockstep", "cli", [{"command": "solid.box", "params": {"x": 1}}])
        b = cache.key("lockstep", "cli", [{"command": "solid.box", "params": {"x": 2}}])
        self.assertNotEqual(a, b)

    def test_key_follows_file_content_not_path(self):
        p = os.path.join(self.dir, "state.step")
        with open(p, "w") as fh:
            fh.write("one")
        link = os.path.join(self.dir, "elsewhere.step")
        os.symlink(p, link)
        a = cache.key("lockstep", "cli", [{"command": "file.insert_step", "params": {"path": p}}])
        b = cache.key("lockstep", "cli", [{"command": "file.insert_step", "params": {"path": link}}])
        self.assertEqual(a, b)
        with open(p, "w") as fh:
            fh.write("two, longer")
        c = cache.key("lockstep", "cli", [{"command": "file.insert_step", "params": {"path": p}}])
        self.assertNotEqual(a, c)

    def test_hit_charges_the_engine_time_it_once_took(self):
        def slow():
            time.sleep(0.05)
            return {"ok": True}

        cache.call("verify", "cli", {"x": 1}, slow)
        t0 = cache.clock()
        cache.call("verify", "cli", {"x": 1}, slow)
        self.assertGreaterEqual(cache.clock() - t0, 0.04)

    def test_timeout_not_kept(self):
        v = {"bodies": None, "err": "timeout"}
        keep = lambda v: v["bodies"] is not None or cache.keepable(v["err"])  # noqa: E731
        cache.call("lockstep", "cli", [], self.compute(v), keep=keep)
        cache.call("lockstep", "cli", [], self.compute(v), keep=keep)
        self.assertEqual(self.runs, 2)

    def test_off(self):
        os.environ["F2S_CACHE"] = "0"
        cache.call("lockstep", "cli", [], self.compute())
        cache.call("lockstep", "cli", [], self.compute())
        self.assertEqual(self.runs, 2)


if __name__ == "__main__":
    unittest.main()
