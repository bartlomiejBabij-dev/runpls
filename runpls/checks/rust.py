"""Rust crates. Cargo fetches dependencies by itself, so only the toolchain matters."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

from ..machine import Machine
from ..model import Area, Fix, Result, Status
from ..repo import Repo, join
from .common import Check, Need, install_for, judge


def check(repo: Repo, machine: Machine) -> Iterator[Result]:
    for directory in repo.where("Cargo.toml"):
        needs = _needs(repo, directory)
        channel, source = _toolchain(repo, directory)
        if channel and machine.has("rustup"):
            installed = machine.run("rustup", "toolchain", "list").stdout
            ready = any(line.startswith(channel) for line in installed.splitlines())
            action = "installed" if ready else "downloaded by rustup on first use"
            message = f"toolchain {channel}, {action}"
            yield Result(Area.TOOLS, "rust", Status.OK, message, source)
            continue
        if channel[:1].isdigit():
            needs.append(Need(channel, source, pin=True))
        rustc = machine.tool("rustc")
        path = join(directory, "Cargo.toml")
        yield judge("rust", rustc, needs, install_for(machine, "rust", needs), path)


def _needs(repo: Repo, directory: str) -> list[Need]:
    path = join(directory, "Cargo.toml")
    manifest = repo.toml(path)
    for table in (manifest, manifest.get("workspace")):
        package: Any = table.get("package") if isinstance(table, dict) else None
        version = package.get("rust-version") if isinstance(package, dict) else None
        if isinstance(version, str):
            return [Need(f">={version}", f"rust-version in {path}")]
    return []


def _toolchain(repo: Repo, directory: str) -> tuple[str, str]:
    """The channel a toolchain file asks for, such as `1.80.0` or `nightly`, and its path."""
    path = repo.first(directory, "rust-toolchain.toml", "rust-toolchain")
    if not path:
        return "", ""
    text = repo.text(path)
    if "[toolchain]" in text:
        toolchain = repo.toml(path).get("toolchain", {})
        return str(toolchain.get("channel", "")), path
    return repo.word(path), path


def start(repo: Repo, machine: Machine) -> Iterator[str]:
    """Run the binary that matters, provided it is clear which one that is."""
    root = repo.toml("Cargo.toml")
    if repo.has("Cargo.toml") and (
        repo.has("src/main.rs") or len(root.get("bin", [])) == 1 or _package(root, "default-run")
    ):
        yield "cargo run"
        return
    binaries = {}
    for directory in (path for path in repo.dirs if repo.has(join(path, "Cargo.toml"))):
        if repo.first(directory, "main.rs") or repo.first(join(directory, "src"), "main.rs"):
            binaries[_package(repo.toml(join(directory, "Cargo.toml")), "name")] = directory
    binaries.pop("xtask", None)  # Rust's answer to a Makefile
    namesake = repo.name.rpartition("/")[2]
    # With a package.json in the root, the way to start is most likely written down there.
    is_clear = len(binaries) == 1 and not repo.has("package.json")
    name = next(iter(binaries), "") if is_clear else namesake
    if name in binaries:
        if repo.has("Cargo.toml"):
            yield Fix.run(("cargo", "run", "-p", name)).text
        else:
            yield Fix.run(("cargo", "run"), cwd=binaries[name]).text


def _package(manifest: dict[str, Any], key: str) -> str:
    package = manifest.get("package")
    return str(package.get(key, "")) if isinstance(package, dict) else ""


def test(repo: Repo, machine: Machine) -> Iterator[str]:
    for directory in repo.where("Cargo.toml"):
        yield Fix.run(("cargo", "test"), cwd=directory).text


CHECK = Check("Rust", check, start, test)
