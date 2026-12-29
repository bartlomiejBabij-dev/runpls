"""Look at a repository without cloning it.

A blobless, checkout-free clone transfers only the list of files. The handful of manifests
that checks want to read is fetched afterwards, so even huge repositories take seconds.
"""

from __future__ import annotations

import re
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from .checks.python import ENTRY_FILES
from .machine import Machine, Output
from .repo import COMPOSE_FILES, MANIFESTS, TASK_FILES, Repo

_SHORTHAND = re.compile(r"[\w.-]+/[\w.-]+")
_GITHUB = re.compile(r"https?://(?:www\.)?github\.com/([\w.-]+)/([\w.-]+?)(?:\.git)?/?(?:[?#].*)?")
_URL = re.compile(r"(?:https?|ssh|git)://\S+|git@[\w.-]+:\S+")

_READ_NESTED = (
    *MANIFESTS,
    *COMPOSE_FILES,
    *ENTRY_FILES,
    ".nvmrc",
    ".node-version",
    ".python-version",
    ".ruby-version",
    ".tool-versions",
    "mise.toml",
    ".env*",
    "env.*",
    "*.env",
    ".dev.vars*",
    ".yarnrc.yml",
    "setup.cfg",
    "rust-toolchain*",
    "build.zig.zon",
    "*.csproj",
    "*.fsproj",
    "gradle-wrapper.properties",
)
_READ_AT_ROOT = (*TASK_FILES, "Taskfile.yaml", ".justfile", ".gitmodules", ".gitattributes", "*.tf")


class RemoteError(Exception):
    """The repository cannot be inspected. The message says why."""


def parse_target(target: str) -> tuple[str, str]:
    """Turn a URL or `owner/name` into (name, clone URL). Raises RemoteError for the rest."""
    github = _GITHUB.fullmatch(target)
    if github:
        return f"{github[1]}/{github[2]}", f"https://github.com/{github[1]}/{github[2]}"
    if re.match(r"https?://(?:www\.)?github\.com/", target):
        raise RemoteError(f"{target} is not the address of a repository itself")
    if _SHORTHAND.fullmatch(target):
        return target, f"https://github.com/{target}"
    if _URL.fullmatch(target):
        name = re.sub(r"\.git$", "", target.rstrip("/")).replace(":", "/")
        return "/".join(name.split("/")[-2:]), target
    raise RemoteError(f"{target} is neither a folder nor a repository")


@contextmanager
def inspect(target: str, machine: Machine) -> Iterator[Repo]:
    """Yield a Repo that lives in a temporary folder and holds nothing but manifests."""
    name, url = parse_target(target)
    if not machine.has("git"):
        raise RemoteError("git is needed to look at a remote repository, and it is not installed")
    with tempfile.TemporaryDirectory(prefix="runpls-") as folder:
        root = Path(folder, "repo")
        yield Repo(root, name, url, _fetch(machine, url, root))


def _fetch(machine: Machine, url: str, root: Path) -> frozenset[str]:
    clone = ("clone", "--quiet", "--depth", "1", "--filter=blob:none", "--no-checkout")
    cloned = _git(machine, *clone, "--", url, str(root))
    if cloned.code:
        raise RemoteError(_explain(cloned, url))
    listing = _git(machine, "-C", str(root), "ls-tree", "-r", "-z", "--name-only", "HEAD")
    if listing.code:
        raise RemoteError(f"{url} has no commits yet")

    info = root / ".git" / "info"
    info.mkdir(exist_ok=True)
    (info / "sparse-checkout").write_text("\n".join(_sparse_patterns()) + "\n", encoding="utf-8")
    _git(machine, "-C", str(root), "config", "core.sparseCheckout", "true")
    fetched = _git(machine, "-C", str(root), "checkout", "--quiet", "HEAD")
    if fetched.code:
        raise RemoteError(_explain(fetched, url))
    return frozenset(path for path in listing.stdout.split("\0") if path)


def _sparse_patterns() -> Iterator[str]:
    for name in dict.fromkeys(_READ_NESTED):
        yield from (f"/{name}", f"/*/{name}", f"/*/*/{name}")
    yield from (f"/{name}" for name in _READ_AT_ROOT)
    yield "/gradle/wrapper/gradle-wrapper.properties"


def _git(machine: Machine, *args: str) -> Output:
    # Never prompt for a password, never run a filter such as LFS on what comes in.
    guards = (
        "-c",
        "core.hooksPath=/dev/null",
        "-c",
        "filter.lfs.smudge=",
        "-c",
        "filter.lfs.required=false",
    )
    return machine.run("git", *guards, *args, timeout=120, cache=False)


def _explain(output: Output, url: str) -> str:
    text = output.text.lower()
    if "not found" in text or "could not read username" in text or "authentication failed" in text:
        return f"{url} does not exist or is private"
    if "could not resolve host" in text:
        return f"no connection to {url}"
    return f"git could not read {url}: {output.error}"
