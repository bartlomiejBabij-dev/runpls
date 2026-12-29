import os
import sys
import unittest

from runpls.fixer import FixFailed, apply, automatic_fixes
from runpls.machine import Machine
from runpls.model import Area, Fix, Report, Result
from tests.helpers import FAIL, OK, RepoTestCase


class ApplyTest(RepoTestCase):
    def test_copies_a_template(self) -> None:
        root = self.folder({"my api/.env.example": "A=1\n"})
        apply(Fix.run(("cp", ".env.example", ".env"), cwd="my api"), root, Machine())
        self.assertEqual((root / "my api/.env").read_text(), "A=1\n")

    def test_never_overwrites(self) -> None:
        root = self.folder({".env.example": "A=1\n", ".env": "A=precious\n"})
        with self.assertRaisesRegex(FixFailed, "exists"):
            apply(Fix.run(("cp", ".env.example", ".env")), root, Machine())
        self.assertEqual((root / ".env").read_text(), "A=precious\n")

    def test_adds_variables_as_they_are_written_in_the_template(self) -> None:
        template = "A=1\nexport B='x y' # why\nBB=no\nC=3\n"
        root = self.folder({".env.example": template, ".env": "A=mine\nC=mine"})
        fix = Fix("", (("add-variables", ".env.example", ".env", "A", "B", "C"),))
        apply(fix, root, Machine())
        self.assertEqual((root / ".env").read_text(), "A=mine\nC=mine\nexport B='x y' # why\n")
        apply(fix, root, Machine())
        self.assertEqual((root / ".env").read_text().count("export B"), 1)

    @unittest.skipIf(os.name == "nt", "links need special rights on Windows")
    def test_links_do_not_lead_out_of_the_project(self) -> None:
        outside = self.folder({"profile": "A=1\n"}) / "profile"
        steps = ("cp", ".env.example", ".env"), ("add-variables", ".env.example", ".env", "B")
        for link, step in ((".env", steps[0]), (".env", steps[1]), (".env.example", steps[0])):
            with self.subTest(link=link, step=step[0]):
                root = self.folder({".env.example": "B=$(boom)\n"} if link == ".env" else {})
                (root / link).symlink_to(outside)
                with self.assertRaisesRegex(FixFailed, "outside of this project"):
                    apply(Fix("", (step,)), root, Machine())
                self.assertEqual(outside.read_text(), "A=1\n")

    @unittest.skipIf(os.name == "nt", "links need special rights on Windows")
    def test_links_within_the_project_are_fine(self) -> None:
        root = self.folder({"config/env": "A=1\n", ".env.example": "B=2\n"})
        (root / ".env").symlink_to(root / "config/env")
        apply(Fix("", (("add-variables", ".env.example", ".env", "B"),)), root, Machine())
        self.assertEqual((root / "config/env").read_text(), "A=1\nB=2\n")

    def test_files_that_are_not_utf8_stay_intact(self) -> None:
        root = self.folder({".env.example": b"B=\xb1\n", ".env": b"A=\xe9\n"})
        apply(Fix("", (("add-variables", ".env.example", ".env", "B"),)), root, Machine())
        self.assertEqual((root / ".env").read_bytes().split(), [b"A=\xe9", b"B=\xb1"])

    def test_adds_variables_to_an_empty_file(self) -> None:
        root = self.folder({".env.example": "A=1\n", ".env": ""})
        apply(Fix("", (("add-variables", ".env.example", ".env", "A"),)), root, Machine())
        self.assertEqual((root / ".env").read_text(), "A=1\n")

    def test_runs_steps_in_order_and_stops_at_the_first_failure(self) -> None:
        root = self.folder({"sub/x": ""})
        code = ("open('a', 'x')", "raise SystemExit(3)", "open('b', 'x')")
        steps = [(sys.executable, "-c", line) for line in code]
        with self.assertRaisesRegex(FixFailed, "exited with code 3"):
            apply(Fix.run(*steps, cwd="sub"), root, Machine())
        self.assertTrue((root / "sub/a").exists())
        self.assertFalse((root / "sub/b").exists())

    def test_programs_that_are_not_there(self) -> None:
        for program in ("surely-not-installed", ".venv/bin/python"):
            with self.subTest(program), self.assertRaisesRegex(FixFailed, "not installed yet"):
                apply(Fix.run((program, "-m", "pip")), self.folder(), Machine())


class SelectionTest(unittest.TestCase):
    def test_only_problems_and_only_once(self) -> None:
        install = Fix.run(("npm", "ci"))
        results = (
            Result(Area.TOOLS, "node", FAIL, "", fix=Fix("nvm install 24")),
            Result(Area.PACKAGES, "a", FAIL, "", fix=install),
            Result(Area.PACKAGES, "b", FAIL, "", fix=install),
            Result(Area.PACKAGES, "c", OK, "", fix=Fix.run(("yarn",))),
        )
        self.assertEqual(automatic_fixes(Report("x", (), results, ())), [install])


if __name__ == "__main__":
    unittest.main()
