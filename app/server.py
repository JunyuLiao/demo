"""HTTP layer: the study pages, the JSON API they poll, and data access."""

from __future__ import annotations

import hmac
import json
import logging
import re
from datetime import datetime

from flask import Blueprint, Flask, current_app, jsonify, render_template, request
from werkzeug.exceptions import BadRequest, HTTPException

from .config import ATTRIBUTE_MAP, DATASET, Settings
from .sessions import FHDR, UH_RANDOM, SessionManager
from .storage import FeedbackStore

log = logging.getLogger(__name__)

# The study, in the order participants see it.
PAGES = {
    "/": "consent.html",
    "/consent": "consent.html",
    "/part1": "part1_instructions.html",
    "/algorithm": "index_simple.html",
    "/feedback": "feedback.html",
    "/part2": "part2_instructions.html",
    "/attribute_selection": "attribute_selection.html",
    "/uh_random_algorithm": "uh_random_algorithm.html",
    "/result_preference": "result_preference.html",
    "/mechanism_rating": "mechanism_rating.html",
    "/thank_you": "thank_you.html",
}

MIN_ATTRIBUTES, MAX_ATTRIBUTES = 2, 7
SESSION_ID = re.compile(r"[A-Za-z0-9_-]{1,128}")

api = Blueprint("api", __name__)


class Study:
    """Everything the request handlers share."""

    def __init__(self, settings: Settings):
        self.settings = settings
        self.attributes = json.loads(ATTRIBUTE_MAP.read_text(encoding="utf-8"))
        self.store = FeedbackStore(settings.data_dir)
        self.fhdr = SessionManager(FHDR, settings.data_dir, settings.idle_timeout)
        self.uh_random = SessionManager(UH_RANDOM, settings.data_dir, settings.idle_timeout)


def create_app(settings: Settings | None = None) -> Flask:
    app = Flask(__name__)
    app.extensions["study"] = Study(settings or Settings.from_env())
    app.register_blueprint(api)
    for url, template in PAGES.items():
        endpoint = url.strip("/") or "index"
        app.add_url_rule(url, endpoint, lambda template=template: render_template(template))
    return app


def study() -> Study:
    return current_app.extensions["study"]


# ---- Part I: FHDR ----------------------------------------------------------


@api.post("/start_algorithm")
def start_algorithm():
    """Start FHDR for this session."""
    session_id = _session_id(_body())
    try:
        study().fhdr.start(session_id)
        response = jsonify(success=True, message="Algorithm started successfully")
    except OSError as error:
        log.exception("FHDR did not start")
        response = jsonify(success=False, message=f"Failed to start algorithm: {error.strerror}")
    try:
        study().store.open_record(session_id)
    except OSError:
        log.exception("Could not open a results record")  # the participant can still go on
    return response


@api.post("/send_input")
def send_input():
    """Forward an answer: an option number, 0 to skip, or -99 to stop early."""
    return _send_answer(study().fhdr, "No active session")


@api.post("/get_status")
def get_status():
    """Everything FHDR has printed so far. The page polls this until the next question."""
    return _status(study().fhdr)


@api.post("/stop_algorithm")
def stop_algorithm():
    study().fhdr.stop(_session_id(_body()))
    return jsonify(success=True, message="Algorithm stopped")


# ---- Part II: UH-Random on preselected attributes --------------------------


@api.post("/start_uh_algorithm")
def start_uh_algorithm():
    """Start UH-Random on the 2 to 7 attributes the participant picked."""
    data = _body()
    session_id = _session_id(data)
    attribute_ids = _attribute_ids(data.get("attributes"))
    try:
        # The engine first asks how many attributes there are, then for each id.
        study().uh_random.start(session_id, [len(attribute_ids), *attribute_ids])
    except OSError as error:
        log.exception("UH-Random did not start")
        return jsonify(
            success=False, message=f"Failed to start UH-Random algorithm: {error.strerror}"
        )
    return jsonify(success=True, message="UH-Random algorithm started successfully")


