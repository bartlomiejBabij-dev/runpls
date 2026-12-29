"""Node.js projects: runtime, package manager and what is inside node_modules."""

from __future__ import annotations

import os
import re
from collections.abc import Iterator
from dataclasses import dataclass, replace
from typing import Any

from ..machine import Machine, Tool
from ..model import Area, Fix, Result, Status
from ..parsers import parse_tool_versions
from ..repo import ManifestError, Repo, join
from .common import Check, Need, install_for, judge, plural, summarize, where_to_ask

NODE_VERSIONS = ("24", "22", "26", "20", "18", "16", "14")
LOCKFILES = {
    "pnpm-lock.yaml": "pnpm",
    "yarn.lock": "yarn",
    "bun.lock": "bun",
    "bun.lockb": "bun",
    "package-lock.json": "npm",
    "npm-shrinkwrap.json": "npm",
}
START_SCRIPTS = ("dev", "start:dev", "develop", "start", "serve", "watch")


@dataclass(frozen=True)
class Manager:
    name: str
    lockfile: str = ""
    needs: tuple[Need, ...] = ()


def check(repo: Repo, machine: Machine) -> Iterator[Result]:
    for directory in _projects(repo):
        package = repo.json(join(directory, "package.json"))
        manager = _manager(repo, directory, package)
        node = _find_node(repo, machine, directory, package)
        needs = _node_needs(repo, directory, package)
        if manager.name != "bun" or needs:
            fix = install_for(machine, "node", needs, NODE_VERSIONS)
            yield judge("node", node, needs, fix)
        if node.found or manager.name != "npm":  # npm comes with Node.js
            yield from _check_manager(repo, machine, directory, package, manager)
        yield from _check_packages(repo, directory, package, manager)


def start(repo: Repo, machine: Machine) -> Iterator[str]:
    return _script_commands(repo, START_SCRIPTS)


def test(repo: Repo, machine: Machine) -> Iterator[str]:
    return _script_commands(repo, ("test",))


def _script_commands(repo: Repo, wanted: tuple[str, ...]) -> Iterator[str]:
    """For every project, the first of the `wanted` package.json scripts that it has."""
    for directory in _projects(repo):
        package = repo.json(join(directory, "package.json"))
        manager = _manager(repo, directory, package).name
        scripts = _table(package.get("scripts"))
        script = next((name for name in wanted if name in scripts), "")
        if script:
            shorthand = manager in ("pnpm", "yarn") or script in ("start", "test")
            step = (manager, script) if shorthand and manager != "bun" else (manager, "run", script)
            yield Fix.run(step, cwd=directory).text


def _projects(repo: Repo) -> list[str]:
    """The root package, plus nested ones that are installed on their own."""
    standalone = [
        path
        for path in repo.dirs
        if "package.json" in repo.names(path) and LOCKFILES.keys() & repo.names(path)
    ]
    if repo.has("package.json"):
        return [".", *(path for path in standalone if path != ".")]
    return standalone or repo.where("package.json")


