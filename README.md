<h1 align="center">High-Dimensional Regret Minimization — Interactive Web Demo</h1>

<p align="center">
  Find your favorite option in high-dimensional data by answering a few simple comparisons.<br>
  The system learns what matters to you from your choices, so you never have to spell it out.<br>
  This is the web app behind the 30-participant user study in
  <a href="https://arxiv.org/abs/2512.24078">arXiv:2512.24078</a>.
</p>

<p align="center">
  <a href="https://highdim-rm-demo-production.up.railway.app/"><img alt="Live demo" src="https://img.shields.io/badge/Live_demo-open-2ea44f"></a>
  <a href="https://arxiv.org/abs/2512.24078"><img alt="Paper" src="https://img.shields.io/badge/Paper-arXiv%3A2512.24078-b31b1b"></a>
  <a href="https://github.com/JunyuLiao/High-dimensional-Regret-Minimization"><img alt="Core algorithm repository" src="https://img.shields.io/badge/Core_algorithm-repository-24292f"></a>
  <br>
  <img alt="C++17 and GLPK" src="https://img.shields.io/badge/C%2B%2B17-GLPK-00599c">
  <img alt="Python and Flask" src="https://img.shields.io/badge/Python-Flask-3776ab">
  <img alt="Docker" src="https://img.shields.io/badge/Docker-multi--stage-2496ed">
  <img alt="Railway" src="https://img.shields.io/badge/Railway-deployed-0b0d0e">
</p>

<p align="center">
  <a href="#overview">Overview</a> ·
  <a href="#engineering-highlights">Engineering Highlights</a> ·
  <a href="#architecture">Architecture</a> ·
  <a href="#quick-start">Quick Start</a> ·
  <a href="#api--persistence">API &amp; Persistence</a> ·
  <a href="#docker--railway-deployment">Docker &amp; Railway Deployment</a>
</p>

![Two screens of the running app: a question that compares two cars on seven attributes, and the final page that shows both recommendations side by side](assets/demo_preview.png)

## Overview

Choosing from a large database is hard when every option has dozens or even hundreds of
attributes, as with homes or financial products. Asking people which attributes matter to them
only works for a handful. **FHDR**, the algorithm from the paper, skips that step. Each question
compares two options on a small set of attributes, usually seven. From the answers, FHDR works
out which attributes matter to you and narrows the options down to your favorite. If you stop
early, it returns a short list instead of a single option.

The method is not tied to one kind of data. This demo applies it to 4,278 cars with 57
attributes each.

The study compares two ways of getting to a recommendation:

| | Part I: FHDR | Part II: UH-Random |
|---|---|---|
| **Before the questions** | Nothing | You pick 2 to 7 attributes yourself |
| **Questions** | Cover changing sets of attributes, and you can skip any of them | Cover only the attributes you picked |

Participants then compare the two results side by side and rate both approaches.

**What the study found.** The 30 participants rated FHDR 7.10 out of 10 and UH-Random 6.37.
Asked which recommendation they preferred, 18 chose FHDR's, 8 chose UH-Random's, and 4 found
them comparable. An FHDR session took 14.6 questions and 89 seconds on average.

## Engineering Highlights

- **C++ solvers behind a web API.** Two interactive C++17 programs that link to GLPK run as
  live subprocesses of a Flask server. The browser sends answers and polls for the next
  question as JSON.
- **One process per participant.** Every session gets its own engine process, reader thread
  and working directory, so participants cannot affect each other. Runs that are replaced,
  abandoned or cut off by a redeploy are stopped and cleaned up.
- **Every answer leads somewhere.** People contradict themselves, stop halfway, double-click,
  reload and lose their connection. The solvers handle preferences that barely leave any room
  numerically, and the page picks up at the question where the participant left off.
- **Results that survive overlap and crashes.** Each participant's submissions go into their
  own record, even if the app restarts in between, and every write replaces the file atomically
  on a persistent volume.
