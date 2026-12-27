"""Sandbox entrypoint: copy PREDICTED.json to /output/PREDICTED.json.

Nothing else is scored from the sandbox; the live bot (bot.py) runs on
the entrant's own machine against predicted.gg.
"""

import os
import shutil
import sys
from pathlib import Path


def main():
    here = Path(__file__).resolve().parent
    source = here / "PREDICTED.json"
    output_dir = Path(os.environ.get("MAKEFUN_OUTPUT_DIR", "/output"))
    output_dir.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(source, output_dir / "PREDICTED.json")
    return 0


if __name__ == "__main__":
    sys.exit(main())
