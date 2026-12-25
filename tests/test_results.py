"""Study results: one record per participant, and a protected delete."""

import json

import pytest

PART1 = {"startTime": "t0", "endTime": "t1", "questionsAnswered": 12}


def submissions(who, ratings):
    """The three submissions a participant makes, in order: address and data."""
    session = {"session_id": who} if who else {}
    return [
        (
            "/submit_feedback",
            session | {"rating1": ratings[0], "rating2": ratings[1], "studyData": PART1},
        ),
        ("/submit_result_preference", session | {"preferred_algorithm": ratings[2]}),
        (
            "/submit_mechanism_ratings",
            session
            | {
                "mechanism_rating1": ratings[3],
                "mechanism_rating2": ratings[4],
                "studyData": PART1,
                "uhRandomData": {"endTime": "t2", "questionsAnswered": 7},
            },
        ),
    ]


def submit(client, who, ratings):
    for address, data in submissions(who, ratings):
        client.post(address, json=data)


def ratings_of(record):
    keys = ("rating1", "rating2", "preferred_algorithm", "mechanism_rating1", "mechanism_rating2")
    return [record.get(key) for key in keys]


@pytest.fixture
def store(client):
    return client.application.extensions["study"].store


def test_submissions_merge_into_one_record(client, store):
    store.open_record("p1")
    submit(client, "p1", [9, 2, "both", 8, 5])
    [record] = client.get("/data/feedback.json").json
    assert ratings_of(record) == [9, 2, "both", 8, 5]
    assert (record["questions"], record["uh_random_questions"]) == (12, 7)
    assert (record["startTime"], record["endTime"]) == ("t0", "t2")


def test_overlapping_participants_keep_their_own_records(client, store):
    store.open_record("p1")
    store.open_record("p2")
    submit(client, "p1", [9, 1, 1, 8, 2])
    submit(client, "p2", [2, 3, 2, 3, 7])
    records = client.get("/data/feedback.json").json
    assert [ratings_of(record) for record in records] == [[9, 1, 1, 8, 2], [2, 3, 2, 3, 7]]


def test_submissions_without_a_session_use_the_latest_record(client, store):
    store.open_record("p1")
    submit(client, None, [9, 2, 1, 8, 5])
    assert [ratings_of(r) for r in client.get("/data/feedback.json").json] == [[9, 2, 1, 8, 5]]


def test_restarts_do_not_mix_participants(make_app):
    """The host may stop an idle app at any time. Here it restarts before every request."""
    make_app().extensions["study"].store.open_record("p1")
    make_app().extensions["study"].store.open_record("p2")
    p1, p2 = submissions("p1", [9, 1, 1, 8, 2]), submissions("p2", [2, 3, 2, 3, 7])
    for address, data in [p1[0], *p2, *p1[1:]]:
        make_app().test_client().post(address, json=data)
    records = make_app().test_client().get("/data/feedback.json").json
    assert [ratings_of(record) for record in records] == [[9, 1, 1, 8, 2], [2, 3, 2, 3, 7]]


@pytest.mark.parametrize("results", [None, "", "[]", '[{"rating1": 9'])
def test_old_sessions_stay_out_of_new_records(client, store, tmp_path, results):
    """The results file was removed, emptied or damaged while p1 was taking the study."""
    store.open_record("p1")
    path = tmp_path / "user_feedback.json"
    path.unlink() if results is None else path.write_text(results)
    store.open_record("p2")
    submit(client, "p1", [9, 1, 1, 8, 2])
    records = client.get("/data/feedback.json").json
    assert [ratings_of(record) for record in records] == [[None] * 5, [9, 1, 1, 8, 2]]


def test_restart_continues_the_only_open_record(make_app):
    make_app().extensions["study"].store.open_record("p1")
    client = make_app().test_client()
    submit(client, "p1", [9, 2, "both", 8, 5])
    assert [ratings_of(r) for r in client.get("/data/feedback.json").json] == [[9, 2, "both", 8, 5]]


def test_logged_answers_move_into_the_record(client, store, tmp_path):
    answers = [{"id": [1083, 862], "attribute": [0, 1, 2, 3, 4, 5, 6], "answer": 1}]
    log = tmp_path / "sessions" / "p1.json"
    log.parent.mkdir()
    log.write_text(json.dumps({"interaction": answers}))
    store.open_record("p1")
    client.post("/submit_feedback", json={"session_id": "p1", "rating1": 9, "rating2": 2})
    assert client.get("/data/feedback.json").json[0]["interaction"] == answers
    assert not log.exists()


def test_unreadable_results_are_kept_aside(client, store, tmp_path):
    (tmp_path / "user_feedback.json").write_text('[{"rating1": 9')
    assert client.get("/data/feedback.json").json == []
    store.open_record("p1")
    [backup] = tmp_path.glob("user_feedback.unreadable-*.json")
    assert backup.read_text() == '[{"rating1": 9'


def test_clear_data_is_off_without_a_token(client, store):
    store.open_record("p1")
    for headers in ({}, {"Authorization": "Bearer "}, {"Authorization": "Bearer guess"}):
        assert client.post("/clear_data", headers=headers).status_code == 503
    assert client.get("/data/feedback.json").json == [{}]


def test_clear_data_needs_the_right_token(make_app):
    app = make_app(admin_token="s3cret")
    client = app.test_client()
    app.extensions["study"].store.open_record("p1")
    for value in (None, "s3cret", "Basic s3cret", "Bearer nope", "Bearer s3cret2", "Bearer é"):
        headers = {"Authorization": value} if value else {}
        assert client.post("/clear_data", headers=headers).status_code == 401
    assert client.get("/data/feedback.json").json == [{}]
    assert client.post("/clear_data", headers={"Authorization": "Bearer s3cret"}).status_code == 200
    assert client.get("/data/feedback.json").json == []
