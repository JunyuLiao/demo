"""Study results, kept as one JSON array on the data volume."""

from __future__ import annotations

import json
import logging
import os
import threading
import time
from pathlib import Path

log = logging.getLogger(__name__)


class FeedbackStore:
    """Reads and writes user_feedback.json, with one record per participant.

    A participant's ratings arrive in several requests. Each is merged into the
    record opened when their session started. Requests without a session go into
    the most recent record.
    """

    def __init__(self, data_dir: Path):
        self.path = data_dir / "user_feedback.json"
        self._index_path = data_dir / "record_index.json"
        self._answers_dir = data_dir / "sessions"
        self._lock = threading.Lock()
        self._record_index = self._load_index()  # session_id -> position in the array
        self._latest_session: str | None = None

    def records(self) -> list[dict]:
        """Every stored record, or an empty list if there are none."""
        try:
            return self._load()
        except ValueError:
            return []

    def open_record(self, session_id: str) -> None:
        """Add an empty record for a session that just started."""
        with self._lock:
            records = self._records_for_update()
            records.append({})
            self._record_index[session_id] = len(records) - 1
            self._latest_session = session_id
            self._write(records)

    def save(self, session_id: str | None, fields: dict, unless_has: tuple[str, ...]) -> None:
        """Merge fields into the session's record.

        If that record already contains any `unless_has` key, this step was
        submitted before, so the fields go into a new record instead.
        """
        with self._lock:
            records = self._records_for_update()
            index = self._find_record(session_id, records)
            if index is None or any(key in records[index] for key in unless_has):
                records.append({})
                index = len(records) - 1
            records[index].update(fields)
            if session_id:
                self._record_index[session_id] = index
            self._write(records)

    def take_answers(self, session_id: str | None) -> list[dict]:
        """Return and delete the answers the FHDR engine logged for a session."""
        path = self._answers_dir / f"{session_id or self._latest_session}.json"
        try:
            answers = json.loads(path.read_text(encoding="utf-8")).get("interaction", [])
            path.unlink()
        except (OSError, ValueError, AttributeError):
            return []
        return answers

    def clear(self) -> None:
        with self._lock:
            self._record_index.clear()
            self._write([])

    def _find_record(self, session_id: str | None, records: list[dict]) -> int | None:
        """Position of the record a submission belongs to, or None to open a new one."""
        latest = len(records) - 1
        if session_id in self._record_index:
            index = self._record_index[session_id]
            return index if index <= latest else None
        # An unknown session may continue the latest record, but only if that is nobody else's.
        if latest < 0 or (session_id and latest in self._record_index.values()):
            return None
        return latest

    def _load(self) -> list[dict]:
        """Parse the file. Raises ValueError if it exists but is not a JSON array."""
        try:
            data = json.loads(self.path.read_text(encoding="utf-8") or "[]")
        except FileNotFoundError:
            return []
        if not isinstance(data, list):
            raise ValueError("not a JSON array")
        return data

    def _load_index(self) -> dict[str, int]:
        """Whose record is whose, so that a restart does not mix up participants."""
        try:
            return dict(json.loads(self._index_path.read_text(encoding="utf-8")))
        except (OSError, ValueError, TypeError):
            return {}

    def _records_for_update(self) -> list[dict]:
        """Like records(), but sets an unreadable file aside instead of overwriting it."""
        try:
            records = self._load()
        except ValueError as error:
            backup = self.path.with_name(f"user_feedback.unreadable-{int(time.time())}.json")
            self.path.replace(backup)
            log.error("%s is unreadable (%s), kept as %s", self.path.name, error, backup.name)
            records = []
        if not records:
            self._record_index.clear()  # its positions belong to a file that is gone
        return records

    def _write(self, records: list[dict]) -> None:
        text = "[\n" + ",\n".join(map(_format_record, records)) + "\n]\n" if records else "[]"
        self._replace(self.path, text)
        self._replace(self._index_path, json.dumps(self._record_index))

    @staticmethod
    def _replace(path: Path, text: str) -> None:
        """Swap a file in one step, so a crash cannot leave half a file behind."""
        temporary = path.with_suffix(".tmp")
        with open(temporary, "w", encoding="utf-8") as file:
            file.write(text)
            file.flush()
            os.fsync(file.fileno())
        temporary.replace(path)


def _format_record(record: dict) -> str:
    """Indented JSON, but with each logged answer on a single line."""
    fields = [
        f"    {json.dumps(key)}: {json.dumps(value, ensure_ascii=False)}"
        for key, value in record.items()
        if key != "interaction"
    ]
    if "interaction" in record:
        answers = [
            "      " + json.dumps(answer, separators=(",", ":"), ensure_ascii=False)
            for answer in record["interaction"]
        ]
        fields.append('    "interaction": [\n' + ",\n".join(answers) + "\n    ]")
    return "  {\n" + ",\n".join(fields) + "\n  }" if fields else "  {\n  }"
