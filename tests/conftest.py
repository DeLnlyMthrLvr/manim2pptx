"""Every test run gets its own helper folder: tests never touch ~/.manim2pptx (token, trust, caches)."""

import os
import tempfile

os.environ.setdefault("M2P_HOME", tempfile.mkdtemp(prefix="m2p-tests-"))