@api.post("/send_uh_input")
def send_uh_input():
    """Forward an answer: an option number, or -99 to stop early."""
    return _send_answer(study().uh_random, "No active UH-Random session")


@api.post("/get_uh_status")
def get_uh_status():
    """Everything UH-Random has printed so far."""
    return _status(study().uh_random)


@api.post("/stop_uh_algorithm")
def stop_uh_algorithm():
    study().uh_random.stop(_session_id(_body()))
    return jsonify(success=True, message="UH-Random algorithm stopped")


# ---- Ratings ---------------------------------------------------------------


@api.post("/submit_feedback")
def submit_feedback():
    """After Part I: ratings for FHDR and for the described 1000-question baseline."""
    data = _body()
    completed = _section(data, "studyData")
    fields = {
        "startTime": completed.get("startTime", ""),
        "endTime": completed.get("endTime", ""),
        "questions": completed.get("questionsAnswered", 0),
        "rating1": _rating(data, "rating1"),
        "rating2": _rating(data, "rating2"),
        "ip": _client_ip(),
        "submission_time": datetime.now().isoformat(),
    }
    return _save(data, fields, "Feedback recorded successfully", unless_has=("startTime", "rating"))


@api.post("/submit_result_preference")
def submit_result_preference():
    """After Part II: which final recommendation the participant prefers."""
    data = _body()
    preferred = data.get("preferred_algorithm")
    if preferred not in (1, 2, "both"):
        raise BadRequest("preferred_algorithm must be 1, 2, or both")
    for key in ("algorithm1_recommendations", "algorithm2_recommendations"):
        if not isinstance(data.get(key), (list, type(None))):
            raise BadRequest(f"Invalid {key}")
    fields = {
        "preferred_algorithm": preferred,
        "algorithm1_recommendations": data.get("algorithm1_recommendations"),
        "algorithm2_recommendations": data.get("algorithm2_recommendations"),
        "ip": _client_ip(),
        "result_preference_submission_time": datetime.now().isoformat(),
    }
    return _save(
        data,
        fields,
        "Result preference recorded successfully",
        unless_has=("preferred_algorithm",),
        with_answers=False,
    )


@api.post("/submit_mechanism_ratings")
def submit_mechanism_ratings():
    """Last step: ratings for the two interaction mechanisms."""
    data = _body()
    part1, part2 = _section(data, "studyData"), _section(data, "uhRandomData")
    fields = {
        "startTime": part1.get("startTime", ""),
        "endTime": part2.get("endTime", ""),
        "questions": part1.get("questionsAnswered", 0),
        "uh_random_questions": part2.get("questionsAnswered", 0),
        "mechanism_rating1": _rating(data, "mechanism_rating1"),  # FHDR
        "mechanism_rating2": _rating(data, "mechanism_rating2"),  # attribute preselection
        "ip": _client_ip(),
        "submission_time": datetime.now().isoformat(),
    }
    return _save(
        data, fields, "Mechanism ratings recorded successfully", unless_has=("mechanism_rating1",)
    )


@api.post("/study_completion")
def study_completion():
    """Sent when Part I shows its result. Logged, not stored."""
    data = _body()
    log.info(
        "Part I finished: questions=%r completed=%r",
        data.get("questionsAnswered", 0),
        data.get("completed", False),
    )
    return jsonify(success=True, message="OK")


# ---- Data ------------------------------------------------------------------


@api.get("/map.json")
def attribute_names():
    """Attribute id to display name."""
    return study().attributes


@api.get("/get_datasets")
def get_datasets():
    return jsonify(datasets=[DATASET.name])


@api.get("/data/feedback.json")
def view_feedback():
    """All stored study records. Public and read-only."""
    return jsonify(study().store.records())


@api.get("/data/completions.json")
def view_completions():
    return jsonify(error="Not stored"), 404


