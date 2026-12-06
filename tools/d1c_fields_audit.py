#!/usr/bin/env python3
"""D1C source-versus-built field audit: report and gate (D1CFIELDS1).  The logic is d5lib/d1cfieldaudit.py."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from d5lib.d1cfieldaudit import main  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(main())
