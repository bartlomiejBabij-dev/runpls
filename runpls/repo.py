"""What a repository says about itself. Everything in here only ever reads files."""

from __future__ import annotations

import json
import os
import re
from collections.abc import Iterator
from functools import cached_property
from pathlib import Path
from typing import Any

from .parsers import parse_toml

IGNORED_DIRS = frozenset(
    [
        "node_modules",
        "bower_components",
        "vendor",
        "venv",
        "env",
        "site-packages",
        "__pycache__",
        "dist",
        "build",
        "out",
        "target",
        "coverage",
        "htmlcov",
        "third_party",
        "test",
        "tests",
        "__tests__",
        "spec",
        "e2e",
        "fixtures",
        "testdata",
        "__fixtures__",
        "__mocks__",
        "docs",
        "doc",
        "website",
        "examples",
        "example",
        "samples",
        "sample",
        "demos",
        "demo",
        "templates",
        "template",
        "benchmarks",
        "benchmark",
        "bench",
        "scripts",
        "ci",
        "tools",
        "sdk",
        "sdks",
        "supabase",  # its own command line runs what is in there
        # What Flutter, React Native and Tauri generate for each platform.
        "android",
        "ios",
        "linux",
        "macos",
        "windows",
    ]
)
# Side projects also go by names such as `dev-docs` or `example-apps`.
_SIDE_PROJECT = re.compile(
    r"(?:^|[-_.])(?:docs?|examples?|samples?|demos?|fixtures?|benchmarks?|tests?|e2e)(?:$|[-_.])"
)

# Any of these makes a directory a project of its own.
MANIFESTS = (
    "package.json",
    "pyproject.toml",
    "requirements.txt",
    "setup.py",
    "Pipfile",
    "environment.yml",
    "go.mod",
    "go.work",
    "Cargo.toml",
    "Gemfile",
    "composer.json",
    "pom.xml",
    "build.gradle",
    "build.gradle.kts",
    "mix.exs",
    "deno.json",
    "deno.jsonc",
    "pubspec.yaml",
    "Package.swift",
    "build.zig",
    "CMakeLists.txt",
    "global.json",
)
MANIFEST_SUFFIXES = (".csproj", ".fsproj")
COMPOSE_FILES = ("compose.yaml", "compose.yml", "docker-compose.yaml", "docker-compose.yml")
TASK_FILES = ("Makefile", "makefile", "GNUmakefile", "justfile", "Justfile", "Taskfile.yml")

_MAX_FILE_BYTES = 16 * 1024 * 1024
_MAX_SOURCE_BYTES = 256 * 1024
_MAX_SOURCES = 3000
_SOURCE_SUFFIXES = (".py", ".js", ".jsx", ".mjs", ".cjs", ".ts", ".tsx", ".mts", ".rb", ".rs")
_NOT_APP_CODE = ("test_", "conftest", "playwright.", "vitest.", "jest.", "cypress.")
_NOT_APP_CODE_INFIX = (".test.", ".spec.", "_test.", "_spec.", ".stories.")


class ManifestError(Exception):
    """A manifest exists but cannot be parsed, which stops the project's own tools too."""

    def __init__(self, path: str, reason: str) -> None:
        super().__init__(f"{path}: {reason}")
        self.path = path
        self.reason = reason


