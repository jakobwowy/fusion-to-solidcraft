# SPDX-License-Identifier: Apache-2.0
"""Checkpoints: saved states found only for scripts that begin with their commands."""

import os
import unittest

from f2s import config
from f2s.verify.session import Checkpoints, _renumber, _run_error


def _cmd(i):
    return {"command": "solid.box", "params": {"name": f"b{i}", "length": i + 1}}


class CheckpointsTest(unittest.TestCase):
    def setUp(self):
        self.cps = Checkpoints()
        self.cmds = [_cmd(i) for i in range(10)]

    def tearDown(self):
        self.cps.close()

    def _save(self, cmds, n):
        path, known = self.cps.path_for(cmds, n)
        self.assertFalse(known)
        with open(path, "w") as fh:
            fh.write("x")
        self.cps.add(cmds, n, path)
        return path

    def test_longest_matching_prefix(self):
        self._save(self.cmds, 3)
        p6 = self._save(self.cmds, 6)
        self.assertEqual(self.cps.find(self.cmds), (6, p6))
        self.assertEqual(self.cps.find(self.cmds, at_most=5)[0], 3)

    def test_changed_beginning_is_not_used(self):
        self._save(self.cmds, 6)
        other = list(self.cmds)
        other[2] = _cmd(99)
        self.assertIsNone(self.cps.find(other))

    def test_known_path_and_eviction(self):
        old = config.CHECKPOINTS_KEEP
        config.CHECKPOINTS_KEEP = 2
        try:
            first = self._save(self.cmds, 1)
            self._save(self.cmds, 2)
            self.assertTrue(self.cps.path_for(self.cmds, 2)[1])
            self._save(self.cmds, 3)
            self.assertFalse(os.path.exists(first))
            self.assertEqual(len(self.cps.items), 2)
        finally:
            config.CHECKPOINTS_KEEP = old


class ErrorsTest(unittest.TestCase):
    def test_renumber(self):
        self.assertEqual(_renumber("error: step 2 (solid.fillet): no", 40), "error: step 42 (solid.fillet): no")
        self.assertEqual(_renumber("timeout", 40), "timeout")

    def test_run_error(self):
        res = {"error": {"step": 1, "command": "solid.fillet", "error": "no edge"}, "results": []}
        self.assertEqual(_run_error(res, None), "error: step 1 (solid.fillet): no edge")
        self.assertIsNone(_run_error([{"bodies": []}], None))


if __name__ == "__main__":
    unittest.main()
