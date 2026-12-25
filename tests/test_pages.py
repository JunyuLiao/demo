"""Every page renders, every URL the pages use exists, and their script understands the engines."""

import json
import re
import shutil
import subprocess

import pytest

from app.config import ROOT
from app.server import PAGES
from tests.test_engines import play, recommendations

STATIC = ROOT / "app" / "static"
TEMPLATES = sorted((ROOT / "app" / "templates").glob("*.html"))
SCRIPTS = sorted(STATIC.glob("*.js"))


@pytest.mark.parametrize("url", PAGES)
def test_page_renders(client, url):
    response = client.get(url)
    assert response.status_code == 200
    assert "</html>" in response.text
    assets = [client.get(url) for url in re.findall(r'"(/static/[^"]+)"', response.text)]
    assert assets and all(asset.status_code == 200 for asset in assets)
    # Browsers refuse scripts with any other type
    assert all(asset.mimetype.endswith(("/css", "/javascript")) for asset in assets)


def test_every_template_is_served():
    pages = {template.name for template in TEMPLATES if not template.name.startswith("_")}
    assert pages == set(PAGES.values())


@pytest.mark.parametrize("source", TEMPLATES + SCRIPTS, ids=lambda path: path.name)
def test_urls_used_by_the_pages_exist(client, source):
    known = {rule.rule for rule in client.application.url_map.iter_rules()}
    assert set(re.findall(r'"(/[\w./-]+)"', source.read_text(encoding="utf-8"))) <= known


def test_requests_identify_the_participant():
    """Without the session_id, overlapping participants would share a record."""
    assert "session_id: sessionId()" in (STATIC / "study.js").read_text(encoding="utf-8")
    for source in TEMPLATES + [STATIC / "algorithm.js"]:
        assert "fetch(" not in source.read_text(encoding="utf-8"), "use post() from study.js"


def test_attribute_names(client):
    assert len(client.get("/map.json").json) == 57
    assert client.get("/get_datasets").json == {"datasets": ["car.txt"]}


@pytest.mark.skipif(not shutil.which("node"), reason="needs Node.js")
def test_script_reads_what_the_engines_print(engines, tmp_path):
    fhdr = play(engines / "run_web", "0 1 0 -99", tmp_path / "fhdr").stdout.splitlines()
    uh_random = play(engines / "main_uh_random", "3 4 13 14 1 2 -99", tmp_path / "uh").stdout
    uh_random = uh_random.splitlines()
    asked = [index for index, line in enumerate(fhdr) if "Please choose" in line]
    transcripts = {
        "third question": fhdr[: asked[3]],
        "question still being printed": fhdr[: asked[2] + 3],
        "fhdr result": fhdr,
        "uh-random result": uh_random,
        "nothing yet": [],
    }

    page = tmp_path / "page"
    shutil.copytree(STATIC, page)
    (page / "package.json").write_text('{"type": "module"}')
    (page / "read.js").write_text(
        """
        import { readFileSync } from "node:fs";
        import { readTranscript } from "./algorithm.js";
        const transcripts = Object.entries(JSON.parse(readFileSync(0, "utf8")));
        const read = transcripts.map(([name, lines]) => [name, readTranscript(lines)]);
        console.log(JSON.stringify(Object.fromEntries(read)));
        """
    )
    node = subprocess.run(
        ["node", page / "read.js"], input=json.dumps(transcripts), capture_output=True, text=True
    )
    assert node.returncode == 0, node.stderr
    seen = json.loads(node.stdout)

    question = seen["third question"]["question"]
    assert (question["number"], question["attributes"]) == (3, list(range(14, 21)))
    rows = fhdr[asked[2] + 3 : asked[2] + 5]
    printed = [[float(cell) for cell in row.split("|")[2:-1]] for row in rows]
    assert question["options"] == printed
    assert seen["third question"]["cars"] == []

    assert seen["question still being printed"]["question"] is None
    assert seen["nothing yet"] == {"question": None, "cars": [], "discovered": []}

    assert seen["uh-random result"]["question"]["attributes"] == [4, 13, 14]
    for name, transcript in ("fhdr result", fhdr), ("uh-random result", uh_random):
        cars = seen[name]["cars"]
        assert [f"Option {car['id']}" for car in cars] == [
            line.split(":")[0] for line in recommendations(transcript)
        ]
        assert all([d["dimension"] for d in car["dimensions"]] == list(range(57)) for car in cars)
    assert seen["fhdr result"]["discovered"]
