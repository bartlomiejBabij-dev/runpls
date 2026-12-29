"""Version constraints as people write them in package.json, pyproject.toml, Gemfile and friends.

A constraint is a list of alternatives, and every alternative is a list of half-open spans.
Anything that is not understood parses to None, so that callers can stay silent
instead of reporting a mismatch that may not exist.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass

Version = tuple[int, ...]

_WIDTH = 4  # enough for 17.0.9.1
_ZERO: Version = (0,) * _WIDTH
_INFINITY: Version = (10**9,) * _WIDTH

_ANYTHING = frozenset({"", "*", "x", "any", "current", "latest", "node", "stable"})
_NODE_LTS = {
    "argon": 4,
    "boron": 6,
    "carbon": 8,
    "dubnium": 10,
    "erbium": 12,
    "fermium": 14,
    "gallium": 16,
    "hydrogen": 18,
    "iron": 20,
    "jod": 22,
    "krypton": 24,
    "lithium": 26,
}
_ANY_LTS = "18 || 20 || 22 || 24 || >=26"

_HYPHEN_RANGE = re.compile(r"\s*(v?[\d.*xX]+)\s+-\s+(v?[\d.*xX]+)\s*")
_COMPARATOR = re.compile(
    r"(?P<op>~>|~=|>=|<=|===|==|!=|\^|~|>|<|=)?\s*"
    r"[vV]?(?P<digits>\d+(?:\.\d+)*)?(?P<wild>(?:\.?[*xX](?![A-Za-z]))+)?"
    r"(?:[-+.]?[A-Za-z][\w.+-]*|-\d[\w.+-]*)?"  # -rc.1, b2, -0: pre-releases count as releases
)


def parse_version(text: str) -> Version | None:
    """Return the first version number in `text`: `go version go1.22.1` gives (1, 22, 1)."""
    match = re.search(r"\d+(?:\.\d+)+", text) or re.search(r"\d+", text)
    return tuple(int(part) for part in match.group().split(".")) if match else None


def format_version(version: Version) -> str:
    return ".".join(str(part) for part in version)


def _pad(version: Version) -> Version:
    return (version + _ZERO)[:_WIDTH]


def _bump(version: Version, index: int) -> Version:
    """The first version after every release that starts with version[: index + 1]."""
    return _pad((*version[:index], version[index] + 1))


@dataclass(frozen=True)
class _Span:
    low: Version
    high: Version  # exclusive
    negated: bool = False

    def admits(self, version: Version) -> bool:
        return (self.low <= version < self.high) != self.negated


class Range:
    """A parsed constraint. Dialects differ in small ways that decide real cases:

    npm       `20` means any 20.x, `>20` starts at 21
    pep440    `==3.11` means exactly 3.11.0, `~=3.11` means 3.11 up to 4
    composer  `~8.1` means 8.1 up to 9
    gem       `3.3` means exactly 3.3.0
    """

    def __init__(self, alternatives: list[list[_Span]]) -> None:
        self._alternatives = alternatives

    @classmethod
    def parse(cls, text: str, dialect: str = "npm") -> Range | None:
        text = text.strip().strip("\"'").strip()
        lowered = text.lower()
        if lowered in _ANYTHING:
            return cls([[]])
        if lowered.startswith("lts"):
            major = _NODE_LTS.get(lowered.partition("/")[2])
            text = str(major) if major else _ANY_LTS
        alternatives = [_parse_alternative(part, dialect) for part in re.split(r"\|\|?", text)]
        spans = [alternative for alternative in alternatives if alternative is not None]
        return cls(spans) if len(spans) == len(alternatives) else None

    def allows(self, version: Version) -> bool:
        padded = _pad(version)
        return any(all(span.admits(padded) for span in spans) for spans in self._alternatives)

    @property
    def floor(self) -> Version:
        """The lowest version that could satisfy the constraint."""
        return min(
            max((span.low for span in spans if not span.negated), default=_ZERO)
            for spans in self._alternatives
        )

    def suggest(self, candidates: Iterable[str]) -> str:
        """The first release line in `candidates` that fits, else the lowest allowed version."""
        for candidate in candidates:
            version = parse_version(candidate)
            if version and self.allows((*version, 999)[:_WIDTH]):
                return candidate
        return format_version(self.floor[:3])


def _parse_alternative(text: str, dialect: str) -> list[_Span] | None:
    hyphen = _HYPHEN_RANGE.fullmatch(text)
    if hyphen:
        text, dialect = f">={hyphen[1]} <={hyphen[2]}", "npm"
    spans: list[_Span] = []
    position = 0
    while True:
        while position < len(text) and text[position] in " \t,":
            position += 1
        if position == len(text):
            return spans or None
        match = _COMPARATOR.match(text, position)
        if match is None or not (match["digits"] or match["wild"]):
            return None
        spans.append(_span(match["op"] or "", match["digits"], bool(match["wild"]), dialect))
        position = match.end()


def _span(op: str, digits: str | None, wildcard: bool, dialect: str) -> _Span:
    if not digits:
        return _Span(_ZERO, _INFINITY)
    version = tuple(int(part) for part in digits.split("."))
    last = len(version) - 1
    low = _pad(version)
    after_exact = (*low[:-1], low[-1] + 1)
    after_prefix = _bump(version, last)
    # npm reads a partial version as "every release that starts like this"; others do not.
    partial = wildcard or (dialect == "npm" and len(version) < 3)
    after = after_prefix if partial else after_exact

    if op == ">=":
        return _Span(low, _INFINITY)
    if op == "<":
        return _Span(_ZERO, low)
    if op == ">":
        return _Span(after, _INFINITY)
    if op == "<=":
        return _Span(_ZERO, after)
    if op == "^":
        significant = next((index for index, part in enumerate(version) if part), last)
        return _Span(low, _bump(version, significant))
    if op == "~" and dialect != "composer":
        return _Span(low, _bump(version, min(1, last)))
    if op in ("~", "~>", "~="):
        return _Span(low, _bump(version, max(0, last - 1)))
    return _Span(low, after, negated=op == "!=")
