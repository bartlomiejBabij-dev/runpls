"""Things that have to be up before the project is: Docker, its ports, local databases."""

from __future__ import annotations

import json
import os
import re
from collections.abc import Iterator
from dataclasses import dataclass, field
from typing import Any

from ..machine import Machine, Output
from ..model import Area, Fix, Result, Status, shell_join
from ..parsers import parse_dotenv
from ..recipes import install
from ..repo import COMPOSE_FILES, Repo
from .common import Check, summarize
from .env import env_files

_DATABASE_URL = re.compile(
    r"(?:jdbc:)?(?P<scheme>[a-z][a-z0-9]*)(?:\+\w+)?://(?:[^@/\s]*@)?"
    r"(?:localhost|127\.0\.0\.1|0\.0\.0\.0|\[::1\])(?::(?P<port>\d{1,5}))?(?:[/?;,]|$)",
    re.IGNORECASE,
)
DATABASES = {
    "postgres": ("PostgreSQL", 5432),
    "postgresql": ("PostgreSQL", 5432),
    "mysql": ("MySQL", 3306),
    "mysql2": ("MySQL", 3306),
    "mariadb": ("MariaDB", 3306),
    "mongodb": ("MongoDB", 27017),
    "redis": ("Redis", 6379),
    "rediss": ("Redis", 6379),
    "amqp": ("RabbitMQ", 5672),
    "nats": ("NATS", 4222),
    "clickhouse": ("ClickHouse", 9000),
    "sqlserver": ("SQL Server", 1433),
}


@dataclass
class Compose:
    """What `docker compose config` makes of a compose file."""

    path: str
    error: str = ""
    ports: dict[int, str] = field(default_factory=dict)  # host port -> service
    networks: list[str] = field(default_factory=list)  # external ones
    volumes: list[str] = field(default_factory=list)  # external ones
    unset: list[str] = field(default_factory=list)  # variables without a value


def check(repo: Repo, machine: Machine) -> Iterator[Result]:
    path = _compose_file(repo)
    if not path:
        return
    # Compose is often just one way to run a project, next to running it directly.
    severity = Status.WARN if repo.has_code else Status.FAIL
    docker = _check_docker(machine, path, severity)
    yield docker
    if machine.has("docker") and not repo.clone_url:
        compose = _read_compose(repo, machine, path)
        yield from _check_compose(repo, machine, compose, severity, docker.status is Status.OK)


# --- Docker ---------------------------------------------------------------------------


def _compose_file(repo: Repo) -> str:
    return next((path for path in (repo.first(d, *COMPOSE_FILES) for d in repo.dirs) if path), "")


def _check_docker(machine: Machine, path: str, severity: Status) -> Result:
    docker = machine.tool("docker")
    if not docker.found:
        podman = machine.tool("podman")
        if podman.version:
            message = f"Podman {podman.version} stands in for it"
            return Result(Area.TOOLS, "docker", Status.OK, message, path)
        fix = install(machine, "docker")
        return Result(Area.TOOLS, "docker", severity, "not installed", path, fix)
    server = machine.run("docker", "version", "--format", "{{.Server.Version}}")
    if server.code != 0:
        message, fix = _explain_docker(machine, server.text)
        return Result(Area.TOOLS, "docker", severity, message, path, fix)
    if machine.run("docker", "compose", "version").code != 0:
        fix = Fix.advice("install the Compose plugin from https://docs.docker.com/compose/install/")
        message = "the compose plugin is missing"
        return Result(Area.TOOLS, "docker", severity, message, path, fix)
    return Result(Area.TOOLS, "docker", Status.OK, f"{server.stdout.strip()}, running", path)


def _explain_docker(machine: Machine, output: str) -> tuple[str, Fix]:
    if "permission denied" in output.lower():
        fix = Fix("sudo usermod -aG docker $USER && newgrp docker")
        return "installed, but your user may not use it", fix
    if machine.os == "linux":
        fix = Fix("sudo systemctl start docker")
    elif machine.has("orb"):
        fix = Fix("orb start")
    elif machine.has("colima"):
        fix = Fix("colima start")
    else:
        fix = Fix("open -a Docker") if machine.os == "macos" else Fix.advice("start Docker Desktop")
    return "installed, but not running", fix


def _read_compose(repo: Repo, machine: Machine, path: str) -> Compose:
    """Let Compose resolve anchors, variables and profiles instead of guessing at YAML."""
    compose = Compose(path)
    file = repo.root / path
    output = machine.run(
        "docker", "compose", "-f", str(file), "config", "--format", "json", cwd=file.parent
    )
    if output.code != 0:
        # Includes from the network are switched off in machine.py. That is no error.
        if "remote resource is disabled" not in output.stderr:
            lines = [line for line in output.stderr.splitlines() if not line.startswith("time=")]
            compose.error = Output(output.code, "", "\n".join(lines)).error
        return compose
    compose.unset = list(dict.fromkeys(re.findall(r'The \\?"(\w+)\\?" variable', output.stderr)))
    try:
        model = json.loads(output.stdout)
    except ValueError:  # Compose v1 only speaks YAML
        return compose
    for name, service in _items(model, "services"):
        for port in service.get("ports") or []:
            published = str(port.get("published", ""))
            if published.isdigit() and port.get("protocol", "tcp") == "tcp":
                compose.ports.setdefault(int(published), name)
    compose.networks = _external(model, "networks")
    compose.volumes = _external(model, "volumes")
    return compose


