import json
import unittest
from pathlib import Path

from runpls.checks.node import NODE_VERSIONS
from runpls.versions import Range, parse_version

# Constraints with the verdict of the software that defines them: npm's semver, Python's
# packaging, RubyGems and Composer.
REFERENCE = json.loads(Path(__file__).with_name("data").joinpath("ranges.json").read_text())


class RangeTest(unittest.TestCase):
    def test_agrees_with_the_reference_implementations(self) -> None:
        for dialect, cases in REFERENCE.items():
            for text, version, expected in cases:
                with self.subTest(dialect=dialect, constraint=text, version=version):
                    allowed = Range.parse(text, dialect)
                    assert allowed is not None
                    self.assertEqual(allowed.allows(parse_version(version) or ()), expected)

    def test_aliases_of_node_releases(self) -> None:
        for text, version, expected in (
            ("lts/iron", "20.11.1", True),
            ("lts/iron", "22.0.0", False),
            ("lts/*", "22.4.0", True),
            ("lts/*", "23.4.0", False),
            ("node", "23.4.0", True),
            ("*", "0.1.0", True),
            ("v20.11", "20.11.9", True),
        ):
            with self.subTest(text=text, version=version):
                allowed = Range.parse(text)
                assert allowed is not None
                self.assertEqual(allowed.allows(parse_version(version) or ()), expected)

    def test_stays_silent_about_what_it_does_not_understand(self) -> None:
        for text in ("workspace:*", "github:nodejs/node", "system", "pypy3.10", ">= || <"):
            with self.subTest(text=text):
                self.assertIsNone(Range.parse(text))

    def test_suggests_a_release_people_can_install(self) -> None:
        for text, expected in (
            (">=18", "24"),
            ("^20.11", "20"),
            ("20 || 22", "22"),
            (">=99.1", "99.1.0"),
        ):
            with self.subTest(text=text):
                allowed = Range.parse(text)
                assert allowed is not None
                self.assertEqual(allowed.suggest(NODE_VERSIONS), expected)


class ParseVersionTest(unittest.TestCase):
    def test_finds_the_version_in_the_chatter(self) -> None:
        for text, expected in (
            ("go version go1.22.1 linux/amd64", (1, 22, 1)),
            ("v20.11.0", (20, 11, 0)),
            ("ruby 3.3.6 (2024-11-05 revision 75015d4c1f)", (3, 3, 6)),
            ("21", (21,)),
            ("unknown", None),
        ):
            with self.subTest(text=text):
                self.assertEqual(parse_version(text), expected)


if __name__ == "__main__":
    unittest.main()
