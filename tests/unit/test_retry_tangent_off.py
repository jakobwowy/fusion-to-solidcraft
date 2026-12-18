# SPDX-License-Identifier: Apache-2.0
"""18 Dec: a fillet SolidCraft refuses with tangent propagation is tried with the picked edges
alone (BeltTension Abrundung1)."""

import unittest

from f2s import pipeline as P


class TangentOff(unittest.TestCase):
    def test_retry_without_tangent_chain(self):
        calls = []

        def fake(cli, cmds):
            calls.append(cmds[-1]["params"].get("tangent_chain"))
            if cmds[-1]["params"].get("tangent_chain") is False:
                return [{"name": "Body1"}], None
            return None, "error: with it off, tangent_chain: false, only the picked edges are blended"

        old, old_drop = P.lockstep, P._drop_smooth_edge
        P.lockstep, P._drop_smooth_edge = fake, lambda *a: None
        try:
            cmds = [{"command": "solid.fillet", "params": {"radius": "1 mm", "edges": [[0, 0, 0]]}}]
            rec = {}
            built, err = P._retry_edges(None, cmds, 0, None, fake(None, cmds)[1], rec)
        finally:
            P.lockstep, P._drop_smooth_edge = old, old_drop
        self.assertIsNone(err)
        self.assertIs(cmds[0]["params"]["tangent_chain"], False)
        self.assertTrue(rec["tangent_chain_off"])


if __name__ == "__main__":
    unittest.main()
