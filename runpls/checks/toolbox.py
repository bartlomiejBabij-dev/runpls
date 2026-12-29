"""Ecosystems that need little more than one program, described as data instead of code.

To support another one, add a Kit to KITS and an entry to RECIPES in recipes.py.
"""

from __future__ import annotations

import fnmatch
import re
from collections.abc import Iterator
from dataclasses import dataclass, replace

from ..machine import Machine, Tool
from ..model import Result, Status, in_folder
from ..repo import MANIFESTS, Repo, join
from .common import Check, Need, install_for, judge


@dataclass(frozen=True)
class Kit:
    title: str
    recipe: str  # the key in recipes.RECIPES
    markers: tuple[str, ...]  # file names, or patterns such as *.tf, that reveal its use
    commands: tuple[str, ...]  # any one of these on PATH will do
    mentions: str = ""  # a pattern the marker file has to contain as well

    # Where the version constraint is written, and how to ask the program for its own.
    # Without `version_args` the program is only looked up, because asking has side effects.
    declared: str = ""
    declared_as: str = ""
    constraint: str = "{}"
    dialect: str = "npm"
    version_args: tuple[str, ...] = ("--version",)
    version_pattern: str = r"(\d+(?:\.\d+)+)"

    # Pairs of (pattern in the marker file, command). The first pattern that matches wins.
    start: tuple[tuple[str, str], ...] = ()
    test: tuple[tuple[str, str], ...] = ()

    is_stack: bool = True
    essential: bool = True  # False if the project can usually do without it
    alternative: str = ""  # a file next to the marker that offers another way to build


def _targets(pattern: str, command: str) -> tuple[tuple[str, str], ...]:
    names = ("dev", "run", "start", "up", "serve")
    return tuple((pattern.format(name), f"{command} {name}") for name in names)


KITS = (
    Kit(
        "Deno",
        "deno",
        ("deno.json", "deno.jsonc"),
        ("deno",),
        start=(('"dev"', "deno task dev"), ('"start"', "deno task start")),
        test=(("", "deno test"),),
    ),
    Kit(
        "Elixir",
        "elixir",
        ("mix.exs",),
        ("elixir",),
        declared=r"elixir:\s*\"([^\"]+)\"",
        declared_as="elixir",
        dialect="gem",
        version_pattern=r"Elixir (\d+(?:\.\d+)+)",
        start=(
            (r"(?s)\A(?=.*:phoenix,).*\bsetup: \[", "mix setup && mix phx.server"),
            ("", "mix deps.get && iex -S mix"),
        ),
        test=(("", "mix test"),),
    ),
    Kit(
        "Flutter",
        "flutter",
        ("pubspec.yaml",),
        ("flutter",),
        mentions=r"sdk:\s*flutter",
        version_args=(),  # the first `flutter --version` downloads an SDK
        start=(("", "flutter run"),),
        test=(("", "flutter test"),),
    ),
    Kit(
        "Dart",
        "dart",
        ("pubspec.yaml",),
        ("dart",),
        mentions=r"(?s)\A(?!.*sdk:\s*flutter)",
        declared=r"(?m)^\s+sdk:\s*[\"']?([^\"'\n#]+)",
        declared_as="environment.sdk",
        start=(("", "dart run"),),
        test=(("", "dart test"),),
    ),
    Kit(
        "Swift",
        "swift",
        ("Package.swift",),
        ("swift",),
        declared=r"swift-tools-version:\s*(\d+(?:\.\d+)*)",
        declared_as="swift-tools-version",
        constraint=">={}",
        version_pattern=r"Swift version (\d+(?:\.\d+)*)",
        start=((r"\.executableTarget", "swift run"),),
        test=(("", "swift test"),),
    ),
    Kit(
        "Zig",
        "zig",
        ("build.zig.zon", "build.zig"),
        ("zig",),
        declared=r"minimum_zig_version\s*=\s*\"(\d+(?:\.\d+)*)",
        declared_as="minimum_zig_version",
        constraint=">={}",
        version_args=("version",),
        start=(("", "zig build run"),),
        test=(("", "zig build test"),),
        alternative="CMakeLists.txt",
    ),
    Kit(
        ".NET",
        "dotnet",
        ("global.json", "*.csproj", "*.fsproj", "*.sln", "*.slnx"),
        ("dotnet",),
        # An SDK builds for its own version and everything before it, never for a newer one.
        declared=r"(?:<TargetFrameworks?>[^<]*?net|\"version\"\s*:\s*\")(\d+\.\d+)",
        declared_as=".NET version",
        constraint=">={}",
        start=((r"Microsoft\.NET\.Sdk\.Web|<OutputType>\s*(?:Win)?Exe", "dotnet run"),),
        test=(("", "dotnet test"),),
    ),
    Kit(
        "CMake",
        "cmake",
        ("CMakeLists.txt",),
        ("cmake",),
        declared=r"(?i)cmake_minimum_required\s*\(\s*VERSION\s+(\d+(?:\.\d+)*)",
        declared_as="cmake_minimum_required",
        constraint=">={}",
        start=(("", "cmake -B build && cmake --build build"),),
        essential=False,
    ),
    Kit(
        "Terraform",
        "terraform",
        ("*.tf",),
        ("terraform", "tofu"),
        declared=r"required_version\s*=\s*\"([^\"]+)\"",
        declared_as="required_version",
        dialect="gem",
        version_args=("version",),
        start=(("", "terraform init && terraform plan"),),
        essential=False,
    ),
    Kit(
        "Make",
        "make",
        ("Makefile", "makefile", "GNUmakefile"),
        ("make", "gmake"),
        start=_targets(r"(?m)^{}\s*:(?!=)", "make"),
        is_stack=False,
        essential=False,
    ),
    Kit(
        "just",
        "just",
        ("justfile", "Justfile", ".justfile"),
        ("just",),
        start=_targets(r"(?m)^@?{}\b(?!\s*:=)[^\n]*:", "just"),
        is_stack=False,
        essential=False,
    ),
    Kit(
        "Task",
        "task",
        ("Taskfile.yml", "Taskfile.yaml"),
        ("task", "go-task"),
        start=_targets(r"(?m)^ +{}:\s*$", "task"),
        is_stack=False,
        essential=False,
    ),
)


