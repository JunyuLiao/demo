"""The compiled engines, on their own and behind the API."""

import os
import random
import re
import resource
import signal
import socket
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor

import pytest

from app.config import DATASET, ROOT

pytestmark = pytest.mark.usefixtures("engines")

FINAL = "=== FINAL RECOMMENDATION ==="
QUESTION = "Please choose"
FHDR_API = ("/start_algorithm", "/send_input", "/get_status", "/stop_algorithm")
UH_API = ("/start_uh_algorithm", "/send_uh_input", "/get_uh_status", "/stop_uh_algorithm")
ATTRIBUTES = [{"id": i, "name": "any"} for i in (4, 13, 14)]


def wait_for(condition, timeout=20):
    deadline = time.monotonic() + timeout
    while not (result := condition()):
        assert time.monotonic() < deadline, "timed out"
        time.sleep(0.02)
    return result


@pytest.fixture(autouse=True)
def scratch(tmp_path, monkeypatch):
    """Private temp directory, so tests can count the engines' working directories."""
    path = tmp_path / "scratch"
    path.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(path))
    return path


class Participant:
    """Talks to one engine through the API, like the study page does."""

    def __init__(self, client, session_id, api=FHDR_API):
        self.client, self.session_id = client, session_id
        self.start_url, self.send_url, self.status_url, self.stop_url = api

    def post(self, url, **body):
        return self.client.post(url, json={"session_id": self.session_id, **body})

    def start(self):
        return self.post(self.start_url, attributes=ATTRIBUTES)

    def status(self):
        return self.post(self.status_url).json

    def questions(self):
        return sum(QUESTION in line for line in self.status()["output"])

    def answer(self, value):
        """Answer the current question and wait for the next one or the result."""
        before = self.questions()
        assert self.post(self.send_url, input=value).json["success"]
        wait_for(lambda: self.questions() > before or not self.status()["running"])


def recommendations(output):
    return [line for line in output if re.match(r"Option \d+: dim 0:", line)]


def play(binary, answers, workdir, dataset=DATASET):
    """Run an engine from start to end on its own. Its input ends after the last answer."""
    (workdir / "output").mkdir(parents=True)
    return subprocess.run(
        [binary, os.path.relpath(dataset, workdir)],
        input="\n".join(answers.split()) + "\n",
        capture_output=True,
        text=True,
        cwd=workdir,
        env=os.environ | {"DATA_DIR": str(workdir), "SESSION_ID": "test"},
        timeout=30,
    )


def recommended(result, attributes=57):
    """The cars an engine recommends, after checking that it ended the way it should."""
    assert result.returncode == 0, f"exit {result.returncode}: {result.stdout[-400:]}"
    assert FINAL in result.stdout
    cars = recommendations(result.stdout.splitlines())
    assert cars and all(car.count("dim ") == attributes for car in cars)
    assert len({car.split(":")[0] for car in cars}) == len(cars), "a car is listed twice"
    return cars


def questions(result):
    """What each question shows: one list of values per car."""
    for question in result.stdout.split(QUESTION)[1:]:
        rows = [line.split("|") for line in question.splitlines() if line.startswith("|")]
        yield [[cell for cell in row if cell.strip() and "Option" not in cell] for row in rows[1:3]]


def write_cars(path, *cars):
    path.write_text(f"{len(cars)} 2\n" + "".join(f"{x} {y}\n" for x, y in cars))
    return path


def test_dataset_is_complete():
    header, *rows = DATASET.read_text().splitlines()
    points, attributes = map(int, header.split())
    assert len(rows) == points == 4278
    assert all(len([float(value) for value in row.split()]) == attributes for row in rows)


@pytest.mark.parametrize("engine", ["run_web", "main_uh_random"])
def test_engines_refuse_a_damaged_dataset(engines, tmp_path, engine):
    """A thousands comma used to turn all cars after it into zeros."""
    dataset = write_cars(tmp_path / "cars.txt", (1, 0), ("1,045.5", 3), (0, 1))
    result = play(engines / engine, "2 0 1 1 -99", tmp_path / "run", dataset)
    assert result.returncode == 1
    assert "no valid number in row 2, column 2" in result.stdout


SKIP_ALL = "0 0 0 0 0 0 0 0"  # phase 1 has eight questions, which leave out attribute 56


@pytest.mark.parametrize(
    "answers",
    [
        pytest.param("1 -99", id="stop in phase 1"),
        pytest.param("0 1 0 0 0 0 0 0 0 0 -99", id="stop in phase 2"),
        pytest.param("0 1 0 0 0 0 0 0 0 0 0 0 -99", id="stop late in phase 2"),
        pytest.param("1", id="input ends"),
        pytest.param("1 x 5 -99", id="invalid answers"),
    ],
)
def test_fhdr_recommends_after_any_stop(engines, tmp_path, answers):
    recommended(play(engines / "run_web", answers, tmp_path / "run"))


@pytest.mark.parametrize("last", ["1", "-99"], ids=["answer", "stop"])
def test_fhdr_finds_the_best_car_on_a_single_attribute(engines, tmp_path, last):
    cars = recommended(play(engines / "run_web", f"{SKIP_ALL} {last}", tmp_path / "run"))
    assert len(cars) == 1
    # Stopping here used to take 5 GB, for a grid of two billion points.
    peak = resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss
    assert peak * (1 if sys.platform == "darwin" else 1024) < 1e9


@pytest.mark.parametrize("answers", ["1 -99", "1", "x 9 1 -99"])
def test_uh_random_recommends_after_any_stop(engines, tmp_path, answers):
    recommended(play(engines / "main_uh_random", f"3 4 13 14 {answers}", tmp_path / "run"))