- **Safe by default.** Input is checked before it reaches an engine or the disk. Deleting
  study data needs a Bearer token, and is disabled entirely while no token is configured.
- **Tested from the solver to the page.** The tests cover the pages, input validation, session
  isolation, shutdown, authentication, and the compiled engines, including inconsistent answers
  and early stops. The Docker build also runs both engines once, so an image with a broken
  engine never goes live.

## Architecture

![Architecture: the browser talks JSON to a single-process Flask server, which runs one C++ engine process per participant and stores results on a volume](assets/architecture.png)

Running engines are tracked in the server's memory. The app must therefore run as **one
process** with many threads, and as one replica.

```
├── start.py               entry point: builds the engines, then serves the app
├── app/
│   ├── server.py          pages and JSON API
│   ├── sessions.py        engine processes, one per participant
│   ├── storage.py         study results
│   ├── config.py          paths and environment variables
│   ├── templates/         the ten study pages
│   └── static/            their look, and the script that asks the questions
├── engine/
│   ├── main_web_real.cpp  run_web: FHDR for the web app
│   ├── main_uh_random.cpp main_uh_random: UH-Random for the web app
│   ├── main.cpp           run: FHDR in the terminal
│   ├── highdim.cpp        FHDR's three phases
│   ├── attribute_subset.cpp
│   ├── solvers/           Sphere, UH-Random, linear programs, geometry
│   └── third_party/       QHull
├── data/                  car dataset and attribute names
├── tests/
├── assets/                README images and the scripts that generate them
├── output/                scratch space for running an engine by hand
├── Makefile
└── Dockerfile
```

## Quick Start

You need macOS or Linux with `make`, a C++17 compiler, GLPK and Python 3.10 or newer.

```bash
brew install glpk                          # macOS
sudo apt install g++ make libglpk-dev      # Debian, Ubuntu
```

```bash
git clone https://github.com/JunyuLiao/demo.git && cd demo
make web-real uh-random
pip install -r requirements.txt
python3 start.py
```

Open <http://localhost:5001>. For another port, use `PORT=8080 python3 start.py`.

The Makefile finds GLPK from Homebrew, MacPorts or the system. If yours is somewhere else, pass
`GLPK_PREFIX=/path/to/glpk`.

**Run the tests**

```bash
pip install -r requirements-dev.txt
make test
```

**Run an engine in the terminal.** The engines write scratch files to `output/` in the current
directory, so run them from the repository root. If the directory is missing, create it with
`mkdir -p output`.

```bash
DATA_DIR=/tmp bin/run_web data/car.txt     # 1 or 2 to choose, 0 to skip, -99 to stop
```

## API & Persistence

All request bodies are JSON. The browser creates the `session_id`, which may contain letters,
digits, `-` and `_`.

**Questions.** Part I and Part II use the same protocol with separate endpoints.

| Part I | Part II | Body | Does |
|---|---|---|---|
| `POST /start_algorithm` | `POST /start_uh_algorithm` | `session_id`, and for Part II `attributes`: 2 to 7 of `{id, name}` | Starts a new engine and replaces the session's previous one |
| `POST /get_status` | `POST /get_uh_status` | `session_id` | Returns `{running, output}`, where `output` lists every line printed so far |
| `POST /send_input` | `POST /send_uh_input` | `session_id`, `input` | Sends an answer: the option number, `0` to skip (Part I only), or `-99` to stop early |
| `POST /stop_algorithm` | `POST /stop_uh_algorithm` | `session_id` | Stops the engine |

**Submissions.** With a `session_id`, these go into the participant's own record. Without one,
they go into the most recent record.

