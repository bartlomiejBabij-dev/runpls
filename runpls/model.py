"""The vocabulary every check speaks: what was found, how bad it is, how to fix it."""

from __future__ import annotations

import enum
import os
import re
import shlex
from dataclasses import dataclass

Step = tuple[str, ...]

WINDOWS = os.name == "nt"
# Even between double quotes, at least one shell on Windows gives these a meaning.
_NEVER_LITERAL = re.compile('[\x00-\x1f"$`%!\u201c-\u201e]')


class Status(enum.Enum):
    OK = "ok"
    WARN = "warn"  # it may run, but this deserves a look
    FAIL = "fail"  # it will not run until this is fixed


class Area(enum.IntEnum):
    """What a result is about. The order doubles as the order of a sensible setup."""

    SOURCE = 0  # submodules, Git LFS files
    TOOLS = 1  # runtimes and package managers
    CONFIG = 2  # environment variables
    PACKAGES = 3  # installed dependencies
    SERVICES = 4  # containers, databases, ports


def shell_join(step: Step) -> str:
    """A command to paste into a shell, harmless whatever a repository calls its folders."""
    return " ".join(map(_quote_for_windows, step)) if WINDOWS else shlex.join(step)


def _quote_for_windows(word: str) -> str:
    """Quote so that a word is harmless in cmd, PowerShell and Git Bash, whichever it will be.

    What cannot be quoted for all of them becomes a `?`, which `cd` takes for any character.
    """
    if re.fullmatch(r"[\w+=:./\\~-]+", word, re.ASCII):
        return word
    return f'"{_NEVER_LITERAL.sub("?", word)}"'


def in_folder(folder: str, command: str) -> str:
    """Make a command that belongs into `folder` work from the root of the repository."""
    return command if folder == "." else f"{shell_join(('cd', folder))} && {command}"


@dataclass(frozen=True)
class Fix:
    """A remedy. `text` is shown to the user, `steps` is what `--fix` may execute.

    A fix without steps is advice only. That is deliberate for everything that reaches
    outside the repository, such as installing a runtime or starting a container.
    """

    text: str
    steps: tuple[Step, ...] = ()
    cwd: str = "."
    is_command: bool = True  # False when `text` is an instruction for a human

    @classmethod
    def advice(cls, text: str) -> Fix:
        return cls(text, is_command=False)

    @classmethod
    def run(cls, *steps: Step, cwd: str = ".") -> Fix:
        return cls(in_folder(cwd, " && ".join(map(shell_join, steps))), steps, cwd)


@dataclass(frozen=True)
class Result:
    area: Area
    name: str
    status: Status
    message: str
    source: str = ""  # the file that made us look
    fix: Fix | None = None
    setup: bool = False  # a step every fresh clone needs, not a flaw of this machine


@dataclass(frozen=True)
class Report:
    name: str
    stacks: tuple[str, ...]
    results: tuple[Result, ...]
    next: tuple[str, ...]  # commands that start (or at least test) the project
    clone_url: str = ""  # set when the repo was inspected without cloning it

    @property
    def findings(self) -> tuple[Result, ...]:
        """The results that say something about this machine.

        A repo that is not even cloned cannot have its packages installed, so there the
        setup steps are no findings but part of the way to get the project running.
        """
        return tuple(result for result in self.results if not (self.clone_url and result.setup))

    def count(self, status: Status) -> int:
        return sum(1 for result in self.findings if result.status is status)

    @property
    def verdict(self) -> str:
        if self.count(Status.FAIL):
            return "blocked"
        return "warnings" if self.count(Status.WARN) else "ready"
