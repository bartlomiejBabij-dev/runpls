"""A pretend computer and throwaway repositories, so that tests behave the same everywhere."""

from __future__ import annotations

import json
import tempfile
import unittest
from collections.abc import Mapping, Sequence
from pathlib import Path
from unittest import mock

from runpls import model
from runpls.checks.common import Check
from runpls.machine import Machine, Output
from runpls.model import Result, Status
from runpls.repo import Repo

OK, WARN, FAIL = Status.OK, Status.WARN, Status.FAIL
Files = Mapping[str, "str | bytes | dict"]


class FakeMachine(Machine):
    """A computer that has only `tools`, given as {command: what it prints as its version}.

    `answers` maps whole command lines to an Output, for questions other than the version.
    `ports` maps the ports that something listens on to the name of that something.
    """

    def __init__(
        self,
        tools: Mapping[str, str] | None = None,
        *,
        answers: Mapping[str, Output] | None = None,
        ports: Mapping[int, str] | None = None,
        env: Mapping[str, str] | None = None,
        os_name: str = "linux",
        home: Path = Path("/nowhere"),
    ) -> None:
        super().__init__(env=env or {}, home=home)
        self.os = os_name
        self.tools = tools or {}
        self.answers = answers or {}
        self.ports = ports or {}
        self.asked: list[str] = []

    def which(self, command: str) -> str:
        return f"/usr/bin/{command}" if command in self.tools else ""

    def _execute(self, argv: Sequence[str], cwd: Path, timeout: float) -> Output:
        line = " ".join(argv)
        self.asked.append(line)
        if line in self.answers:
            return self.answers[line]
        if argv[0] in self.tools:
            return Output(0, self.tools[argv[0]], "")
        return Output(127, "", f"{argv[0]}: command not found")

    def listening(self, port: int) -> bool:
        return port in self.ports

    def port_owner(self, port: int) -> str:
        return self.ports.get(port, "")


class RepoTestCase(unittest.TestCase):
    maxDiff = None
    windows = False  # commands look different there, wherever the tests themselves run

    def setUp(self) -> None:
        pretend = mock.patch.object(model, "WINDOWS", self.windows)
        pretend.start()
        self.addCleanup(pretend.stop)

    def folder(self, files: Files | None = None) -> Path:
        """Create a folder called `demo` with the given files. Dicts are written as JSON."""
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name).resolve() / "demo"
        root.mkdir()
        self.write(root, files or {})
        return root

    def write(self, root: Path, files: Files) -> None:
        for path, content in files.items():
            file = root / path
            file.parent.mkdir(parents=True, exist_ok=True)
            if isinstance(content, dict):
                content = json.dumps(content)
            file.write_bytes(content if isinstance(content, bytes) else content.encode())

    def run_check(
        self, check: Check, files: Files, machine: Machine | None = None
    ) -> dict[str, Result]:
        """Run one check and return its results by name."""
        repo = Repo(self.folder(files))
        return {result.name: result for result in check.run(repo, machine or FakeMachine())}

    def assertResult(
        self, result: Result, status: Status, message: str = "", fix: str | None = None
    ) -> None:
        self.assertIs(result.status, status, result)
        self.assertIn(message, result.message)
        if fix is not None:
            self.assertEqual(result.fix.text if result.fix else "", fix)