| Endpoint | Body |
|---|---|
| `POST /submit_feedback` | `rating1`, `rating2` (1 to 10), `studyData` |
| `POST /submit_result_preference` | `preferred_algorithm` (`1`, `2` or `"both"`), `algorithm1_recommendations`, `algorithm2_recommendations` |
| `POST /submit_mechanism_ratings` | `mechanism_rating1`, `mechanism_rating2` (1 to 10), `studyData`, `uhRandomData` |
| `POST /study_completion` | `questionsAnswered`, `completed`. Logged, not stored |

**Data**

| Endpoint | Returns |
|---|---|
| `GET /map.json` | Attribute names by id |
| `GET /get_datasets` | The dataset's file name |
| `GET /data/feedback.json` | All stored records. Public and read-only |
| `GET /data/completions.json` | Always 404, because completions are not stored |
| `POST /clear_data` | Deletes all records. Needs `Authorization: Bearer $ADMIN_TOKEN` |

`/clear_data` answers 401 to a wrong token. While `ADMIN_TOKEN` is not set, it refuses every
request with 503.

```bash
curl -X POST -H "Authorization: Bearer $ADMIN_TOKEN" http://localhost:5001/clear_data
```

**Pages:** `/` and `/consent`, `/part1`, `/algorithm`, `/feedback`, `/part2`, `/attribute_selection`,
`/uh_random_algorithm`, `/result_preference`, `/mechanism_rating`, `/thank_you`.

**Persistence.** Results are stored as one JSON array in `$DATA_DIR/user_feedback.json`, which is
`/data/user_feedback.json` by default. If that directory is not writable, as on most laptops, the app
uses `./local_data` instead. Starting Part I adds an empty record that the submissions then fill in, so
an abandoned session leaves an empty record behind. `record_index.json` in the same directory notes which
session owns which record.

| Variable | Default | Purpose |
|---|---|---|
| `PORT` | `5001` | HTTP port |
| `DATA_DIR` | `/data` | Where results are stored |
| `ADMIN_TOKEN` | not set | Enables `/clear_data` |
| `SESSION_IDLE_TIMEOUT` | `3600` | Seconds without polling before an engine can be stopped |
| `LOG_LEVEL` | `INFO` | Python log level |
| `SKIP_BUILD` | not set | `1` skips `make` at startup. The Docker image sets it |

## Docker & Railway Deployment

```bash
docker build -t highdim-demo .
docker run -p 5001:5001 -e PORT=5001 -v highdim-data:/data highdim-demo
```

The first build stage compiles the engines. The final image has only Python, Flask, the GLPK runtime
library and the app. It contains `/app/output` for running an engine by hand and `/data` for the
results. Without a volume on `/data`, the results disappear with the container.

To deploy on Railway, which builds the same Dockerfile:

```bash
railway login
railway init
railway up
```

In the Railway service, mount a volume at `/data` and set `ADMIN_TOKEN` to a strong secret. Keep a
single replica. Railway provides `PORT`.

Railway can put an idle app to sleep. That is safe here: an open question keeps the app awake, and results
survive the restart. Someone who is away for more than ten minutes in the middle of a part, for example with
a closed laptop, has to start that part again.

To serve the app with gunicorn instead, keep a single worker:

```bash
gunicorn --workers 1 --threads 8 "app.server:create_app()"
```

## Related Links

- [Live demo](https://highdim-rm-demo-production.up.railway.app/)
- [Paper: High-dimensional Regret Minimization](https://arxiv.org/abs/2512.24078)
- [Core algorithm and experiments](https://github.com/JunyuLiao/High-dimensional-Regret-Minimization)
- [Dataset: EPA Automotive Trends](https://www.epa.gov/automotive-trends/explore-automotive-trends-data)

```bibtex
@article{liao2025highdimensional,
  title   = {High-dimensional Regret Minimization},
  author  = {Junyu Liao and Ashwin Lall and Mitsunori Ogihara and Raymond Wong},
  journal = {arXiv preprint arXiv:2512.24078},
  year    = {2025}
}
```

## License

[MIT](LICENSE). Bundled QHull code and other third-party material keep their own terms, listed in
[THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
