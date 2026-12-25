#!/usr/bin/env python3
"""Build the engines if needed, then serve the study on $PORT (default 5001)."""

import logging
import os
import signal
import subprocess
import sys
from pathlib import Path


def build_engines() -> bool:
    """Run make, unless SKIP_BUILD=1 says the binaries are already in place."""
    if os.environ.get("SKIP_BUILD") == "1":
        return True
    try:
        root = Path(__file__).resolve().parent
        return subprocess.run(["make", "web-real", "uh-random"], cwd=root).returncode == 0
    except FileNotFoundError:
        print("make is not installed.", file=sys.stderr)
        return False


def main() -> int:
    level = os.environ.get("LOG_LEVEL", "INFO").upper()
    logging.basicConfig(level=level, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    logging.getLogger("werkzeug").setLevel(level)  # access log, INFO unless told otherwise
    try:
        from app.server import create_app
    except ModuleNotFoundError as error:
        print(
            f"Missing dependency {error.name}. Run: pip install -r requirements.txt",
            file=sys.stderr,
        )
        return 1
    if not build_engines():
        print("Could not build the C++ engines, see the output above.", file=sys.stderr)
        return 1

    # Turn SIGTERM (docker stop, a redeploy) into a normal exit, which stops the engines too.
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))

    port = int(os.environ.get("PORT", "5001"))
    print(f"Study available at http://localhost:{port}", flush=True)
    create_app().run(host="0.0.0.0", port=port, threaded=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
