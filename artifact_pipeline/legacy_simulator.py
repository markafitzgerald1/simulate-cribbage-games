"""The legacy simulator, defined by the bytes that legacy_engine.py read.

This is a real module so that a pickled card can be read in another process. It
is not named for the original, so a simulator that something else imported in
the ordinary way is neither used nor replaced.
"""

import sys

from artifact_pipeline.legacy_engine import LEGACY_BYTES, LEGACY_SOURCE, run_source

# A reload would define a second Card, and the first could not be pickled.
if "Card" in globals():
    raise ImportError("Restart Python to run the legacy simulator again")

run_source(sys.modules[__name__], LEGACY_BYTES, LEGACY_SOURCE)
