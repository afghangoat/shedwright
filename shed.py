"""Run Shedwright from any folder: python path/to/shed.py check my-shed.json"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from shedwright.__main__ import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main())