def _items(model: Any, key: str) -> list[tuple[str, dict[str, Any]]]:
    section = model.get(key) if isinstance(model, dict) else None
    entries = section.items() if isinstance(section, dict) else ()
    return [(name, entry) for name, entry in entries if isinstance(entry, dict)]


def _external(model: Any, key: str) -> list[str]:
    return [entry.get("name", name) for name, entry in _items(model, key) if entry.get("external")]


def _check_compose(
    repo: Repo, machine: Machine, compose: Compose, severity: Status, running: bool
) -> Iterator[Result]:
    path = compose.path
    if compose.error:
        yield from _explain_compose_error(repo, compose, severity)
        return
    if compose.unset:
        message = f"uses {summarize(compose.unset)} without a value"
        fix = Fix.advice(f"set {compose.unset[0]} in .env next to {path}")
        yield Result(Area.CONFIG, path, Status.WARN, message, path, fix)
    if running:
        for kind, wanted in (("network", compose.networks), ("volume", compose.volumes)):
            known = machine.run("docker", kind, "ls", "--format", "{{.Name}}").stdout.split()
            for name in wanted:
                if name not in known:
                    message = f"Docker {kind} {name} does not exist, but is marked as external"
                    fix = Fix(shell_join(("docker", kind, "create", name)))
                    yield Result(Area.SERVICES, path, severity, message, path, fix)

    own = _own_ports(repo, machine, path) if running else set()
    free = []
    for port, service in sorted(compose.ports.items()):
        if port in own or not machine.listening(port):
            free.append(str(port))
            continue
        owner = machine.port_owner(port) or "another program"
        message = f"taken by {owner}, but Compose service {service} wants it"
        fix = Fix.advice(f"stop that program, or change the port in {path}")
        yield Result(Area.SERVICES, f"port {port}", severity, message, path, fix)
    if free:
        name = "ports" if len(free) > 1 else "port"
        message = f"{summarize(free, 6)} {'are' if len(free) > 1 else 'is'} available to Compose"
        yield Result(Area.SERVICES, name, Status.OK, message, path)


def _own_ports(repo: Repo, machine: Machine, path: str) -> set[int]:
    """Ports published by containers of this very project, which are no conflict."""
    folder = os.path.realpath((repo.root / path).parent)
    label = f"label=com.docker.compose.project.working_dir={folder}"
    listing = machine.run("docker", "ps", "--filter", label, "--format", "{{.Ports}}").stdout
    return {int(port) for port in re.findall(r":(\d+)->", listing)}


def _explain_compose_error(repo: Repo, compose: Compose, severity: Status) -> Iterator[Result]:
    path = compose.path
    missing = re.search(r"env file (.+?) not found", compose.error)
    if missing:
        name = os.path.relpath(missing[1], os.path.realpath(repo.root)).replace(os.sep, "/")
        folder, _, base = name.rpartition("/")
        if any(
            f"{base}{suffix}" in repo.names(folder or ".") for suffix in (".example", ".sample")
        ):
            return  # already reported, with a better fix, by the check for .env files
        message = f"wants {name}, which does not exist"
        fix = Fix.advice(f"create {name}")
        yield Result(Area.CONFIG, path, severity, message, path, fix)
        return
    message = compose.error.replace(str(repo.root / path), path)
    fix = Fix(shell_join(("docker", "compose", "-f", path, "config")))
    yield Result(Area.CONFIG, path, severity, message, path, fix)


# --- databases ------------------------------------------------------------------------


def check_databases(repo: Repo, machine: Machine) -> Iterator[Result]:
    """Find connection strings to localhost that nobody is there to answer."""
    path = _compose_file(repo)
    can_ask = path and machine.has("docker") and not repo.clone_url
    compose = _read_compose(repo, machine, path) if can_ask else Compose(path)
    seen: set[int] = set()
    for file in (file for directory in repo.dirs for file in env_files(repo, directory)):
        for variable, value in parse_dotenv(repo.text(file)).items():
            match = _DATABASE_URL.match(value)
            known = DATABASES.get(match["scheme"].lower()) if match else None
            if not match or not known:
                continue
            label, default_port = known
            port = int(match["port"] or default_port)
            if port in seen:
                continue
            seen.add(port)
            source = f"{variable} in {file}"
            if machine.listening(port):
                message = f"answers on localhost:{port}"
                yield Result(Area.SERVICES, label, Status.OK, message, source)
            else:
                message = f"nothing answers on localhost:{port}"
                fix = _start_database(compose, label, port)
                yield Result(Area.SERVICES, label, Status.FAIL, message, source, fix, setup=True)


def _start_database(compose: Compose, label: str, port: int) -> Fix:
    service = compose.ports.get(port)
    if not service:
        return Fix.advice(f"start {label} on port {port}")
    return Fix(shell_join(("docker", "compose", *_flags(compose.path), "up", "-d", service)))


def _flags(path: str) -> tuple[str, ...]:
    """Compose finds its own files in the current folder; elsewhere it needs a hint."""
    return () if path in COMPOSE_FILES else ("-f", path)


def start(repo: Repo, machine: Machine) -> Iterator[str]:
    path = _compose_file(repo)
    if path and not repo.has_code:
        yield shell_join(("docker", "compose", *_flags(path), "up"))


CHECK = Check("Docker Compose", check, start)
DATABASES_CHECK = Check("Databases", check_databases, is_stack=False)
