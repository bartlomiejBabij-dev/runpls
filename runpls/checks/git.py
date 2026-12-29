"""Parts of a repository that a plain clone leaves behind: submodules and LFS files."""

from __future__ import annotations

import fnmatch
import os
import re
from collections.abc import Iterator

from ..machine import Machine
from ..model import Area, Fix, Result, Status
from ..recipes import install
from ..repo import Repo
from .common import Check, plural, summarize

_POINTER = b"version https://git-lfs.github.com/spec/"
_MAX_VISITED = 20_000


def check(repo: Repo, machine: Machine) -> Iterator[Result]:
    yield from _check_submodules(repo)
    yield from _check_lfs(repo, machine)


def _check_submodules(repo: Repo) -> Iterator[Result]:
    paths = re.findall(r"(?m)^\s*path\s*=\s*(.+?)\s*$", repo.text(".gitmodules"))
    empty = [path for path in paths if not repo.names(path)]
    if not paths:
        return
    if not empty:
        message = f"{plural(len(paths), 'submodule')} in place"
        yield Result(Area.SOURCE, "submodules", Status.OK, message, ".gitmodules")
        return
    fix = Fix.run(("git", "submodule", "update", "--init", "--recursive"))
    if not repo.clone_url and not repo.has(".git"):
        fix = Fix.advice("get the code with git clone --recurse-submodules, not as an archive")
    message = f"{len(empty)} of {len(paths)} not fetched: {summarize(empty, 3)}"
    yield Result(Area.SOURCE, "submodules", Status.FAIL, message, ".gitmodules", fix, setup=True)


def _check_lfs(repo: Repo, machine: Machine) -> Iterator[Result]:
    lines = [line.split() for line in repo.text(".gitattributes").splitlines()]
    patterns = [words[0] for words in lines if "filter=lfs" in words[1:]]
    if not patterns:
        return
    has_lfs = machine.has("git-lfs")
    if repo.clone_url:
        if not has_lfs:
            message = "not installed, and this repo keeps files in it"
            fix = install(machine, "git-lfs")
            yield Result(Area.TOOLS, "git-lfs", Status.WARN, message, ".gitattributes", fix)
        return
    pointers = _find_pointers(repo, patterns)
    if not pointers:
        yield Result(Area.SOURCE, "Git LFS", Status.OK, "files are in place", ".gitattributes")
        return
    fix = Fix.run(("git", "lfs", "install", "--local"), ("git", "lfs", "pull"))
    if not has_lfs:
        advice = install(machine, "git-lfs")
        fix = Fix(f"{advice.text} && git lfs pull") if advice.is_command else advice
    message = (
        f"{plural(len(pointers), 'file')} not downloaded, only pointers: {summarize(pointers, 2)}"
    )
    yield Result(Area.SOURCE, "Git LFS", Status.FAIL, message, ".gitattributes", fix)


def _find_pointers(repo: Repo, patterns: list[str]) -> list[str]:
    """Files that should come from LFS but still hold the few lines that stand in for them."""
    pointers = []
    visited = 0
    for folder, subfolders, files in os.walk(repo.root):
        subfolders[:] = [name for name in subfolders if name not in (".git", "node_modules")]
        visited += len(files)
        if visited > _MAX_VISITED:
            break
        for name in files:
            path = os.path.relpath(os.path.join(folder, name), repo.root).replace(os.sep, "/")
            wanted = any(_matches(path, name, pattern) for pattern in patterns)
            if wanted and _is_pointer(os.path.join(folder, name)):
                pointers.append(path)
    return sorted(pointers)


def _is_pointer(path: str) -> bool:
    try:
        if not os.path.isfile(path):  # reading from a pipe would never end
            return False
        with open(path, "rb") as file:
            return file.read(len(_POINTER)) == _POINTER
    except OSError:
        return False


def _matches(path: str, name: str, pattern: str) -> bool:
    if "/" not in pattern:
        return fnmatch.fnmatch(name, pattern)
    return fnmatch.fnmatch(path, pattern.lstrip("/").replace("**/", "*"))


CHECK = Check("Git", check, is_stack=False)
