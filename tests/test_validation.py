"""Bad input is refused before it reaches an engine or the disk."""

import pytest

SESSION_ENDPOINTS = [
    "/start_algorithm",
    "/send_input",
    "/get_status",
    "/stop_algorithm",
    "/start_uh_algorithm",
    "/send_uh_input",
    "/get_uh_status",
    "/stop_uh_algorithm",
]


@pytest.mark.parametrize("url", SESSION_ENDPOINTS)
@pytest.mark.parametrize("session_id", [None, "", "../user_feedback", "a/b", "a\n", "x" * 129, 7])
def test_session_id_is_required_and_strict(client, url, session_id):
    response = client.post(url, json={"session_id": session_id, "input": "1"})
    assert response.status_code == 400
    assert "session_id" in response.json["error"]


def test_session_id_cannot_reach_other_files(client, tmp_path):
    """The engine names its answer log after the session, next to the study results."""
    results = tmp_path / "user_feedback.json"
    results.write_text('[{"rating1": 9}]')
    client.post("/start_algorithm", json={"session_id": "../user_feedback"})
    body = {"session_id": "../user_feedback", "rating1": 1, "rating2": 1}
    assert client.post("/submit_feedback", json=body).status_code == 400
    assert results.read_text() == '[{"rating1": 9}]'


@pytest.mark.parametrize(
    "ids",
    [
        [],
        [1],
        list(range(8)),
        [1, 1],
        [-5, 3],
        [57, 3],
        [999999, 3],
        ["3\n-99", 4],
        [True, 3],
        [None, 3],
    ],
    ids=str,
)
def test_attributes_must_be_known_and_distinct(client, ids):
    attributes = [{"id": i, "name": "any"} for i in ids]
    response = client.post(
        "/start_uh_algorithm", json={"session_id": "p1", "attributes": attributes}
    )
    assert response.status_code == 400
    assert client.post("/get_uh_status", json={"session_id": "p1"}).json["output"] == []


@pytest.mark.parametrize("url", ["/send_input", "/send_uh_input"])
@pytest.mark.parametrize("answer", ["", "abc", "1.5", None, "1\n-99"])
def test_answers_must_be_integers(client, url, answer):
    response = client.post(url, json={"session_id": "p1", "input": answer})
    assert response.status_code == 400
    assert response.json["message"] == "Please enter an integer."


@pytest.mark.parametrize("rating", [0, 11, None, "7", True, float("nan")])
def test_ratings_must_be_between_1_and_10(client, rating):
    for url, keys in {
        "/submit_feedback": ("rating1", "rating2"),
        "/submit_mechanism_ratings": ("mechanism_rating1", "mechanism_rating2"),
    }.items():
        for bad, good in (keys, keys[::-1]):
            assert client.post(url, json={bad: rating, good: 5}).status_code == 400
    assert client.get("/data/feedback.json").json == []


def test_preference_must_be_a_known_choice(client):
    url = "/submit_result_preference"
    assert client.post(url, json={"preferred_algorithm": 3}).status_code == 400
    body = {"preferred_algorithm": 1, "algorithm1_recommendations": "not a list"}
    assert client.post(url, json=body).status_code == 400


def test_errors_are_json(client):
    malformed = client.post("/submit_feedback", data="{", content_type="application/json")
    assert (malformed.status_code, malformed.json["success"]) == (400, False)
    assert client.post("/start_algorithm", data="x").json["success"] is False
