import io
import json
import unittest

from runpls.model import Area, Fix, Report, Result
from runpls.render import Style, clean, render_json, render_text
from tests.helpers import FAIL, OK, WARN

PLAIN = Style(color=False, unicode=True, width=100)
RESULTS = (
    Result(Area.TOOLS, "node", OK, "22.1.0 (needs >=20)", "package.json", Fix("unused")),
    Result(
        Area.TOOLS,
        "docker",
        WARN,
        "installed, but not running",
        "compose.yaml",
        Fix("open -a Docker"),
    ),
    Result(
        Area.CONFIG,
        ".env",
        FAIL,
        "missing, .env.example lists 2 variables",
        ".env.example",
        Fix.run(("cp", ".env.example", ".env")),
        setup=True,
    ),
    Result(
        Area.PACKAGES,
        "node_modules",
        FAIL,
        "not installed",
        "package-lock.json",
        Fix.run(("npm", "ci")),
        setup=True,
    ),
)
REPORT = Report("shop", ("Node.js",), RESULTS, ("npm run dev",))

EXPECTED = """
  shop  Node.js

  ✓ node          22.1.0 (needs >=20)
  ! docker        installed, but not running (compose.yaml)
                  → open -a Docker
  ✗ .env          missing, .env.example lists 2 variables
                  → cp .env.example .env
  ✗ node_modules  not installed (package-lock.json)
                  → npm ci

  ✗ Not yet: 2 blockers, 1 warning.
    runpls --fix can take care of 2 of them.

  Then start it with:
    npm run dev

"""

REMOTE = """
  acme/shop  Node.js

  ✓ node    22.1.0 (needs >=20)
  ! docker  installed, but not running (compose.yaml)
            → open -a Docker

  ! This machine can run it.

  To get it running:
    git clone https://github.com/acme/shop && cd shop
    cp .env.example .env
    npm ci
    npm run dev

"""


class TextTest(unittest.TestCase):
    maxDiff = None

    def test_full_report(self) -> None:
        self.assertEqual(render_text(REPORT, PLAIN), EXPECTED)

    def test_quiet_leaves_nothing_but_problems(self) -> None:
        text = render_text(REPORT, PLAIN, quiet=True)
        self.assertNotIn("22.1.0", text)
        self.assertEqual(text.count("→"), 3)
        ready = Report("shop", ("Node.js",), RESULTS[:1], ())
        self.assertEqual(render_text(ready, PLAIN, quiet=True), "")

    def test_a_repo_that_is_not_cloned_gets_a_recipe(self) -> None:
        url = "https://github.com/acme/shop"
        report = Report("acme/shop", ("Node.js",), RESULTS, ("npm run dev",), url)
        self.assertEqual(render_text(report, PLAIN), REMOTE)

    def test_verdicts(self) -> None:
        for results, expected in (
            (RESULTS[:1], "✓ Good to go."),
            (RESULTS[:2], "! It should run. 1 warning to look at."),
            (RESULTS[2:3], "✗ Not yet: 1 blocker.\n    runpls --fix can take care of that."),
        ):
            with self.subTest(expected):
                self.assertIn(expected, render_text(Report("x", (), results, ()), PLAIN))

    def test_terminals_without_unicode(self) -> None:
        text = render_text(REPORT, Style(color=False, unicode=False, width=100))
        self.assertTrue(text.isascii())
        self.assertIn("x .env", text)

    def test_long_sources_move_to_their_own_line(self) -> None:
        text = render_text(REPORT, Style(color=False, unicode=True, width=40))
        self.assertIn("not running\n                  (compose.yaml)\n", text)

    def test_files_cannot_send_commands_to_the_terminal(self) -> None:
        self.assertEqual(clean("a\x1b]0;evil\x07\x1b[2Jb\r\n\u202ec"), "a ]0;evil [2Jb c")
        evil = Result(Area.TOOLS, "\x1b[2J", FAIL, "\x1b[31m", "\x1b", Fix("\x1b[8mrm"))
        text = render_text(Report("\x1b[2J", (), (evil,), ("\x1b[2J",)), PLAIN)
        self.assertNotIn("\x1b", text)


class StyleTest(unittest.TestCase):
    def test_color_needs_a_terminal_that_wants_it(self) -> None:
        class Terminal(io.StringIO):
            def isatty(self) -> bool:
                return True

        for stream, env, wanted, expected in (
            (Terminal(), {}, True, True),
            (Terminal(), {"NO_COLOR": "1"}, True, False),
            (Terminal(), {"TERM": "dumb"}, True, False),
            (Terminal(), {}, False, False),
            (io.StringIO(), {}, True, False),
            (io.StringIO(), {"FORCE_COLOR": "1"}, True, True),
        ):
            with self.subTest(env=env, wanted=wanted):
                self.assertIs(Style.for_stream(stream, env, color=wanted).color, expected)

    def test_encoding_decides_about_symbols(self) -> None:
        for encoding, expected in (("utf-8", True), ("cp1252", False), ("ascii", False)):
            with self.subTest(encoding):
                stream = io.TextIOWrapper(io.BytesIO(), encoding=encoding)
                self.assertIs(Style.for_stream(stream, {}).unicode, expected)


class JsonTest(unittest.TestCase):
    def test_document(self) -> None:
        document = json.loads(render_json(REPORT))
        self.assertEqual(document["schema"], 1)
        self.assertEqual(document["verdict"], "blocked")
        self.assertEqual(document["start"], ["npm run dev"])
        self.assertNotIn("setup", document)
        self.assertNotIn("fix", document["results"][0])
        self.assertEqual(
            document["results"][2],
            {
                "name": ".env",
                "area": "config",
                "status": "fail",
                "message": "missing, .env.example lists 2 variables",
                "source": ".env.example",
                "fix": {"text": "cp .env.example .env", "is_command": True, "automatic": True},
            },
        )

    def test_setup_of_a_repo_that_is_not_cloned(self) -> None:
        document = json.loads(render_json(Report("a/b", (), RESULTS, (), "https://x/a/b")))
        self.assertEqual(document["verdict"], "warnings")
        self.assertEqual(document["setup"][0], "git clone https://x/a/b && cd b")


if __name__ == "__main__":
    unittest.main()
