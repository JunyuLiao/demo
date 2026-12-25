"""Take the README screenshot (demo_preview.png) from the running app.

    pip install playwright && python assets/capture_preview.py

Starts the app on a free port with throwaway storage, clicks through the study in
headless Chrome, and places two real screens side by side.
"""

import base64
import os
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from playwright.sync_api import Page, sync_playwright

ROOT = Path(__file__).resolve().parent.parent
OUTPUT = ROOT / "assets" / "demo_preview.png"
VIEWPORT = {"width": 980, "height": 1060}

SHEET = """
<body style="margin:0; padding:28px; display:inline-flex; gap:28px; background:#fff;
             font:600 26px system-ui; color:#191919">
  {}
</body>
"""
PANEL = """
<div><div style="margin:0 0 14px 4px">{}</div>
<img src="data:image/png;base64,{}" width="{}" style="display:block; border:1px solid #d5d5d5;
     border-radius:10px"></div>
"""


def free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


def wait_until_up(port: int) -> None:
    deadline = time.monotonic() + 60  # the first run may still compile the engines
    while True:
        try:
            return socket.create_connection(("127.0.0.1", port), timeout=1).close()
        except OSError:
            if time.monotonic() > deadline:
                raise
            time.sleep(0.1)


def answer(page: Page, choices: list[int]) -> None:
    """Click one option per question, then stop early if the engine still has questions."""
    for number, choice in enumerate([*choices, None], start=1):
        page.wait_for_function(
            """number => document.querySelector("#nextButton").offsetParent ||
                document.querySelector("#questionNumber").textContent === `Question ${number}`""",
            arg=number,
        )
        if page.locator("#nextButton").is_visible():
            return
        page.wait_for_timeout(500)  # the page ignores clicks right after a question appears
        page.click("#stopEarlyBtn" if choice is None else f'[data-choice="{choice}"]')
    page.locator("#nextButton").wait_for()


def capture(page: Page, base_url: str) -> list[tuple[str, bytes]]:
    page.goto(base_url)
    page.click(".start-button")
    page.click(".continue-button")
    page.locator("#questionSection").wait_for()
    page.wait_for_timeout(500)
    question = page.screenshot()

    answer(page, [1, 2, 0, 1, 2])  # 0 is "Not interested"
    page.click("#nextButton")
    page.locator("#rating1 label").nth(8).click()
    page.locator("#rating2 label").nth(1).click()
    page.click("#submitButton")
    page.wait_for_url("**/part2")
    page.click(".continue-button")
    for attribute in (0, 3, 13, 14):  # year, MPG, horsepower, acceleration
        page.locator("#attributesGrid > *").nth(attribute).click()
    page.click("#continueButton")
    page.wait_for_url("**/uh_random_algorithm")
    answer(page, [1, 1, 1])
    page.click("#nextButton")
    page.wait_for_url("**/result_preference")
    page.locator(".cars").nth(1).wait_for()
    return [
        ("Part I: choose between two cars", question),
        ("After Part II: compare both recommendations", page.screenshot()),
    ]


def main() -> None:
    port = free_port()
    with tempfile.TemporaryDirectory() as data_dir, sync_playwright() as playwright:
        env = os.environ | {"PORT": str(port), "DATA_DIR": data_dir, "LOG_LEVEL": "WARNING"}
        server = subprocess.Popen([sys.executable, "start.py"], cwd=ROOT, env=env)
        browser = playwright.chromium.launch(channel="chrome")
        try:
            page = browser.new_page(viewport=VIEWPORT, device_scale_factor=2)
            wait_until_up(port)
            screens = capture(page, f"http://127.0.0.1:{port}")
            sheet = browser.new_page(device_scale_factor=1.25)
            panels = (
                PANEL.format(title, base64.b64encode(image).decode(), VIEWPORT["width"])
                for title, image in screens
            )
            sheet.set_content(SHEET.format("".join(panels)))
            sheet.locator("body").screenshot(path=OUTPUT)
        finally:
            browser.close()
            server.terminate()
            server.wait()
    print(f"wrote {OUTPUT.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
