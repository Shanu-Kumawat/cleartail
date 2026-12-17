from __future__ import annotations

import sys
from pathlib import Path

CASCADE_API_DIR = Path(__file__).resolve().parents[1]
if str(CASCADE_API_DIR) not in sys.path:
    sys.path.insert(0, str(CASCADE_API_DIR))
