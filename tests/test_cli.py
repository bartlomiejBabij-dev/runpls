"""End to end: the real program, in a real process, on real files."""

import json
import os
import subprocess
import sys
import unittest
from pathlib import Path

from runpls import __version__
from tests.helpers import Files, RepoTestCase

SOURCE = Path(__file__).resolve().parent.parent
READY = {"go.work": "", ".env.example": "A=1\n", ".env": "A=1\n"}
TOOLS = {
    "go": "echo go version go1.99.0",
    "node": "echo v99.0.0",
    "npm": """
        case $1 in
            --version) echo 99.0.0 ;;
            install) mkdir -p node_modules/a && echo added 1 package ;;
        esac
    """,
}


class CliTest(RepoTestCase):
    def runpls(
        self,
        *args: str,
        files: "Files | None" = None,
        cwd: "Path | None" = None,
        **extra: "str | None",
    ) -> "subprocess.CompletedProcess[str]":
        """Run the command on a computer whose tools are always recent enough."""
        root = cwd or self.folder(files)
        tools = self.folder({name: f"#!/bin/sh\n{script}\n" for name, script in TOOLS.items()})
        for tool in tools.iterdir():
            tool.chmod(0o755)
        env = {
            **os.environ,
            "PYTHONPATH": str(SOURCE),
            "PATH": os.pathsep.join((str(tools), os.environ["PATH"])),
            "PYTHONIOENCODING": "utf-8",
            "TERM": "xterm",
            "NO_COLOR": "1",
            **extra,
        }
        return subprocess.run(
            [sys.executable, "-m", "runpls", *args],
            cwd=root,
            env={name: value for name, value in env.items() if value is not None},
            input="",  # a pipe, because Windows takes its null device for a terminal
            capture_output=True,
            encoding="utf-8",
        )

    def test_exit_code_tells_whether_it_runs(self) -> None:
        ready = self.runpls(files=READY)
        self.assertEqual((ready.returncode, ready.stderr), (0, ""), ready.stdout)
        self.assertIn("Good to go.", ready.stdout)
        blocked = self.runpls(files={"go.work": "", ".env.example": "A=1\n"})
        self.assertEqual(blocked.returncode, 1)
        self.assertIn("cp .env.example .env", blocked.stdout)

    def test_strict_counts_warnings(self) -> None:
        files = {**READY, ".env": ""}
        self.assertEqual(self.runpls(files=files).returncode, 0)
        self.assertEqual(self.runpls("--strict", files=files).returncode, 1)

    def test_quiet_is_silent_when_all_is_well(self) -> None:
        done = self.runpls("-q", files=READY)
        self.assertEqual((done.returncode, done.stdout, done.stderr), (0, "", ""))

    def test_json(self) -> None:
        done = self.runpls("--json", files=READY)
        document = json.loads(done.stdout)
        self.assertEqual((document["verdict"], document["runpls"]), ("ready", __version__))

    def test_what_cannot_be_checked(self) -> None:
        for args, files, expected in (
            ((), {}, "nothing to check in demo"),
            (("missing",), {}, "missing is neither a folder nor a repository"),
            (("go.work",), READY, "go.work is a file, not a folder"),
            (("a/b", "--fix"), {}, "--fix needs a folder on this machine"),
            (("--yes",), READY, "--yes only makes sense together with --fix"),
        ):
            with self.subTest(args):
                done = self.runpls(*args, files=files)
                self.assertEqual(done.returncode, 2)
                self.assertIn(f"runpls: {expected}", done.stderr)

    def test_fix(self) -> None:
        root = self.folder({"go.work": "", ".env.example": "A=1\nB=2\n"})
        refused = self.runpls("--fix", cwd=root)
        self.assertEqual(refused.returncode, 2)
        self.assertIn("Add --yes", refused.stderr)
        self.assertFalse((root / ".env").exists(), "nothing happens without consent")

        fixed = self.runpls("--fix", "--yes", "--json", cwd=root)
        self.assertEqual(fixed.returncode, 0, fixed.stderr)
        self.assertIn("$ cp .env.example .env", fixed.stderr)
        self.assertEqual(json.loads(fixed.stdout)["verdict"], "ready")
        self.assertEqual((root / ".env").read_text(), "A=1\nB=2\n")

        self.assertIn("nothing here that runpls can fix", self.runpls("--fix", cwd=root).stderr)

    @unittest.skipIf(os.name == "nt", "needs shell scripts")
    def test_fix_keeps_the_output_of_programs_out_of_the_json(self) -> None:
        files = {"package.json": {"dependencies": {"a": "1"}}}
        done = self.runpls("--fix", "--yes", "--json", files=files)
        self.assertIn("added 1 package", done.stderr)
        self.assertEqual(json.loads(done.stdout)["verdict"], "ready")

    def test_works_from_a_subfolder(self) -> None:
        root = self.folder({**READY, ".git/HEAD": "", "deep/down/x": ""})
        self.assertIn("  demo  Go", self.runpls(cwd=root / "deep/down").stdout)

    def test_color_can_be_forced_and_refused(self) -> None:
        for args, expected in ((("--no-color",), False), ((), True)):
            with self.subTest(args):
                done = self.runpls(*args, files=READY, NO_COLOR=None, FORCE_COLOR="1")
                self.assertIs("\x1b[" in done.stdout, expected)

    def test_version(self) -> None:
        self.assertEqual(self.runpls("--version").stdout, f"runpls {__version__}\n")

    @unittest.skipIf(os.name == "nt", "needs a POSIX shell")
    def test_a_reader_that_hangs_up_gets_no_traceback(self) -> None:
        command = f"{sys.executable} -m runpls {self.folder(READY)} | true"
        env = {**os.environ, "PYTHONPATH": str(SOURCE)}
        done = subprocess.run(command, shell=True, env=env, capture_output=True, text=True)
        self.assertEqual(done.stderr, "")


if __name__ == "__main__":
    unittest.main()
