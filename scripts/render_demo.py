#!/usr/bin/env python3
"""Draw docs/demo.svg, the animated terminal in the README, from what runpls really prints.

The project and the computer in it are made up, everything else is the program itself:
run this again after changing any wording, and the picture is up to date.
"""

from __future__ import annotations

import json
import re
import sys
import tempfile
from html import escape
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from runpls.machine import Output  # noqa: E402
from runpls.render import Style, render_text  # noqa: E402
from runpls.repo import Repo  # noqa: E402
from runpls.scan import scan  # noqa: E402
from tests.helpers import FakeMachine  # noqa: E402

FILES = {
    "package.json": json.dumps(
        {
            "scripts": {"dev": "next dev"},
            "engines": {"node": ">=24"},
            "dependencies": {"next": "16"},
        }
    ),
    "pnpm-lock.yaml": "",
    ".env.example": "DATABASE_URL=postgres://localhost/shop\nSTRIPE_KEY=<your key>\nPORT=3000\n",
    "compose.yaml": "services: {}",
}
COMPOSE = {
    "services": {
        "db": {"ports": [{"published": "5432"}]},
        "mail": {"ports": [{"published": "8025"}]},
    }
}

COLORS = {"1": "#f0f6fc", "2": "#7d8590", "32": "#3fb950", "33": "#d29922", "31": "#f85149"}
COLORS["36"] = "#79c0ff"
TEXT = "#c9d1d9"
FONT, CELL, LINE = 14, 8.4, 21  # font size, width of a character and height of a line
LEFT, TOP, WIDTH = 24, 78, 800
COMMAND = "runpls"
CYCLE = 14.0  # seconds until the animation starts over


def demo_output() -> str:
    with tempfile.TemporaryDirectory() as folder:
        root = Path(folder).resolve() / "shop"
        root.mkdir()
        for name, content in FILES.items():
            (root / name).write_text(content, encoding="utf-8")
        nvm = Path(folder, "nvm.sh")
        nvm.touch()
        machine = FakeMachine(
            {"node": "v22.21.0", "pnpm": "10.28.0", "docker": "Docker version 29.1.0"},
            answers={
                "docker version --format {{.Server.Version}}": Output(0, "29.1.0", ""),
                f"docker compose -f {root / 'compose.yaml'} config --format json": Output(
                    0, json.dumps(COMPOSE), ""
                ),
            },
            ports={8025: "mailpit (pid 4711)"},
            env={"NVM_DIR": folder},
        )
        report = scan(Repo(root), machine)
    return render_text(report, Style(color=True, unicode=True, width=90))


def segments(line: str) -> list[tuple[int, str, str, bool]]:
    """Split a line at color codes and wide gaps into (column, text, color, bold)."""
    found = []
    column, color, bold = 0, TEXT, False
    for part in re.split(r"(\x1b\[[\d;]*m)", line):
        if part.startswith("\x1b["):
            codes = part[2:-1].split(";")
            color = next((COLORS[code] for code in reversed(codes) if code in COLORS), TEXT)
            bold = "1" in codes
            continue
        for word in re.finditer(r"\S+(?: \S+)*", part):  # SVG would collapse the wide gaps
            found.append((column + word.start(), word[0], color, bold))
        column += len(part)
    return found


def draw(output: str) -> str:
    lines = output.strip("\n").split("\n")
    height = TOP + LINE * (len(lines) + 1) + 26
    body, styles = [], []

    def text(column: float, row: int, content: str, color: str, bold: bool = False) -> str:
        # A fixed length keeps the columns straight, whatever font the reader has.
        weight = ' font-weight="600"' if bold else ""
        return (
            f'<text x="{LEFT + column * CELL:.1f}" y="{TOP + row * LINE}" fill="{color}"{weight} '
            f'textLength="{len(content) * CELL:.1f}">{escape(content)}</text>'
        )

    def appear(moment: float) -> str:
        """The class of something that shows up `moment` seconds into the cycle."""
        name = f"a{len(styles)}"
        start = moment / CYCLE * 100
        styles.append(
            f".{name}{{animation:{name} {CYCLE:g}s step-end infinite}}"
            f"@keyframes {name}{{0%{{opacity:0}}{start:.2f}%{{opacity:1}}}}"
        )
        return name

    body.append(text(0, 0, "$", COLORS["32"], True))
    for index, letter in enumerate(COMMAND):
        group = text(2 + index, 0, letter, COLORS["1"], True)
        body.append(f'<g class="{appear(0.6 + 0.11 * index)}">{group}</g>')
    moment = 1.7
    for row, line in enumerate(lines, start=2):
        parts = "".join(text(*(part[0], row), *part[1:]) for part in segments(line))
        if parts:
            body.append(f'<g class="{appear(moment)}">{parts}</g>')
            moment += 0.17

    dots = "".join(
        f'<circle cx="{24 + 20 * index}" cy="24" r="6" fill="{color}"/>'
        for index, color in enumerate(("#ff5f57", "#febc2e", "#28c840"))
    )
    label = "runpls lists what keeps a project from running, each line with the command that helps"
    return f"""\
<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {WIDTH} {height}" width="{WIDTH}" \
height="{height}" role="img" aria-label="{label}">
<title>{label}</title>
<style>
text{{font:{FONT}px ui-monospace,SFMono-Regular,Menlo,Consolas,"DejaVu Sans Mono",monospace}}
{chr(10).join(styles)}
@media (prefers-reduced-motion:reduce){{*{{animation:none!important}}}}
</style>
<rect width="{WIDTH}" height="{height}" rx="10" fill="#0d1117"/>
<rect x=".5" y=".5" width="{WIDTH - 1}" height="{height - 1}" rx="9.5" fill="none" \
stroke="#30363d"/>
{dots}
{chr(10).join(body)}
</svg>
"""


if __name__ == "__main__":
    target = ROOT / "docs" / "demo.svg"
    target.parent.mkdir(exist_ok=True)
    target.write_text(draw(demo_output()), encoding="utf-8")
    print(f"{target} ({target.stat().st_size // 1024} KB)")
