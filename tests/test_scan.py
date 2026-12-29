import unittest
from unittest import mock

from runpls import scan as scan_module
from runpls.checks.common import Check
from runpls.machine import Machine
from runpls.model import Area, Result
from runpls.repo import Repo
from runpls.scan import scan
from tests.helpers import FAIL, OK, WARN, FakeMachine, RepoTestCase


class ScanTest(RepoTestCase):
    def test_puts_the_pieces_together(self) -> None:
        files = {
            "Makefile": "dev:\n\tx",
            ".env.example": "A=1",
            "api/go.mod": "go 1.22",
            "api/main.go": "",
            "web/package.json": {"scripts": {"dev": "x"}, "dependencies": {"a": "1"}},
        }
        tools = {"node": "v24.0.0", "npm": "11.0.0", "go": "go version go1.22.0", "make": "4.3"}
        report = scan(Repo(self.folder(files)), FakeMachine(tools))
        self.assertEqual(report.stacks, ("Node.js", "Go"))
        self.assertEqual(
            [(result.name, result.status) for result in report.results],
            [
                ("make", OK),
                ("node", OK),
                ("npm", OK),
                ("go", OK),
                (".env", FAIL),
                ("web/node_modules", FAIL),
            ],
        )
        self.assertEqual(report.next, ("make dev", "cd web && npm run dev", "cd api && go run ."))
        self.assertEqual(report.verdict, "blocked")

    def test_a_malformed_manifest_is_a_finding(self) -> None:
        report = scan(Repo(self.folder({"package.json": "{,}"})), FakeMachine())
        self.assertEqual([result.name for result in report.results], ["package.json"])
        self.assertIn("not valid JSON", report.results[0].message)

    def test_a_crashing_check_does_not_take_the_others_down(self) -> None:
        def crash(repo: Repo, machine: Machine):  # type: ignore[no-untyped-def]
            yield Result(Area.TOOLS, "first", OK, "")
            raise RuntimeError("oops")

        with mock.patch.object(scan_module, "CHECKS", (Check("Broken", crash),)):
            report = scan(Repo(self.folder()), FakeMachine())
        self.assertEqual([result.status for result in report.results], [WARN, OK])
        self.assertIn("RuntimeError: oops", report.results[0].message)

    def test_monorepos_do_not_repeat_themselves(self) -> None:
        def check(repo: Repo, machine: Machine) -> "list[Result]":
            tool = Area.TOOLS
            return [
                Result(tool, "node", OK, "24 (needs 24)"),
                Result(tool, "node", OK, "24 (needs >=20)"),
                Result(tool, "npm", FAIL, "10, needs 11"),
                Result(tool, "npm", OK, "10 (needs 10)"),
            ]

        with mock.patch.object(scan_module, "CHECKS", (Check("Node.js", check),)):
            report = scan(Repo(self.folder()), FakeMachine())
        self.assertEqual(
            [result.message for result in report.results], ["24 (needs 24)", "10, needs 11"]
        )


if __name__ == "__main__":
    unittest.main()
