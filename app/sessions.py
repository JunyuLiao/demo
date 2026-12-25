"""Engine processes, private to each participant.

A session_id owns at most one running process per engine. The server writes the
participant's answers to the engine's stdin, and a reader thread collects its
stdout into a transcript that the browser polls. Runs live in this process's
memory, so the server must stay a single process. Threads are fine.
"""

from __future__ import annotations

import atexit
import errno
import logging
import os
import shutil
import subprocess
import tempfile
import threading
import time
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

from .config import BIN_DIR, DATASET

log = logging.getLogger(__name__)

STOP_GRACE = 2.0  # seconds an engine gets between SIGTERM and SIGKILL


@dataclass(frozen=True)
class Engine:
    """A compiled C++ engine that asks questions on stdout and reads answers on stdin."""

    name: str
    binary: Path


FHDR = Engine("fhdr", BIN_DIR / "run_web")
UH_RANDOM = Engine("uh-random", BIN_DIR / "main_uh_random")


class EngineRun:
    """One engine process, its transcript, and its scratch directory."""

    def __init__(self, engine: Engine, session_id: str, data_dir: Path):
        self.last_seen = time.monotonic()
        self._name = engine.name
        self._transcript: list[str] = []
        self._stdin_lock = threading.Lock()

        # The solver uses fixed file names (output/hyperplane_data, output/ext_pt)
        # relative to its working directory. Engines that share one corrupt each other.
        self._workdir = Path(tempfile.mkdtemp(prefix=f"{engine.name}-"))
        try:
            (self._workdir / "output").mkdir()
            # The engine copies the dataset path into a 256-byte buffer, so give it a short one.
            (self._workdir / DATASET.name).symlink_to(DATASET)
            self._process = subprocess.Popen(
                [engine.binary, DATASET.name],
                cwd=self._workdir,
                env=_engine_env(session_id, data_dir),
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                encoding="utf-8",
                errors="replace",
            )
        except OSError:
            shutil.rmtree(self._workdir, ignore_errors=True)
            raise
        self._reader = threading.Thread(target=self._collect_output, daemon=True)
        self._reader.start()
        log.info("%s engine started, pid=%d", self._name, self._process.pid)

    @property
    def running(self) -> bool:
        """True until the engine has exited and its whole transcript is available."""
        return self._reader.is_alive()

    @property
    def transcript(self) -> list[str]:
        """Every line the engine has printed so far."""
        return self._transcript.copy()

    def send(self, value: int) -> bool:
        """Write one answer to the engine. False if it is no longer listening."""
        with self._stdin_lock:
            try:
                self._process.stdin.write(f"{value}\n")
                self._process.stdin.flush()
            except (OSError, ValueError):
                return False
        return True

    def stop(self) -> None:
        """Terminate the engine and wait until it is gone. Safe to call twice."""
        self._process.terminate()
        try:
            self._process.wait(timeout=STOP_GRACE)
        except subprocess.TimeoutExpired:
            self._process.kill()
        self._reader.join(timeout=STOP_GRACE)

    def _collect_output(self) -> None:
        for line in self._process.stdout:
            self._transcript.append(line.rstrip("\n"))
        code = self._process.wait()
        shutil.rmtree(self._workdir, ignore_errors=True)
        log.info("%s engine exited, pid=%d code=%d", self._name, self._process.pid, code)


class SessionManager:
    """The current run of one engine for every session_id."""

    def __init__(self, engine: Engine, data_dir: Path, idle_timeout: float):
        self._engine = engine
        self._data_dir = data_dir
        self._idle_timeout = idle_timeout
        self._runs: dict[str, EngineRun] = {}
        self._lock = threading.Lock()  # guards _runs
        self._start_lock = threading.Lock()  # two starts for one session must not overlap
        self._closed = False
        atexit.register(self.shutdown)

    def start(self, session_id: str, first_inputs: Iterable[int] = ()) -> None:
        """Start a fresh run for this session, replacing any previous one."""
        self.stop_idle()
        with self._start_lock:
            if self._closed:
                raise OSError(errno.ESHUTDOWN, "Server is shutting down")
            self.stop(session_id)
            run = EngineRun(self._engine, session_id, self._data_dir)
            for value in first_inputs:
                run.send(value)
            with self._lock:
                self._runs[session_id] = run

    def get(self, session_id: str) -> EngineRun | None:
        """The session's run, if any. Counts as activity for the idle timeout."""
        with self._lock:
            run = self._runs.get(session_id)
        if run is not None:
            run.last_seen = time.monotonic()
        return run

    def stop(self, session_id: str) -> None:
        with self._lock:
            run = self._runs.pop(session_id, None)
        if run is not None:
            run.stop()

    def stop_idle(self) -> None:
        """Stop runs nobody has polled lately, since a closed tab never says goodbye."""
        cutoff = time.monotonic() - self._idle_timeout
        with self._lock:
            idle = [key for key, run in self._runs.items() if run.last_seen < cutoff]
        for session_id in idle:
            self.stop(session_id)

    def shutdown(self) -> None:
        """Stop every run and refuse new ones. Called when the server exits."""
        with self._start_lock:  # a start in progress finishes first, then is stopped here
            self._closed = True
            with self._lock:
                session_ids = list(self._runs)
            for session_id in session_ids:
                self.stop(session_id)


def _engine_env(session_id: str, data_dir: Path) -> dict[str, str]:
    """The FHDR engine logs every answer to $DATA_DIR/sessions/$SESSION_ID.json."""
    inherited = {key: value for key, value in os.environ.items() if key != "ADMIN_TOKEN"}
    return inherited | {"SESSION_ID": session_id, "DATA_DIR": str(data_dir)}