@pytest.mark.parametrize("attributes", ["2 4 57", "2 4 -1", "2 4", "0", "x"])
def test_uh_random_rejects_unknown_attributes(engines, tmp_path, attributes):
    result = play(engines / "main_uh_random", attributes, tmp_path / "run")
    assert result.returncode == 1
    assert not recommendations(result.stdout.splitlines())


def test_a_skip_is_not_a_vote(engines, tmp_path):
    """Each pair of cars is offered once. Without any vote, the all-round car wins."""
    cars = write_cars(tmp_path / "cars.txt", (1, 0), (0.7, 0.7), (0, 1))
    result = play(engines / "main_uh_random", "2 0 1 0 0 0 0 0", tmp_path / "run", cars)
    asked = {tuple(sorted(map(tuple, question))) for question in questions(result)}
    assert len(asked) == len(list(questions(result))) == 3
    assert recommended(result, attributes=2)[0].startswith("Option 1:")


def test_cars_that_look_the_same_are_not_compared(engines, tmp_path):
    cars = write_cars(tmp_path / "cars.txt", (0.70001, 0.70002), (0.70002, 0.70001))
    result = play(engines / "main_uh_random", "2 0 1", tmp_path / "run", cars)
    assert not list(questions(result))
    assert len(recommended(result, attributes=2)) == 1


@pytest.mark.parametrize("answers", ["1 1", "1 2", "2 1", "2 2"])
@pytest.mark.parametrize("width", [1e-7, 3e-8])
def test_uh_random_survives_rounding(engines, tmp_path, width, answers):
    """Car 1 beats both others only in a range of preferences too narrow for six decimals."""
    middle = f"{0.5 + width:.9f}"
    dataset = write_cars(tmp_path / "cars.txt", (1, 0), (middle, middle), (0, 1))
    result = play(engines / "main_uh_random", f"2 0 1 {answers}", tmp_path / "run", dataset)
    assert len(recommended(result, attributes=2)) == 1


@pytest.mark.parametrize(
    ("binary", "attributes"), [("run_web", 0), ("main_uh_random", 3), ("main_uh_random", 6)]
)
def test_inconsistent_answers_never_crash(engines, tmp_path, binary, attributes):
    """Random answers follow no preference, which used to end some runs without a result."""

    def check(seed):
        rng = random.Random(seed)
        picked = [attributes, *rng.sample(range(57), attributes)] if attributes else []
        answers = " ".join(map(str, picked + rng.choices([1, 2], k=80)))
        result = play(engines / binary, answers, tmp_path / str(seed))
        recommended(result)
        assert all(first != second for first, second in questions(result)), "options look the same"

    with ThreadPoolExecutor(max_workers=8) as pool:
        list(pool.map(check, range(60)))


@pytest.mark.parametrize("api", [FHDR_API, UH_API], ids=["fhdr", "uh-random"])
def test_session_lifecycle(client, scratch, api):
    participant = Participant(client, "p1", api)
    assert participant.status() == {"running": False, "output": []}
    assert participant.post(participant.send_url, input="1").status_code == 400

    assert participant.start().json["success"]
    wait_for(lambda: participant.questions() == 1)
    assert participant.status()["running"]
    participant.answer("-99")
    final = wait_for(lambda: not (s := participant.status())["running"] and s)
    assert FINAL in final["output"]
    assert recommendations(final["output"])

    assert participant.post(participant.stop_url).json["success"]
    assert participant.status() == {"running": False, "output": []}
    assert not list(scratch.iterdir())


def test_sessions_are_isolated(client):
    first, second = Participant(client, "p1"), Participant(client, "p2")
    first.start(), second.start()
    wait_for(lambda: first.questions() == second.questions() == 1)
    first.answer("1")
    assert (first.questions(), second.questions()) == (2, 1)
    first.post("/stop_algorithm")
    assert (first.status()["running"], second.status()["running"]) == (False, True)


def test_restart_replaces_the_previous_run(client, scratch):
    participant = Participant(client, "p1")
    for _ in range(3):
        participant.start()
    wait_for(lambda: participant.questions() == 1)
    assert len(list(scratch.iterdir())) == 1  # one per running engine


def test_abandoned_sessions_are_stopped(make_app):
    client = make_app(idle_timeout=0.2).test_client()
    Participant(client, "closed-tab").start()
    time.sleep(0.3)
    Participant(client, "p2").start()
    assert Participant(client, "closed-tab").status() == {"running": False, "output": []}


@pytest.mark.skipif(os.name == "nt", reason="needs POSIX signals")
def test_sigterm_leaves_no_engine_behind(tmp_path, scratch):
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    env = os.environ | {
        "PORT": str(port),
        "DATA_DIR": str(tmp_path),
        "TMPDIR": str(scratch),
        "SKIP_BUILD": "1",
    }
    server = subprocess.Popen([sys.executable, "start.py"], cwd=ROOT, env=env)
    try:
        # The standard library is enough here, and keeps the test dependencies to pytest.
        from urllib.request import Request, urlopen

        def start():
            body = b'{"session_id": "p1"}'
            url = f"http://127.0.0.1:{port}/start_algorithm"
            try:
                return urlopen(Request(url, body, {"Content-Type": "application/json"}), timeout=5)
            except OSError:
                return None

        wait_for(start)
        assert len(list(scratch.iterdir())) == 1
        server.send_signal(signal.SIGTERM)
        assert server.wait(timeout=10) == 0
    finally:
        server.kill()
    assert not list(scratch.iterdir())
