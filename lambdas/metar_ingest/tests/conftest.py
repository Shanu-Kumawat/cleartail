from __future__ import annotations

import sys
from pathlib import Path

TESTS_DIR = Path(__file__).resolve().parent
METAR_INGEST_DIR = TESTS_DIR.parent
REPO_ROOT = METAR_INGEST_DIR.parents[1]
ENGINE_SRC = REPO_ROOT / "engine" / "src"

for path in (METAR_INGEST_DIR, ENGINE_SRC):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))