class Repo:
    """Read access to a repository, addressed with `/`-separated paths relative to its root.

    `listing` holds every path of a repository that was not cloned. Only the files that
    checks need to read exist on disk then, while `has` still knows about all of them.
    """

    def __init__(
        self,
        root: Path,
        name: str = "",
        clone_url: str = "",
        listing: frozenset[str] | None = None,
    ) -> None:
        self.root = root
        self.name = name or root.name
        self.clone_url = clone_url
        self._names: dict[str, frozenset[str]] = {}
        self._listed = _index(listing) if listing is not None else None

    # --- files ------------------------------------------------------------------------

    def names(self, directory: str = ".") -> frozenset[str]:
        """The names of everything directly inside `directory`."""
        if self._listed is not None:
            return self._listed.get(directory, frozenset())
        if directory not in self._names:
            try:
                self._names[directory] = frozenset(os.listdir(self.root / directory))
            except OSError:
                self._names[directory] = frozenset()
        return self._names[directory]

    def has(self, path: str) -> bool:
        parent, _, name = path.rpartition("/")
        return name in self.names(parent or ".")

    def first(self, directory: str, *candidates: str) -> str:
        """The path of the first candidate that exists in `directory`, or an empty string."""
        names = self.names(directory)
        return next((join(directory, name) for name in candidates if name in names), "")

    def text(self, path: str) -> str:
        """The file's content, or an empty string when there is nothing sensible to read."""
        file = self.root / path
        try:
            if not file.is_file() or file.stat().st_size > _MAX_FILE_BYTES:
                return ""
            data = file.read_bytes()
        except OSError:
            return ""
        # PowerShell's `>` writes UTF-16, which is how many requirements.txt files are born.
        encoding = "utf-16" if data[:2] in (b"\xff\xfe", b"\xfe\xff") else "utf-8-sig"
        return data.decode(encoding, errors="replace")

    def word(self, path: str) -> str:
        """The first word of a one-line file such as `.nvmrc`, skipping comments."""
        lines = (line.split("#", 1)[0].split() for line in self.text(path).splitlines())
        return next((words[0] for words in lines if words), "")

    def json(self, path: str) -> dict[str, Any]:
        text = self.text(path)
        if not text.strip():
            return {}
        try:
            data = json.loads(text)
        except ValueError as error:
            raise ManifestError(path, f"not valid JSON: {error}") from error
        return data if isinstance(data, dict) else {}

    def toml(self, path: str) -> dict[str, Any]:
        try:
            return parse_toml(self.text(path))
        except ValueError as error:
            raise ManifestError(path, f"not valid TOML: {error}") from error

    # --- layout -----------------------------------------------------------------------

    @cached_property
    def dirs(self) -> list[str]:
        """The root, then nested projects up to two levels down: `frontend`, `apps/api`."""
        found = ["."]
        for parent in self._subdirs("."):
            found.append(parent)
            found.extend(self._subdirs(parent))
        return [path for path in found if path == "." or _is_project(self.names(path))]

    def _subdirs(self, directory: str) -> list[str]:
        return [
            join(directory, name)
            for name in sorted(self.names(directory))
            if name not in IGNORED_DIRS
            and not name.startswith(".")
            and not _SIDE_PROJECT.search(name)
            and self.names(join(directory, name))
        ]

    def where(self, *markers: str) -> list[str]:
        """The root if it has any marker, otherwise the nested projects that do."""
        wanted = set(markers)
        found = [path for path in self.dirs if wanted & self.names(path)]
        return ["."] if "." in found else found

    @cached_property
    def has_code(self) -> bool:
        """Whether there is something to run besides containers."""
        return bool(self.where(*MANIFESTS))

    def sources(self) -> Iterator[tuple[str, str]]:
        """Application source files as (path, text), bounded so that huge repos stay fast."""
        remaining = _MAX_SOURCES
        for folder, subfolders, files in os.walk(self.root):
            subfolders[:] = sorted(
                name for name in subfolders if name not in IGNORED_DIRS and name[0] != "."
            )
            for name in sorted(files):
                if not name.endswith(_SOURCE_SUFFIXES) or _is_test(name):
                    continue
                file = Path(folder, name)
                try:
                    if file.stat().st_size > _MAX_SOURCE_BYTES:
                        continue
                except OSError:
                    continue
                path = file.relative_to(self.root).as_posix()
                yield path, self.text(path)
                remaining -= 1
                if not remaining:
                    return


def _is_project(names: frozenset[str]) -> bool:
    if names.isdisjoint(MANIFESTS) and names.isdisjoint(COMPOSE_FILES):
        return any(name.endswith(MANIFEST_SUFFIXES) for name in names)
    return True


def join(directory: str, name: str) -> str:
    return name if directory in ("", ".") else f"{directory}/{name}"


def _is_test(name: str) -> bool:
    return name.startswith(_NOT_APP_CODE) or any(part in name for part in _NOT_APP_CODE_INFIX)


def _index(listing: frozenset[str]) -> dict[str, frozenset[str]]:
    children: dict[str, set[str]] = {}
    for path in listing:
        parts = path.split("/")
        for depth in range(len(parts)):
            parent = "/".join(parts[:depth]) or "."
            children.setdefault(parent, set()).add(parts[depth])
    return {directory: frozenset(names) for directory, names in children.items()}


def find_root(start: Path) -> Path:
    """The project that `start` belongs to, never looking beyond its Git repository.

    Inside a package of a monorepo that is the monorepo, because the lockfile lives there.
    """
    markers = {*MANIFESTS, *COMPOSE_FILES, *TASK_FILES}
    projects: list[Path] = []
    for folder in (start, *start.parents):
        try:
            names = set(os.listdir(folder))
        except OSError:
            break
        if names & markers:
            projects.append(folder)
        if ".git" in names:
            # Only as far up as `Repo.dirs` looks down, or the project would drop out of sight.
            nearby = [path for path in projects if len(projects[0].relative_to(path).parts) <= 2]
            return nearby[-1] if nearby else start
    return projects[0] if projects else start
