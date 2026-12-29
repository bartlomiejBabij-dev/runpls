"""Small, forgiving readers for the file formats that describe a project."""

from __future__ import annotations

import json
import re
import sys
from collections.abc import Iterator
from typing import Any

if sys.version_info >= (3, 11):
    import tomllib
else:
    tomllib = None

_ASSIGNMENT = re.compile(r"\s*(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*?)\s*$")


def parse_dotenv(text: str) -> dict[str, str]:
    """Read `KEY=value` lines. Commented-out keys are optional by convention and left out."""
    values: dict[str, str] = {}
    lines = iter(text.splitlines())
    for line in lines:
        match = _ASSIGNMENT.match(line)
        if not match:
            continue
        key, value = match.groups()
        quote = value[:1]
        if quote and quote in "\"'`":
            closing = value.find(quote, 1)
            while closing < 0:  # a quoted value, such as a private key, may span lines
                following = next(lines, None)
                if following is None:
                    break
                value += "\n" + following
                closing = value.find(quote, 1)
            value = value[1:closing] if closing > 0 else value[1:]
        else:
            value = re.split(r"(?:^|\s)#", value, maxsplit=1)[0].strip()
        values[key] = value
    return values


def parse_tool_versions(text: str) -> dict[str, str]:
    """Read asdf's `.tool-versions`: one `tool version [fallback...]` per line."""
    tools: dict[str, str] = {}
    for line in text.splitlines():
        words = line.split("#", 1)[0].split()
        if len(words) >= 2:
            tools[words[0]] = words[1]
    return tools


def parse_toml(text: str) -> dict[str, Any]:
    """Parse TOML. Raises ValueError when the standard library parser finds it malformed."""
    return tomllib.loads(text) if tomllib else parse_toml_subset(text)


def parse_toml_subset(text: str) -> dict[str, Any]:
    """Cover what manifests use, for Pythons without tomllib.

    Supports tables, dotted and quoted keys, strings, arrays, inline tables, booleans and
    integers. Other values, such as dates, are kept as plain text.
    """
    document: dict[str, Any] = {}
    table = document
    for statement in _toml_statements(text):
        if statement.startswith("[["):
            *parents, name = _toml_key(statement[2:-2])
            entries = _descend(document, parents).setdefault(name, [])
            table = {}
            if isinstance(entries, list):
                entries.append(table)
        elif statement.startswith("["):
            table = _descend(document, _toml_key(statement[1:-1]))
        else:
            key, value = _split_outside_quotes(statement, "=", limit=1)
            *parents, name = _toml_key(key)
            _descend(table, parents)[name] = _toml_value(value.strip())
    return document


def _descend(table: dict[str, Any], path: list[str]) -> dict[str, Any]:
    for name in path:
        child = table.setdefault(name, {})
        if isinstance(child, list) and child:  # `[a.b]` below `[[a]]` extends the last entry
            child = child[-1]
        if not isinstance(child, dict):
            return {}
        table = child
    return table


def _toml_statements(text: str) -> Iterator[str]:
    """Yield one table header or assignment at a time, without comments, on a single line."""
    pending = ""
    for line in _without_long_strings(text).splitlines():
        pending = f"{pending} {_without_comment(line)}".strip()
        if not pending:
            continue
        if _nesting(pending) == 0 and (pending.startswith("[") or "=" in pending):
            yield pending
            pending = ""


def _without_comment(line: str) -> str:
    start = next((index for index in _outside_quotes(line) if line[index] == "#"), len(line))
    return line[:start].strip()


def _without_long_strings(text: str) -> str:
    """Turn multi-line strings into ordinary ones, so that a statement fits on one line."""

    def shorten(match: re.Match[str]) -> str:
        content = match[2].lstrip("\n")
        return json.dumps(re.sub(r"\\\n\s*", "", content) if match[1] == '"""' else content)

    return re.sub(r'("""|\'\'\')(.*?)\1', shorten, text, flags=re.DOTALL)


def _nesting(text: str) -> int:
    depth = 0
    for index in _outside_quotes(text):
        depth += (text[index] in "[{") - (text[index] in "]}")
    return depth


def _outside_quotes(text: str) -> Iterator[int]:
    """Yield the index of every character that is not part of a quoted string."""
    quote = ""
    index = 0
    while index < len(text):
        character = text[index]
        if quote:
            if character == "\\" and quote == '"':
                index += 1
            elif character == quote:
                quote = ""
        elif character in "\"'":
            quote = character
        else:
            yield index
        index += 1


def _split_outside_quotes(text: str, separator: str, limit: int = -1) -> list[str]:
    """Split on `separator`, ignoring those inside strings, arrays and inline tables."""
    parts: list[str] = []
    start = depth = 0
    for index in _outside_quotes(text):
        character = text[index]
        if character == separator and depth == 0 and len(parts) != limit:
            parts.append(text[start:index])
            start = index + 1
        depth += (character in "[{") - (character in "]}")
    return [*parts, text[start:]]


def _toml_key(text: str) -> list[str]:
    return [part.strip().strip("\"'") for part in _split_outside_quotes(text, ".")]


def _toml_value(text: str) -> Any:
    if text.startswith('"'):
        try:
            return json.loads(text)
        except ValueError:
            return text.strip('"')
    if text.startswith("'"):
        return text.strip("'")
    if text.startswith("["):
        items = _split_outside_quotes(text[1:-1], ",")
        return [_toml_value(item.strip()) for item in items if item.strip()]
    if text.startswith("{"):
        inline: dict[str, Any] = {}
        for item in _split_outside_quotes(text[1:-1], ","):
            if item.strip():
                key, value = _split_outside_quotes(item, "=", limit=1)
                *parents, name = _toml_key(key)
                _descend(inline, parents)[name] = _toml_value(value.strip())
        return inline
    if text in ("true", "false"):
        return text == "true"
    return int(text) if re.fullmatch(r"[+-]?\d+", text) else text
