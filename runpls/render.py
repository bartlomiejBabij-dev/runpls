"""Turn a Report into something to read, for people or for programs."""

from __future__ import annotations

import json
import re
import shutil
from collections.abc import Iterator
from dataclasses import dataclass
from typing import TextIO

from . import __version__
from .checks.common import plural
from .model import Report, Result, Status

_COLORS = {Status.OK: "32", Status.WARN: "33", Status.FAIL: "31"}
_SYMBOLS = {Status.OK: "✓", Status.WARN: "!", Status.FAIL: "✗"}
_PLAIN_SYMBOLS = {Status.OK: "+", Status.WARN: "!", Status.FAIL: "x"}
_MAX_NAME_WIDTH = 18


def clean(text: str) -> str:
    """Drop control characters, so that file contents cannot send commands to a terminal."""
    return re.sub(r"[\x00-\x1f\x7f-\x9f\u202a-\u202e\u2066-\u2069]+", " ", text).strip()


@dataclass(frozen=True)
class Style:
    color: bool
    unicode: bool
    width: int

    @classmethod
    def for_stream(cls, stream: TextIO, env: dict[str, str], color: bool = True) -> Style:
        wants_color = "NO_COLOR" not in env and env.get("TERM") != "dumb"
        is_terminal = stream.isatty() or bool(env.get("FORCE_COLOR"))
        try:
            "✓✗→".encode(stream.encoding or "ascii")
        except (UnicodeEncodeError, LookupError):
            unicode = False
        else:
            unicode = True
        width = shutil.get_terminal_size((100, 24)).columns
        return cls(color and wants_color and is_terminal, unicode, max(width, 40))

    def paint(self, text: str, code: str) -> str:
        return f"\x1b[{code}m{text}\x1b[0m" if self.color and text else text

    def symbol(self, status: Status) -> str:
        symbols = _SYMBOLS if self.unicode else _PLAIN_SYMBOLS
        return self.paint(symbols[status], f"1;{_COLORS[status]}")

    @property
    def arrow(self) -> str:
        return "→" if self.unicode else "->"


def render_text(report: Report, style: Style, *, quiet: bool = False) -> str:
    """The full report, or in quiet mode just the problems, which may be nothing at all."""
    results = [r for r in report.findings if not (quiet and r.status is Status.OK)]
    lines = list(_result_lines(results, style))
    if not quiet:
        lines = ["", _headline(report, style), "", *lines, *([""] if lines else [])]
        lines += [*_verdict(report, results, style), ""]
    return "\n".join(lines) + "\n" if lines else ""


def _headline(report: Report, style: Style) -> str:
    stacks = ", ".join(report.stacks)
    return f"  {style.paint(clean(report.name), '1')}  {style.paint(stacks, '2')}".rstrip()


def _result_lines(results: list[Result], style: Style) -> Iterator[str]:
    names = [clean(result.name) for result in results]
    column = min(max(map(len, names), default=0), _MAX_NAME_WIDTH)
    indent = " " * (column + 6)
    for name, result in zip(names, results):
        message = clean(result.message)
        line = f"  {style.symbol(result.status)} {name:<{column}}  {message}"
        source = f"({clean(result.source)})" if result.source else ""
        # The source is there to be looked up, so leave it out where it is obvious already.
        shown = f"{result.name} {result.message} {result.fix.text if result.fix else ''}"
        is_news = result.source.rpartition("/")[2] not in shown
        if result.status is not Status.OK and source and is_news:
            plain_length = 4 + max(column, len(name)) + 2 + len(message) + 1 + len(source)
            separator = " " if plain_length <= style.width else f"\n{indent}"
            line += separator + style.paint(source, "2")
        yield line
        if result.fix and result.status is not Status.OK:
            code = "36" if result.fix.is_command else "2"
            yield f"{indent}{style.arrow} {style.paint(clean(result.fix.text), code)}"


def _verdict(report: Report, shown: list[Result], style: Style) -> Iterator[str]:
    fails = sum(1 for result in shown if result.status is Status.FAIL)
    warnings = sum(1 for result in shown if result.status is Status.WARN)
    if report.clone_url:
        yield from _remote_verdict(report, fails, warnings, style)
        return

    if fails:
        tail = f", {plural(warnings, 'warning')}" if warnings else ""
        verdict = f"Not yet: {plural(fails, 'blocker')}{tail}."
    elif warnings:
        verdict = f"It should run. {plural(warnings, 'warning')} to look at."
    else:
        verdict = "Good to go."
    status = Status.FAIL if fails else Status.WARN if warnings else Status.OK
    yield f"  {style.symbol(status)} {style.paint(verdict, '1')}"

    fixable = sum(1 for result in shown if _is_automatic(result))
    if fixable:
        command = style.paint("runpls --fix", "36")
        share = "that" if fixable == fails + warnings else f"{fixable} of them"
        yield f"    {command} can take care of {share}."
    if report.next:
        yield ""
        yield "  Then start it with:" if fails else "  Start it with:"
        yield from (f"    {style.paint(clean(command), '36')}" for command in report.next)


def _is_automatic(result: Result) -> bool:
    return result.status is not Status.OK and bool(result.fix and result.fix.steps)


def _remote_verdict(report: Report, fails: int, warnings: int, style: Style) -> Iterator[str]:
    if fails:
        verdict = f"Not on this machine yet: {plural(fails, 'blocker')}."
    else:
        verdict = "This machine can run it."
    status = Status.FAIL if fails else Status.WARN if warnings else Status.OK
    yield f"  {style.symbol(status)} {style.paint(verdict, '1')}"
    yield ""
    yield "  To get it running:"
    for step in setup_steps(report):
        yield f"    {style.paint(clean(step), '2' if step.startswith('#') else '36')}"


def setup_steps(report: Report) -> list[str]:
    """The way from nothing to a running project, for a repo that is not cloned yet."""
    folder = report.name.rpartition("/")[2]
    steps = [f"git clone {report.clone_url} && cd {folder}"]
    for result in report.results:
        if result.setup and result.fix:
            steps.append(result.fix.text if result.fix.is_command else f"# {result.fix.text}")
    return [*steps, *report.next]


def render_json(report: Report) -> str:
    document = {
        "schema": 1,
        "runpls": __version__,
        "repo": report.name,
        "verdict": report.verdict,
        "stacks": report.stacks,
        "results": [_as_dict(result) for result in report.results],
        "start": report.next,
    }
    if report.clone_url:
        document["setup"] = setup_steps(report)
    return json.dumps(document, indent=2) + "\n"


def _as_dict(result: Result) -> dict[str, object]:
    entry: dict[str, object] = {
        "name": result.name,
        "area": result.area.name.lower(),
        "status": result.status.value,
        "message": result.message,
        "source": result.source,
    }
    if result.fix and result.status is not Status.OK:
        entry["fix"] = {
            "text": result.fix.text,
            "is_command": result.fix.is_command,
            "automatic": bool(result.fix.steps),
        }
    return entry
