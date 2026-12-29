"""Go modules. Dependencies need no check: the go command fetches them on demand."""

from __future__ import annotations

import re
from collections.abc import Iterator
from dataclasses import replace

from ..machine import Machine
from ..model import Fix, Result, Status
from ..repo import Repo, join
from ..versions import parse_version
from .common import Check, Need, install_for, judge

SELF_UPGRADING = (1, 21)  # from here on, go downloads a newer toolchain when a module asks


def check(repo: Repo, machine: Machine) -> Iterator[Result]:
    for directory in repo.where("go.mod", "go.work"):
        path = repo.first(directory, "go.work", "go.mod")
        directive = re.search(r"(?m)^go\s+(\d+(?:\.\d+)*)", repo.text(path))
        needs = [Need(f">={directive[1]}", f"go directive in {path}")] if directive else []
        go = machine.tool("go", "version")
        result = judge("go", go, needs, install_for(machine, "go", needs), path)
        if result.status is Status.FAIL and directive and go.version:
            capable = (parse_version(go.version) or ()) >= SELF_UPGRADING
            if capable and machine.run("go", "env", "GOTOOLCHAIN").stdout.strip() != "local":
                message = f"{go.version}, downloads Go {directive[1]} by itself"
                result = replace(result, status=Status.OK, message=message, fix=None)
        yield result


def start(repo: Repo, machine: Machine) -> Iterator[str]:
    for directory in repo.where("go.mod"):
        if repo.has(join(directory, "main.go")):
            yield Fix.run(("go", "run", "."), cwd=directory).text
            continue
        for name in sorted(repo.names(join(directory, "cmd"))):
            if repo.has(join(directory, f"cmd/{name}/main.go")):
                yield Fix.run(("go", "run", f"./cmd/{name}"), cwd=directory).text
                break


def test(repo: Repo, machine: Machine) -> Iterator[str]:
    for directory in repo.where("go.mod"):
        yield Fix.run(("go", "test", "./..."), cwd=directory).text


CHECK = Check("Go", check, start, test)
