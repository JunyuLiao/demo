import subprocess

import pytest

from app.config import ROOT, Settings
from app.server import create_app


@pytest.fixture
def make_app(tmp_path):
    """Build an app that stores its results in a temporary directory."""
    apps = []

    def make(**settings):
        app = create_app(Settings(data_dir=tmp_path, **settings))
        apps.append(app)
        return app

    yield make
    for app in apps:
        app.extensions["study"].fhdr.shutdown()
        app.extensions["study"].uh_random.shutdown()


@pytest.fixture
def client(make_app):
    return make_app().test_client()


@pytest.fixture(scope="session")
def engines():
    """Compile the C++ engines once. Does nothing if they are up to date."""
    build = subprocess.run(
        ["make", "web-real", "uh-random"], cwd=ROOT, capture_output=True, text=True
    )
    assert build.returncode == 0, build.stdout + build.stderr
    return ROOT / "bin"
