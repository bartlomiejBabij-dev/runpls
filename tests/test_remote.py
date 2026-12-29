import shutil
import subprocess
import unittest
from pathlib import Path
from unittest import mock

from runpls import remote
from runpls.machine import Machine, Output
from runpls.remote import RemoteError, inspect, parse_target
from runpls.scan import scan
from tests.helpers import FakeMachine, RepoTestCase


class TargetTest(unittest.TestCase):
    def test_understands_what_people_paste(self) -> None:
        flask = ("pallets/flask", "https://github.com/pallets/flask")
        for target, expected in (
            ("pallets/flask", flask),
            ("https://github.com/pallets/flask", flask),
            ("https://github.com/pallets/flask.git", flask),
            ("https://github.com/pallets/flask/?tab=readme-ov-file#readme", flask),
            ("https://gitlab.com/a/b/c.git", ("b/c", "https://gitlab.com/a/b/c.git")),
            (
                "git@github.com:pallets/flask.git",
                ("pallets/flask", "git@github.com:pallets/flask.git"),
            ),
            ("ssh://git@host/x/y", ("x/y", "ssh://git@host/x/y")),
        ):
            with self.subTest(target):
                self.assertEqual(parse_target(target), expected)

    def test_rejects_the_rest(self) -> None:
        for target in (
            "missing-folder",
            "a/b/c",
            "--upload-pack=touch x",
            "ext::sh -c id",
            "file:///etc",
            "https://github.com/pallets/flask/tree/main/src",
        ):
            with self.subTest(target), self.assertRaises(RemoteError):
                parse_target(target)

    def test_explains_failures(self) -> None:
        for error, expected in (
            ("fatal: repository 'x' not found", "does not exist or is private"),
            ("fatal: could not read Username for 'x'", "does not exist or is private"),
            ("fatal: unable to access: Could not resolve host: github.com", "no connection"),
            ("fatal: odd", "fatal: odd"),
        ):
            machine = mock.Mock(run=mock.Mock(return_value=Output(128, "", error)))
            raises = self.assertRaisesRegex(RemoteError, expected)
            with self.subTest(error), raises, inspect("a/b", machine):
                self.fail("there is nothing to inspect")

    def test_needs_git(self) -> None:
        with self.assertRaisesRegex(RemoteError, "git is needed"), inspect("a/b", FakeMachine()):
            self.fail("there is nothing to inspect")


@unittest.skipUnless(shutil.which("git"), "needs git")
class InspectTest(RepoTestCase):
    def test_reads_manifests_and_knows_about_everything_else(self) -> None:
        root = self.folder(
            {
                "package.json": {"scripts": {"dev": "x"}, "dependencies": {"a": "1"}},
                "api/pyproject.toml": '[project]\nname = "api"\ndependencies = ["a"]',
                "api/src/huge.bin": b"\x00" * 1000,
                ".env.example": "A=1\n",
            }
        )
        self.git(root, "init", "--quiet")
        self.git(root, "config", "uploadpack.allowFilter", "true")
        self.git(root, "add", "--all")
        identity = ("-c", "user.name=t", "-c", "user.email=t@example.com")
        self.git(root, *identity, "-c", "commit.gpgsign=false", "commit", "--quiet", "-m", "x")

        parsed = mock.patch.object(remote, "parse_target", return_value=("a/demo", root.as_uri()))
        with parsed, inspect("a/demo", Machine()) as repo:
            folder = Path(repo.root)
            self.assertTrue(repo.has("api/src/huge.bin"))
            self.assertFalse((folder / "api/src/huge.bin").exists())
            self.assertIn("dependencies", repo.text("api/pyproject.toml"))
            report = scan(repo, Machine())
        self.assertFalse(folder.exists())
        self.assertEqual(report.stacks, ("Node.js", "Python"))
        setup = [result.name for result in report.results if result.setup]
        self.assertEqual(setup, [".env", "node_modules", "api/.venv"])

    def git(self, root: Path, *args: str) -> None:
        subprocess.run(["git", "-C", str(root), *args], check=True, capture_output=True)


if __name__ == "__main__":
    unittest.main()
