"""Paths and environment-driven settings."""

from __future__ import annotations

import logging
import os
import tempfile
from dataclasses import dataclass
from pathlib import Path

log = logging.getLogger(__name__)

ROOT = Path(__file__).resolve().parent.parent
BIN_DIR = ROOT / "bin"
DATASET = ROOT / "data" / "car.txt"
ATTRIBUTE_MAP = ROOT / "data" / "map.json"


@dataclass(frozen=True)
class Settings:
    """Deployment settings. In production they come from environment variables."""

    data_dir: Path  # where study results are stored
    admin_token: str = ""  # while empty, /clear_data refuses every request
    idle_timeout: float = 3600.0  # seconds before an abandoned engine is stopped

    @classmethod
    def from_env(cls) -> Settings:
        return cls(
            data_dir=_data_dir(),
            admin_token=os.environ.get("ADMIN_TOKEN", ""),
            idle_timeout=float(os.environ.get("SESSION_IDLE_TIMEOUT", "3600")),
        )


def _data_dir() -> Path:
    """$DATA_DIR (default /data, the mounted volume), or ./local_data if that is not writable."""
    preferred = Path(os.environ.get("DATA_DIR") or "/data").absolute()
    try:
        preferred.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryFile(dir=preferred):
            return preferred
    except OSError:
        fallback = ROOT / "local_data"
        fallback.mkdir(exist_ok=True)
        log.warning("%s is not writable, storing study results in %s", preferred, fallback)
        return fallback
