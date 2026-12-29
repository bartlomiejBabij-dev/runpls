import sys
import unittest
from pathlib import Path

from runpls.parsers import parse_dotenv, parse_toml_subset, parse_tool_versions

DOTENV = """\
# a comment
PLAIN=value
export EXPORTED=yes
SPACED = around the equals sign
EMPTY=
QUOTED="with # hash"   # and a comment
SINGLE='$literal'
COMMENTED=text # comment
HASH=a#b
KEY="-----BEGIN-----
line two
-----END-----"
AFTER=1
#DISABLED=1
not a variable
"""

TOML = """\
title = "a # is no comment in here" # but here it is
"quoted.key" = 'C:\\path'

[project]
name = "demo"
dependencies = [
    "requests[socks]>=2",  # with an extra
    'tomli; python_version < "3.11"',
]
[project.scripts]
demo = "demo.cli:main"

[tool.poetry.dependencies]
python = "^3.10"
django = { version = "^5", extras = ["argon2"], optional = true }

[[tool.mypy.overrides]]
module = "a"
[[tool.mypy.overrides]]
module = "b"

[workspace]
package.rust-version = "1.80"
members = ["crates/*"]
count = 3
text = \"\"\"
first
second\"\"\"
"""


class DotenvTest(unittest.TestCase):
    def test_reads_what_people_write(self) -> None:
        self.assertEqual(
            parse_dotenv(DOTENV),
            {
                "PLAIN": "value",
                "EXPORTED": "yes",
                "SPACED": "around the equals sign",
                "EMPTY": "",
                "QUOTED": "with # hash",
                "SINGLE": "$literal",
                "COMMENTED": "text",
                "HASH": "a#b",
                "KEY": "-----BEGIN-----\nline two\n-----END-----",
                "AFTER": "1",
            },
        )

    def test_survives_a_quote_that_never_closes(self) -> None:
        self.assertEqual(parse_dotenv('A="oops\nB=2'), {"A": "oops\nB=2"})


class ToolVersionsTest(unittest.TestCase):
    def test_takes_the_first_version(self) -> None:
        text = "nodejs 20.11.0 18.0.0\n# ruby 3\npython 3.12.1 # comment\nlonely\n"
        self.assertEqual(parse_tool_versions(text), {"nodejs": "20.11.0", "python": "3.12.1"})


class TomlSubsetTest(unittest.TestCase):
    """The fallback for Python 3.9 and 3.10 has to agree with the real parser."""

    @unittest.skipIf(sys.version_info < (3, 11), "there is no tomllib to compare with")
    def test_agrees_with_tomllib(self) -> None:
        import tomllib

        own = Path(__file__).parent.parent.joinpath("pyproject.toml").read_text(encoding="utf-8")
        for name, text in (("sample", TOML), ("pyproject.toml", own)):
            with self.subTest(name):
                self.assertEqual(parse_toml_subset(text), tomllib.loads(text))

    def test_reads_nested_values(self) -> None:
        document = parse_toml_subset(TOML)
        self.assertEqual(document["project"]["scripts"], {"demo": "demo.cli:main"})
        self.assertEqual(document["workspace"]["package"]["rust-version"], "1.80")
        self.assertEqual(
            [entry["module"] for entry in document["tool"]["mypy"]["overrides"]], ["a", "b"]
        )


if __name__ == "__main__":
    unittest.main()
