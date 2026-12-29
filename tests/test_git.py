import os
import unittest

from runpls.checks.git import CHECK
from runpls.repo import Repo
from tests.helpers import FAIL, OK, WARN, FakeMachine, RepoTestCase

MODULES = (
    '[submodule "lib"]\n\tpath = lib\n\turl = ../lib\n[submodule "b"]\n\tpath = third_party/b\n'
)
POINTER = "version https://git-lfs.github.com/spec/v1\noid sha256:1\nsize 12\n"
ATTRIBUTES = "*.psd filter=lfs diff=lfs merge=lfs -text\nassets/** filter=lfs -text\n*.txt text\n"


class SubmoduleTest(RepoTestCase):
    def test_not_fetched(self) -> None:
        files = {".git/HEAD": "", ".gitmodules": MODULES, "lib/README": ""}
        result = self.run_check(CHECK, files)["submodules"]
        self.assertResult(result, FAIL, "1 of 2 not fetched: third_party/b")
        self.assertEqual(
            result.fix.steps, (("git", "submodule", "update", "--init", "--recursive"),)
        )

    def test_in_place(self) -> None:
        files = {".gitmodules": MODULES, "lib/README": "", "third_party/b/README": ""}
        self.assertIs(self.run_check(CHECK, files)["submodules"].status, OK)

    def test_an_archive_cannot_fetch_them(self) -> None:
        result = self.run_check(CHECK, {".gitmodules": MODULES})["submodules"]
        self.assertFalse(result.fix.is_command)
        self.assertEqual(result.fix.steps, ())


class LfsTest(RepoTestCase):
    def test_pointers(self) -> None:
        files = {
            ".gitattributes": ATTRIBUTES,
            "design/logo.psd": POINTER,
            "assets/models/a.bin": POINTER,
            "notes.txt": POINTER,
        }
        message = "2 files not downloaded, only pointers: assets/models/a.bin, design/logo.psd"
        with_lfs = FakeMachine({"git-lfs": "git-lfs/3.4.0"})
        result = self.run_check(CHECK, files, with_lfs)["Git LFS"]
        self.assertResult(result, FAIL, message, "git lfs install --local && git lfs pull")
        without = self.run_check(CHECK, files, FakeMachine({"brew": "4"}))["Git LFS"]
        self.assertResult(without, FAIL, fix="brew install git-lfs && git lfs pull")
        self.assertEqual(without.fix.steps, ())

    def test_real_files(self) -> None:
        files = {".gitattributes": ATTRIBUTES, "logo.psd": b"8BPS\x00"}
        self.assertIs(self.run_check(CHECK, files)["Git LFS"].status, OK)

    @unittest.skipUnless(hasattr(os, "mkfifo"), "needs named pipes")
    def test_does_not_wait_for_a_pipe(self) -> None:
        root = self.folder({".gitattributes": ATTRIBUTES})
        os.mkfifo(root / "logo.psd")
        self.assertIs(next(CHECK.run(Repo(root), FakeMachine())).status, OK)

    def test_warns_before_cloning_without_lfs(self) -> None:
        root = self.folder({".gitattributes": ATTRIBUTES})
        repo = Repo(root, clone_url="https://example.com/x")
        results = list(CHECK.run(repo, FakeMachine()))
        self.assertEqual([(result.name, result.status) for result in results], [("git-lfs", WARN)])
        self.assertEqual(list(CHECK.run(repo, FakeMachine({"git-lfs": "3"}))), [])


if __name__ == "__main__":
    unittest.main()
