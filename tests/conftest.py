"""Shared test setup. Runs before any app module is imported.

Every test session gets its own temporary DATA_DIR and SQLite file, so tests never touch
./data and never depend on a local .env.
"""

from __future__ import annotations

import os
import tempfile

_tmp = tempfile.mkdtemp(prefix="inspect_chain_test_")
os.environ["APP_ENV"] = "test"
os.environ["DATA_DIR"] = _tmp
os.environ["DATABASE_URL"] = ""
os.environ["JWT_SECRET"] = "test-secret"
os.environ.setdefault("VISION_BACKBONE", "tiny-random")  # no weight download in tests
os.environ.setdefault("REPORT_PDF", "false")  # no browser per report build; PDF tests switch it on
for _area in ("VISION", "TRUST", "RULES", "REPORT", "AGENTS"):
    os.environ.setdefault(f"USE_STUBS_{_area}", "true")