def _table(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _node_needs(repo: Repo, directory: str, package: dict[str, Any]) -> list[Need]:
    manifest = join(directory, "package.json")
    candidates = [
        Need(_table(package.get("engines")).get("node", ""), f"engines.node in {manifest}"),
        Need(_table(package.get("volta")).get("node", ""), f"volta.node in {manifest}", pin=True),
    ]
    runtime = _table(package.get("devEngines")).get("runtime")
    for entry in runtime if isinstance(runtime, list) else [runtime]:
        wished = _table(entry)
        if wished.get("name") == "node":
            text = wished.get("version", "")
            candidates.append(Need(text, f"devEngines.runtime in {manifest}"))
    for folder in dict.fromkeys((directory, ".")):
        for name in (".nvmrc", ".node-version"):
            path = join(folder, name)
            candidates.append(Need(repo.word(path), path, pin=True))
        tools = parse_tool_versions(repo.text(join(folder, ".tool-versions")))
        text = tools.get("nodejs") or tools.get("node", "")
        candidates.append(Need(text, join(folder, ".tool-versions"), pin=True))
        mise = _table(repo.toml(join(folder, "mise.toml")).get("tools")).get("node", "")
        candidates.append(Need(mise, join(folder, "mise.toml"), pin=True))
    return [need for need in candidates if isinstance(need.text, str) and need.text.strip()]


def _manager(repo: Repo, directory: str, package: dict[str, Any]) -> Manager:
    manifest = join(directory, "package.json")
    lockfile = repo.first(directory, *LOCKFILES)
    name = LOCKFILES[lockfile.rpartition("/")[2]] if lockfile else "npm"
    needs: list[Need] = []

    wished = _table(_table(package.get("devEngines")).get("packageManager"))
    declared = re.match(r"(npm|pnpm|yarn|bun)@(\d+)", str(package.get("packageManager", "")))
    if declared:
        # Within a major version, package managers read each other's lockfiles just fine.
        name = declared[1]
        needs.append(Need(declared[2], f"packageManager in {manifest}", pin=True))
    elif wished.get("name") in LOCKFILES.values():
        name = wished["name"]
        text = str(wished.get("version", ""))
        needs.append(Need(text, f"devEngines.packageManager in {manifest}", pin=True))

    supported = _table(package.get("engines")).get(name)
    if isinstance(supported, str) and supported.strip():
        needs.append(Need(supported, f"engines.{name} in {manifest}"))
    return Manager(name, lockfile, tuple(needs))


def _find_node(repo: Repo, machine: Machine, directory: str, package: dict[str, Any]) -> Tool:
    pinned = _volta_pin(machine, package, "node")
    if pinned:
        return Tool("node", machine.which("node"), pinned)
    extends = "extends" in _table(package.get("volta"))
    return machine.tool("node", cwd=None if extends else where_to_ask(repo, directory))


def _volta_pin(machine: Machine, package: dict[str, Any], name: str) -> str:
    """The version Volta is going to use here. It would download it just to tell us."""
    path = machine.which(name)
    pinned = _table(package.get("volta")).get(name)
    if path and "volta" in os.path.realpath(path).lower() and isinstance(pinned, str):
        return pinned
    return ""


def _check_manager(
    repo: Repo, machine: Machine, directory: str, package: dict[str, Any], manager: Manager
) -> Iterator[Result]:
    name = manager.name
    source = manager.needs[0].source if manager.needs else manager.lockfile

    def fine(message: str) -> Result:
        return Result(Area.TOOLS, name, Status.OK, message, source)

    pinned = _volta_pin(machine, package, name)
    if pinned:
        yield fine(f"{pinned}, provided by Volta")
        return
    tool = machine.tool(name)
    if "corepack" in tool.path:
        yield fine("provided by Corepack, which picks the right version")
        return
    if name == "yarn" and tool.version and _has_bundled_yarn(repo, directory):
        yield fine(f"{tool.version}, hands over to the release bundled with this repo")
        return

    result = judge(name, tool, manager.needs, install_for(machine, name, manager.needs), source)
    if result.status is Status.OK or not tool.version:
        yield result
    elif name == "pnpm" and source.startswith("packageManager") and _major(tool.version) >= 10:
        yield fine(f"{tool.version}, switches to the version this repo pins")
    elif name == "npm":  # npm prints EBADENGINE and carries on
        yield replace(result, status=Status.WARN)
    else:
        yield result


def _major(version: str) -> int:
    head = version.partition(".")[0]
    return int(head) if head.isdigit() else 0


def _has_bundled_yarn(repo: Repo, directory: str) -> bool:
    return "yarnPath:" in repo.text(join(directory, ".yarnrc.yml"))


# --- node_modules ---------------------------------------------------------------------


def _check_packages(
    repo: Repo, directory: str, package: dict[str, Any], manager: Manager
) -> Iterator[Result]:
    fields = ("dependencies", "devDependencies", "workspaces")
    if not any(package.get(field) for field in fields):
        return
    if manager.name == "yarn" and (
        repo.has(join(directory, ".pnp.cjs")) or repo.has(join(directory, ".pnp.js"))
    ):
        message = "installed with Yarn Plug'n'Play"
        yield Result(Area.PACKAGES, "packages", Status.OK, message, join(directory, ".pnp.cjs"))
        return

    name = join(directory, "node_modules")
    source = manager.lockfile or join(directory, "package.json")
    command = ("npm", "ci") if manager.name == "npm" and manager.lockfile else None
    fix = Fix.run(command or (manager.name, "install"), cwd=directory)

    if not repo.names(name) - {".cache", ".vite"}:
        yield Result(Area.PACKAGES, name, Status.FAIL, "not installed", source, fix, setup=True)
        return
    drift = _drift(repo, directory, manager)
    if drift:
        yield Result(Area.PACKAGES, name, Status.WARN, drift, source, fix)
    else:
        yield Result(Area.PACKAGES, name, Status.OK, "up to date", source)


def _drift(repo: Repo, directory: str, manager: Manager) -> str:
    """How node_modules differs from the lockfile, or an empty string."""
    modules = join(directory, "node_modules")
    if manager.name == "npm":
        drift = _npm_drift(repo, manager.lockfile, f"{modules}/.package-lock.json")
        if drift is not None:
            return drift
        marker = f"{modules}/.package-lock.json"
    elif manager.name == "pnpm":
        # pnpm keeps a copy of the lockfile it installed from.
        installed = repo.text(f"{modules}/.pnpm/lock.yaml")
        if installed and installed == repo.text(manager.lockfile):
            return ""
        marker = f"{modules}/.modules.yaml"
    elif manager.name == "yarn":
        marker = repo.first(modules, ".yarn-integrity", ".yarn-state.yml")
    else:
        return ""  # Bun leaves nothing to compare with
    if manager.lockfile and marker and _is_newer(repo, manager.lockfile, marker):
        return f"older than {manager.lockfile}"
    return ""


def _is_newer(repo: Repo, path: str, reference: str) -> bool:
    try:
        changed = (repo.root / path).stat().st_mtime
        return changed > (repo.root / reference).stat().st_mtime + 1
    except OSError:
        return False


def _npm_drift(repo: Repo, lockfile: str, installed_lockfile: str) -> str | None:
    """Compare npm's record of what it installed with the lockfile. None if there is none."""
    try:
        wanted = _table(repo.json(lockfile).get("packages")) if lockfile else {}
        installed = _table(repo.json(installed_lockfile).get("packages"))
    except ManifestError:
        return None
    if not wanted or not installed:
        return None
    changed: list[str] = []
    for path, entry in wanted.items():
        if not path.startswith("node_modules/") or entry.get("link"):
            continue
        present = installed.get(path)
        name = path.rpartition("node_modules/")[2]
        if present is None:
            skippable = ("optional", "devOptional", "dev", "peer")
            if not any(entry.get(flag) for flag in skippable):
                changed.append(name)
        elif present.get("version") != entry.get("version"):
            changed.append(name)
    names = list(dict.fromkeys(changed))
    if not names:
        return ""
    return f"{plural(len(names), 'package')} out of date: {summarize(names, 3)}"


CHECK = Check("Node.js", check, start, test)