@api.post("/clear_data")
def clear_data():
    """Delete all study records. Needs `Authorization: Bearer $ADMIN_TOKEN`."""
    expected = study().settings.admin_token
    if not expected:
        return jsonify(success=False, error="Administrative access is not configured"), 503
    scheme, _, token = request.headers.get("Authorization", "").partition(" ")
    if scheme.lower() != "bearer" or not hmac.compare_digest(token.encode(), expected.encode()):
        return jsonify(success=False, error="Unauthorized"), 401
    study().store.clear()
    return jsonify(success=True, message="All feedback data cleared")


# ---- Shared by the handlers above ------------------------------------------


@api.errorhandler(HTTPException)
def json_error(error: HTTPException):
    """API clients always get JSON, including for bad requests and crashes."""
    return jsonify(success=False, message=error.description, error=error.description), error.code


def _body() -> dict:
    data = request.get_json() or {}
    if not isinstance(data, dict):
        raise BadRequest("Request body must be a JSON object")
    return data


def _section(data: dict, key: str) -> dict:
    value = data.get(key)
    return value if isinstance(value, dict) else {}


def _session_id(data: dict) -> str:
    """The caller's session_id. It names a file on disk, so the format is strict."""
    value = data.get("session_id")
    if not value:
        raise BadRequest("session_id is required")
    if not isinstance(value, str) or not SESSION_ID.fullmatch(value):
        raise BadRequest("session_id may only contain letters, digits, '-' and '_'")
    return value


def _attribute_ids(attributes) -> list[int]:
    """Validated ids. The engine indexes the dataset with them without checking."""
    if not isinstance(attributes, list) or not MIN_ATTRIBUTES <= len(attributes) <= MAX_ATTRIBUTES:
        raise BadRequest(f"Please select {MIN_ATTRIBUTES}-{MAX_ATTRIBUTES} attributes")
    ids = [attribute.get("id") if isinstance(attribute, dict) else None for attribute in attributes]
    if any(type(i) is not int or str(i) not in study().attributes for i in ids) or len(
        set(ids)
    ) != len(ids):
        raise BadRequest("Attributes must be distinct and come from the attribute list")
    return ids


def _rating(data: dict, key: str) -> int | float:
    value = data.get(key)
    if type(value) not in (int, float) or not 1 <= value <= 10:
        raise BadRequest("Invalid rating")
    return value


def _client_ip() -> str | None:
    """The participant's address as seen by the proxy in front of the app."""
    forwarded = request.headers.get("X-Forwarded-For", "").split(",")[0].strip()
    return forwarded or request.remote_addr


def _send_answer(sessions: SessionManager, inactive_message: str):
    data = _body()
    session_id = _session_id(data)
    try:
        answer = int(str(data.get("input", "")).strip())
    except ValueError:
        raise BadRequest("Please enter an integer.") from None
    run = sessions.get(session_id)
    if run is None or not run.running:
        raise BadRequest(inactive_message)
    sent = run.send(answer)
    return jsonify(success=sent, message="Input sent" if sent else "Failed to send input")


def _status(sessions: SessionManager):
    try:
        run = sessions.get(_session_id(_body()))
    except BadRequest as error:
        return jsonify(running=False, output=[], error=error.description), 400
    if run is None:
        return jsonify(running=False, output=[])
    # Read `running` first: once it is False, the transcript is complete.
    return jsonify(running=run.running, output=run.transcript)


def _save(
    data: dict, fields: dict, message: str, unless_has: tuple[str, ...], with_answers: bool = True
):
    """Store one submission in the participant's record."""
    session_id = _session_id(data) if data.get("session_id") else None
    if with_answers and (answers := study().store.take_answers(session_id)):
        fields["interaction"] = answers
    study().store.save(session_id, fields, unless_has)
    return jsonify(success=True, message=message, file=str(study().store.path))
