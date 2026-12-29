"""Shared by the checks that compare an installed version with a declared one."""

from __future__ import annotations

from collections.abc import Iterable, Iterator, Sequence
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Callable

from ..machine import Machine, Tool
from ..model import Area, Fix, Result, Status
from ..recipes import install
from ..repo import Repo, join
from ..versions import Range, parse_version

# How many leading numbers name a release line: 22 for Node.js, but 3.12 for Python.
_LINES = {"node": 1, "npm": 1, "pnpm": 1, "yarn": 1, "bun": 1, "java": 1}

# mise stands in for the tools it manages, and passes on its own troubles.
_MISE_CURES = {
    "not trusted": "mise trust && mise install",
    "not installed for shim": "mise install",
}


def _nothing(repo: Repo, machine: Machine) -> Iterator[str]:
    return iter(())


@dataclass(frozen=True)
class Check:
    """One topic runpls knows about.

    `run` yields nothing when the topic does not apply to the repo. `start` and `test`
    yield the commands that launch the project and, failing that, exercise it.
    """

    title: str
    run: Callable[[Repo, Machine], Iterable[Result]]
    start: Callable[[Repo, Machine], Iterable[str]] = _nothing
    test: Callable[[Repo, Machine], Iterable[str]] = _nothing
    is_stack: bool = True  # whether the title says something about what the repo is made of


@dataclass(frozen=True)
class Need:
    """One version constraint and the place that declares it.

    A pin (`.nvmrc`) names the version the maintainers use, while a range (`engines.node`)
    names the versions they support. So a pin leaves some room: a later release of the same
    line is fine, and a newer line deserves no more than a warning.
    """

    text: str
    source: str
    pin: bool = False
    dialect: str = "npm"

    @property
    def range(self) -> Range | None:
        return Range.parse(self.text, self.dialect)


def judge(name: str, tool: Tool, needs: Sequence[Need], fix: Fix, source: str = "") -> Result:
    """Compare what is installed with everything the repo asks for."""
    understood = [need for need in needs if need.range is not None]
    # Ranges first: they are the promise, pins are the habit.
    understood.sort(key=lambda need: need.pin)
    headline = understood[0] if understood else None
    wanted = f", needs {headline.text}" if headline else ""
    source = headline.source if headline else source

    if not tool.found:
        return Result(Area.TOOLS, name, Status.FAIL, f"not installed{wanted}", source, fix)
    if tool.error:
        fix = next((Fix(cure) for sign, cure in _MISE_CURES.items() if sign in tool.error), fix)
        message = f"installed, but does not start: {tool.error}"
        return Result(Area.TOOLS, name, Status.FAIL, message, source, fix)

    version = parse_version(tool.version)
    if version is None or headline is None:
        return Result(Area.TOOLS, name, Status.OK, tool.version or "installed", source)

    supported = False
    for need in understood:
        allowed = need.range
        assert allowed is not None
        if allowed.allows(version):
            supported = supported or not need.pin
            continue
        if not need.pin:
            message = f"{tool.version}, needs {need.text}"
            return Result(Area.TOOLS, name, Status.FAIL, message, need.source, fix)
        padded = (*version, 0, 0)[:3]
        older = padded < allowed.floor[:3]
        depth = _LINES.get(name, 2)
        same_line = padded[:depth] == allowed.floor[:depth]
        if same_line and not older:
            continue
        blocks = older and not same_line and not supported
        message = f"{tool.version}, but this repo is developed with {need.text}"
        status = Status.FAIL if blocks else Status.WARN
        return Result(Area.TOOLS, name, status, message, need.source, fix)
    verb = "repo uses" if headline.pin else "needs"
    message = f"{tool.version} ({verb} {headline.text})"
    return Result(Area.TOOLS, name, Status.OK, message, headline.source)


def suggest(needs: Iterable[Need], candidates: Sequence[str] = ()) -> str:
    """The release line that satisfies every need, preferably one of the `candidates`."""
    ranges = [need.range for need in sorted(needs, key=lambda need: not need.pin)]
    understood = [allowed for allowed in ranges if allowed is not None]
    if not understood:
        return candidates[0] if candidates else ""
    for candidate in candidates:
        if all(allowed.suggest([candidate]) == candidate for allowed in understood):
            return candidate
    return understood[0].suggest(candidates)


def where_to_ask(repo: Repo, directory: str) -> Path | None:
    """The folder in which to ask a runtime for its version: version managers go by it.

    If .tool-versions says `path:`, asdf would start a program from the repository. Then it
    is not the place to ask, and the default, which is the home folder, has to do.
    """
    folders = (directory, *map(str, PurePosixPath(directory).parents))
    if any("path:" in repo.text(join(folder, ".tool-versions")) for folder in folders):
        return None
    return repo.root / directory


def install_for(
    machine: Machine, tool: str, needs: Iterable[Need], candidates: Sequence[str] = ()
) -> Fix:
    return install(machine, tool, suggest(needs, candidates))


def summarize(items: Sequence[str], limit: int = 4) -> str:
    """`a, b, c, d and 3 more`"""
    if len(items) <= limit:
        return ", ".join(items)
    return f"{', '.join(items[:limit])} and {len(items) - limit} more"


def plural(count: int, noun: str) -> str:
    return f"{count} {noun}" if count == 1 else f"{count} {noun}s"
