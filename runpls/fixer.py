"""Carry out the fixes that stay inside the repository."""

from __future__ import annotations

import os
import re
import shutil
import subprocess
from collections.abc import Callable
from pathlib import Path

from .machine import Machine
from .model import Fix, Report, Status, Step, shell_join
from .parsers import parse_dotenv

STDERR = 2


class FixFailed(Exception):
    pass


def automatic_fixes(report: Report) -> list[Fix]:
    """The distinct fixes that may run unattended, in the order they should run."""
    fixes = (result.fix for result in report.results if result.status is not Status.OK)
    return list(dict.fromkeys(fix for fix in fixes if fix and fix.steps))


def apply(fix: Fix, root: Path, machine: Machine) -> None:
    """Run every step of a fix. Raises FixFailed with a reason worth showing."""
    folder = root / fix.cwd
    for step in fix.steps:
        try:
            native = _NATIVE.get(step[0])
            if native:
                source, target, *names = step[1:]
                native(_inside(root, folder / source), _inside(root, folder / target), *names)
            else:
                _execute(step, folder, machine)
        except OSError as error:
            raise FixFailed(f"{error.strerror or error}: {error.filename or step[0]}") from error


def _execute(step: Step, folder: Path, machine: Machine) -> None:
    is_local = "/" in step[0] or "\\" in step[0]
    program = str(folder / step[0]) if is_local else machine.which(step[0])
    if not program or (is_local and not os.path.exists(program)):
        raise FixFailed(f"{step[0]} is not installed yet")
    # Everything but the report goes to stderr, so that --json stays readable for programs.
    done = subprocess.run([program, *step[1:]], cwd=folder, env=machine.env, stdout=STDERR)
    code = done.returncode
    if code:
        raise FixFailed(f"{shell_join(step)} exited with code {code}")


def _inside(root: Path, path: Path) -> Path:
    """The file behind `path`, unless a link leads out of the repository."""
    file = path.resolve()
    if root.resolve() not in file.parents:
        raise FixFailed(f"{path.name} is a link to {file}, outside of this project")
    return file


def _copy(source: Path, target: Path) -> None:
    """Copy a template without ever overwriting what is there."""
    with open(source, "rb") as original, open(target, "xb") as copy:
        shutil.copyfileobj(original, copy)


def _add_variables(source: Path, target: Path, *names: str) -> None:
    """Append variables from a template, minding a last line without a line break."""
    current = _read(target) if target.exists() else ""
    present = parse_dotenv(current)
    wanted = "|".join(name for name in names if name not in present)
    definition = re.compile(rf"\s*(?:export\s+)?(?:{wanted})\s*=")
    lines = [line for line in _read(source).splitlines() if wanted and definition.match(line)]
    if lines:
        glue = "\n" if current and not current.endswith("\n") else ""
        with open(target, "a", encoding="utf-8", errors="surrogateescape") as file:
            file.write(glue + "\n".join(lines) + "\n")


def _read(file: Path) -> str:
    """The text of a file. Bytes that are not UTF-8 survive being written again."""
    return file.read_text(encoding="utf-8-sig", errors="surrogateescape")


_NATIVE: dict[str, Callable[..., None]] = {"cp": _copy, "add-variables": _add_variables}