def check(kit: Kit, repo: Repo, machine: Machine) -> Iterator[Result]:
    files = _marker_files(kit, repo)
    if not files:
        return
    needs = []
    for path in files:
        declared = re.search(kit.declared, repo.text(path)) if kit.declared else None
        if declared:
            text = kit.constraint.format(declared[1].strip())
            needs.append(Need(text, f"{kit.declared_as} in {path}", dialect=kit.dialect))
            break
    tools = [_find(kit, machine, command) for command in kit.commands]
    tool = next((tool for tool in tools if tool.found), tools[0])
    result = judge(kit.commands[0], tool, needs, install_for(machine, kit.recipe, needs), files[0])

    others = repo.where(*set(MANIFESTS).difference(kit.markers))
    optional = (others and not kit.essential) or _has_alternative(kit, repo)
    if result.status is Status.FAIL and optional:
        result = replace(result, status=Status.WARN)
    yield result


def _find(kit: Kit, machine: Machine, command: str) -> Tool:
    if kit.version_args:
        return machine.tool(command, *kit.version_args, pattern=kit.version_pattern)
    return Tool(command, machine.which(command))


def _has_alternative(kit: Kit, repo: Repo) -> bool:
    return bool(kit.alternative) and repo.has(kit.alternative)


def _marker_files(kit: Kit, repo: Repo) -> list[str]:
    """The files that reveal the kit. Those in the root come first."""
    found = [
        join(directory, name)
        for directory in (repo.dirs if kit.is_stack else ["."])
        for pattern in kit.markers
        for name in sorted(fnmatch.filter(repo.names(directory), pattern))
    ]
    return [path for path in found if not kit.mentions or re.search(kit.mentions, repo.text(path))]


def _commands(kit: Kit, choices: tuple[tuple[str, str], ...], repo: Repo) -> Iterator[str]:
    """The first command whose pattern shows up, looking at one marker file after another."""
    if _has_alternative(kit, repo):
        return
    for path in _marker_files(kit, repo):
        text = repo.text(path)
        command = next((command for pattern, command in choices if re.search(pattern, text)), "")
        if command:
            yield in_folder(path.rpartition("/")[0] or ".", command)
            return


def _as_check(kit: Kit) -> Check:
    return Check(
        kit.title,
        lambda repo, machine: check(kit, repo, machine),
        lambda repo, machine: _commands(kit, kit.start, repo),
        lambda repo, machine: _commands(kit, kit.test, repo),
        kit.is_stack,
    )


CHECKS = tuple(_as_check(kit) for kit in KITS)
