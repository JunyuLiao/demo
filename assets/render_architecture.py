"""Draw the README architecture diagram (architecture.png).

pip install matplotlib && python assets/render_architecture.py
"""

from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import FancyArrowPatch, FancyBboxPatch

OUTPUT = Path(__file__).with_name("architecture.png")

INK, MUTED, LINE = "#191919", "#5c5c5c", "#8a8a8a"
BLUE, ORANGE, AQUA, GRAY = "#257de0", "#f47230", "#00b894", "#8a8a8a"

plt.rcParams["font.family"] = ["Helvetica Neue", "Arial", "DejaVu Sans"]
figure = plt.figure(figsize=(12, 8.4), dpi=200)
axes = figure.add_axes([0, 0, 1, 1])  # one unit is a tenth of an inch
axes.set(xlim=(0, 120), ylim=(0, 84))
axes.axis("off")


def panel(x, y, width, height, face, edge, radius=1.0, **style):
    shape = f"round,pad=0,rounding_size={radius}"
    axes.add_patch(FancyBboxPatch((x, y), width, height, boxstyle=shape, fc=face, ec=edge, **style))


def layer(y, height, color, title, note, x=5, width=110):
    """A tinted band for one tier of the system."""
    panel(x, y, width, height, color + "14", color, linewidth=1.4)
    label = axes.text(
        x + 2, y + height - 2.6, title, size=13.5, weight="bold", color=INK, va="center"
    )
    figure.canvas.draw()
    end = label.get_window_extent().transformed(axes.transData.inverted()).x1
    axes.text(end + 1.6, y + height - 2.65, note, size=11, color=MUTED, va="center")


def box(x, y, width, height, color, title, *lines):
    """A component: bold title, then a few plain lines."""
    panel(x, y, width, height, "white", color, linewidth=1.1)
    step = 2.35
    top = y + height / 2 + step * len(lines) / 2
    axes.text(
        x + width / 2, top, title, size=11.5, weight="bold", color=INK, ha="center", va="center"
    )
    for row, line in enumerate(lines, start=1):
        axes.text(
            x + width / 2, top - row * step, line, size=10.5, color=MUTED, ha="center", va="center"
        )


def arrow(start, end, label="", side="left", both=False):
    style = "<|-|>" if both else "-|>"
    axes.add_patch(
        FancyArrowPatch(start, end, arrowstyle=style, mutation_scale=13, color=LINE, linewidth=1.6)
    )
    if label:
        offset, align = (-1, "right") if side == "left" else (1, "left")
        middle = (start[1] + end[1]) / 2
        axes.text(start[0] + offset, middle, label, size=10.5, color=INK, ha=align, va="center")


# ---- Browser: the study, step by step --------------------------------------
layer(66.5, 15.5, BLUE, "Browser", "ten HTML pages, plain JavaScript")
STEPS = [
    ("Consent",),
    ("Part I", "FHDR questions"),
    ("Rate", "Part I"),
    ("Part II", "pick 2–7 attributes"),
    ("Part II", "UH-Random questions"),
    ("Compare", "both results"),
    ("Rate", "both mechanisms"),
]
WIDTHS = [9.5, 14, 9.5, 17, 18.5, 12, 15]
gap = (106 - sum(WIDTHS)) / (len(STEPS) - 1)
x = 7
for number, (step, width) in enumerate(zip(STEPS, WIDTHS, strict=True)):
    box(x, 68.3, width, 7.6, BLUE, *step)
    if number:
        arrow((x - gap, 72.1), (x, 72.1))
    x += width + gap

# ---- Railway: server, engines, volume --------------------------------------
panel(2, 2, 116, 57.5, "none", GRAY, radius=1.4, linewidth=1.3, linestyle=(0, (5, 3)))
note = "Railway service: one Docker container and its volume"
axes.text(115, 57.2, note, size=11, color=MUTED, ha="right", va="center")

layer(35.5, 19.5, ORANGE, "Flask server", "one process, many threads")
box(
    7, 37.5, 35, 12.2, ORANGE,
    "Session manager", "session_id → its own engine process", "reader thread, locked stdin",
    "stops idle and replaced runs",
)  # fmt: skip
box(
    48, 37.5, 28, 12.2, ORANGE,
    "Pages and JSON API", "start, answer, poll, submit", "checks every input",
)  # fmt: skip
box(
    82, 37.5, 31, 12.2, ORANGE,
    "Results store", "one record per participant", "atomic writes", "delete needs ADMIN_TOKEN",
)  # fmt: skip
arrow((48, 43.6), (42, 43.6), both=True)
arrow((76, 43.6), (82, 43.6), both=True)

layer(5, 21, AQUA, "C++17 engines", "one process per participant", width=74)
box(
    7,
    7,
    33.5,
    13.2,
    AQUA,
    "run_web (FHDR)",
    "three-phase dimension reduction",
    "AttributeSubset on early stop",
)
box(
    43.5,
    7,
    33.5,
    13.2,
    AQUA,
    "main_uh_random (UH-Random)",
    "asks about the attributes",
    "the participant picked",
)

panel(82, 5, 33, 21, GRAY + "14", GRAY, linewidth=1.4)
axes.text(84, 23.4, "Volume", size=13.5, weight="bold", color=INK, va="center")
axes.text(93, 23.35, "mounted at /data", size=11, color=MUTED, va="center")
box(
    84,
    7,
    29,
    13.2,
    GRAY,
    "user_feedback.json",
    "ratings and preferences,",
    "answers logged by FHDR",
)

# ---- Connections -----------------------------------------------------------
arrow((62, 66.5), (62, 55), both=True)
axes.text(
    63.2, 63, "JSON over HTTP, polled while the engine works", size=10.5, color=INK, va="center"
)
arrow((20, 37.5), (20, 26), "stdin: answers", side="right")
arrow((38, 26), (38, 37.5))
axes.text(39.2, 31.75, "stdout: questions and final result", size=10.5, color=INK, va="center")
arrow((79, 13.6), (82, 13.6))
arrow((97.5, 37.5), (97.5, 26), "JSON", side="right")

figure.savefig(OUTPUT, facecolor="white")
print(f"wrote {OUTPUT.name}")
