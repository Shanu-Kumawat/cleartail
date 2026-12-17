#!/usr/bin/env python3
"""Build ARM64 (Python 3.12) Lambda Layer for cleartail_engine + shared deps.

Owner: Person 2 (AWS CDK, Step Functions & Observability)
Unblocks Person 1 (`metar_ingest`) and Person 3 (`cascade_api`, `polly_voice`) so any
Lambda can `import cleartail_engine` and `import httpx` (or any package added to
`infra/layer-requirements.txt`) without ModuleNotFoundError on AWS Lambda arm64.

Usage:
    python3 scripts/build_layer.py
"""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ENGINE_SRC = ROOT / "engine" / "src" / "cleartail_engine"
REQS = ROOT / "infra" / "layer-requirements.txt"
OUT_DIR = ROOT / "infra" / ".build" / "shared-layer" / "python"


def main() -> int:
    if OUT_DIR.parent.exists():
        shutil.rmtree(OUT_DIR.parent)
    OUT_DIR.mkdir(parents=True, exist_ok=True)

    # 1. Install third-party ARM64 manylinux wheels for Python 3.12 via uv
    if REQS.exists() and REQS.read_text(encoding="utf-8").strip():
        cmd = [
            "uv",
            "pip",
            "install",
            "--python-version",
            "3.12",
            "--python-platform",
            "aarch64-manylinux2014",
            "--only-binary",
            ":all:",
            "--target",
            str(OUT_DIR),
            "-r",
            str(REQS),
        ]
        print("Running:", " ".join(cmd))
        subprocess.run(cmd, check=True)

    # 2. Copy pure-Python cleartail_engine package directly into python/cleartail_engine
    dest_engine = OUT_DIR / "cleartail_engine"
    shutil.copytree(ENGINE_SRC, dest_engine, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))

    # 3. Copy contracts/fixtures into python/cleartail_fixtures so Lambdas can read replay JSONs
    fixtures_src = ROOT / "contracts" / "fixtures"
    if fixtures_src.exists():
        shutil.copytree(fixtures_src, OUT_DIR / "cleartail_fixtures")

    print(f"Built ARM64 Python 3.12 shared Lambda Layer at {OUT_DIR.parent}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
