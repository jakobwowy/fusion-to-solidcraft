# SPDX-License-Identifier: Apache-2.0
import unittest
from unittest import mock

from f2s.translate import bodies


class SplitByBody(unittest.TestCase):
    # KehrAbsaugung Teilen1: a strip split by the shelled housing it runs through
    def test_body_tool_becomes_tool_bodies(self):
        step = {"x": {"inputs": {
            "splitBodies": {"_": "list", "items": [{"_": "body", "body": {"name": "Körper7"}}]},
            "splittingTool": {"_": "body", "body": {"name": "Körper4"}},
        }}}
        out = []
        with mock.patch.object(bodies, "sc_body", side_effect=lambda n, ctx: {"Körper7": "Body2", "Körper4": "Body1"}[n]):
            res = bodies.emit_split(step, out, {})
        self.assertEqual(res["tool"], "body")
        self.assertEqual(out, [{"command": "solid.split_body", "params": {"body": "Body2", "tool_bodies": ["Body1"]}}])


if __name__ == "__main__":
    unittest.main()
