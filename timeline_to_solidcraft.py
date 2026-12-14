#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Translate a Fusion timeline (from ExtractTimeline.py) into a SolidCraft command script.

This is the part that makes a migrated part *editable* rather than a frozen solid. A STEP import
gives you geometry; this gives you the recipe -- parameters, sketches, and features that still
rebuild when you change a dimension.

    python timeline_to_solidcraft.py part.timeline.json -o part.json
    python timeline_to_solidcraft.py ~/cad/fusion-timeline --all      translate a whole tree
    python timeline_to_solidcraft.py part.timeline.json --verify      build it and report measures

Every step is either translated or recorded as untranslated with a reason. Nothing is dropped
quietly: a half-migrated part that claims to be whole is worse than one that admits the gap.
"""

import os
import sys

# The f2s package sits next to this file; put it on the path also under `python -I`.
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from f2s.cli import main, utf8_output  # noqa: E402
from f2s.config import (  # noqa: E402,F401  (build_library and the golden tests import these)
    DEFAULT_CLI,
    find_cli,
)

if __name__ == "__main__":
    utf8_output()
    sys.exit(main())
