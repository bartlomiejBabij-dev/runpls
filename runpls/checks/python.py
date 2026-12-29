"""Python projects: interpreter, project tool, virtualenv and what is installed in it."""

from __future__ import annotations

import base64
import glob
import hashlib
import os
import re
from collections.abc import Iterator
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

from .. import model
from ..machine import Machine, Tool
from ..model import Area, Fix, Result, Status, Step, in_folder, shell_join
from ..parsers import parse_tool_versions
from ..repo import Repo, join
from .common import Check, Need, install_for, judge, plural, suggest, summarize, where_to_ask

PYTHON_VERSIONS = ("3.13", "3.12", "3.14", "3.11", "3.10", "3.9", "3.8")
MARKERS = {"requirements.txt", "setup.py", "Pipfile", "environment.yml", "uv.lock", "poetry.lock"}

# Files that usually hold the application object, most specific framework first.
ENTRY_FILES = (
    "main.py",
    "app.py",
    "app/main.py",
    "src/main.py",
    "api/main.py",
    "server.py",
    "run.py",
    "bot.py",
    "launch.py",
)


@dataclass(frozen=True)
class Project:
    directory: str
    tool: str  # uv, poetry, pdm, pipenv, conda or pip
    settings: dict[str, Any]  # the parsed pyproject.toml
    lockfile: str = ""

    def path(self, name: str) -> str:
        return join(self.directory, name)

    @property
    def metadata(self) -> dict[str, Any]:
        return _table(self.settings.get("project"))

    @property
    def poetry(self) -> dict[str, Any]:
        return _table(_table(self.settings.get("tool")).get("poetry"))


@dataclass(frozen=True)
class Environment:
    path: Path
    label: str
    version: str = ""
    folder: str = ""  # its name when it lives inside the project

    @property
    def python(self) -> Path:
        return self.path / ("Scripts/python.exe" if model.WINDOWS else "bin/python")


def check(repo: Repo, machine: Machine) -> Iterator[Result]:
    for project in _projects(repo):
        needs = _python_needs(repo, project)
        environment = _find_environment(repo, machine, project)
        interpreter = _find_interpreter(repo, machine, project, needs)
        if project.tool != "pip":
            yield _check_project_tool(machine, project)
        yield _check_python(machine, project, environment, interpreter, needs)
        yield from _check_packages(repo, project, environment, interpreter)


# --- project --------------------------------------------------------------------------


def _table(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _projects(repo: Repo) -> list[Project]:
    projects = []
    for directory in repo.dirs:
        names = repo.names(directory)
        settings = repo.toml(join(directory, "pyproject.toml"))
        tools = _table(settings.get("tool"))
        # A pyproject.toml that only configures linters does not make a Python project.
        is_package = bool({"project", "build-system"} & settings.keys()) or "poetry" in tools
        if is_package or MARKERS & names:
            projects.append(_identify(directory, names, settings, tools))
            if directory == ".":
                break
    return projects


def _identify(
    directory: str, names: frozenset[str], settings: dict[str, Any], tools: dict[str, Any]
) -> Project:
    for tool, lockfile, declared in (
        ("uv", "uv.lock", "uv" in tools),
        ("poetry", "poetry.lock", "poetry" in tools),
        ("pdm", "pdm.lock", "pdm" in tools),
        ("pipenv", "Pipfile.lock", "Pipfile" in names),
    ):
        if lockfile in names or declared:
            path = join(directory, lockfile) if lockfile in names else ""
            return Project(directory, tool, settings, path)
    if "environment.yml" in names and not {"requirements.txt", "pyproject.toml"} & names:
        return Project(directory, "conda", settings)
    return Project(directory, "pip", settings)


def _python_needs(repo: Repo, project: Project) -> list[Need]:
    pyproject = project.path("pyproject.toml")
    setup_py = project.path("setup.py")
    setup_cfg = project.path("setup.cfg")
    conda = project.path("environment.yml")
    pipfile = project.path("Pipfile")
    candidates = [
        Need(
            project.metadata.get("requires-python", ""),
            f"requires-python in {pyproject}",
            dialect="pep440",
        ),
        Need(
            _table(project.poetry.get("dependencies")).get("python", ""),
            f"python in {pyproject}",
            dialect="pep440",
        ),
        Need(
            _search(repo, setup_py, r"python_requires\s*=\s*[\"']([^\"']+)"),
            f"python_requires in {setup_py}",
            dialect="pep440",
        ),
        Need(
            _search(repo, setup_cfg, r"(?m)^python_requires\s*=\s*(.+)$"),
            f"python_requires in {setup_cfg}",
            dialect="pep440",
        ),
        Need(_table(repo.toml(pipfile).get("requires")).get("python_version", ""), pipfile),
        Need(_search(repo, conda, r"(?m)^\s*-\s*[\"']?python\s*([<>=!][^\"'#\n]*)"), conda),
    ]
    for folder in dict.fromkeys((project.directory, ".")):
        path = join(folder, ".python-version")
        candidates.append(Need(repo.word(path), path, pin=True))
        path = join(folder, ".tool-versions")
        tools = parse_tool_versions(repo.text(path))
        candidates.append(Need(tools.get("python", ""), path, pin=True))
        path = join(folder, "mise.toml")
        mise = _table(repo.toml(path).get("tools")).get("python", "")
        candidates.append(Need(mise, path, pin=True))
    return [need for need in candidates if isinstance(need.text, str) and need.text.strip()]


def _search(repo: Repo, path: str, pattern: str) -> str:
    match = re.search(pattern, repo.text(path))
    return match[1].strip() if match else ""


# --- tools ----------------------------------------------------------------------------


def _check_project_tool(machine: Machine, project: Project) -> Result:
    defaults = {"pipenv": "Pipfile", "conda": "environment.yml"}
    source = project.lockfile or project.path(defaults.get(project.tool, "pyproject.toml"))
    uv = _table(_table(project.settings.get("tool")).get("uv"))
    needs = []
    if project.tool == "uv" and isinstance(uv.get("required-version"), str):
        origin = f"required-version in {project.path('pyproject.toml')}"
        needs.append(Need(uv["required-version"], origin, dialect="pep440"))
    names = ("conda", "mamba", "micromamba") if project.tool == "conda" else (project.tool,)
    tools = [machine.tool(name) for name in names]
    tool = next((tool for tool in tools if tool.found), tools[0])
    return judge(project.tool, tool, needs, install_for(machine, project.tool, needs), source)


def _find_interpreter(repo: Repo, machine: Machine, project: Project, needs: list[Need]) -> Tool:
    """The first Python on PATH that satisfies the project, else the default one."""
    folder = where_to_ask(repo, project.directory)
    default = machine.tool("python3", cwd=folder)
    if not default.version:  # Windows calls it python
        plain = machine.tool("python", cwd=folder)
        default = plain if plain.version else default
    names = [f"python3.{minor}" for minor in range(20, 7, -1)]
    for tool in (default, *(machine.tool(name, cwd=folder) for name in names)):
        if tool.version and judge("python", tool, needs, Fix("")).status is Status.OK:
            return tool
    return default


def _check_python(
    machine: Machine,
    project: Project,
    environment: Environment | None,
    interpreter: Tool,
    needs: list[Need],
) -> Result:
    if environment and environment.version:
        tool = Tool("python", str(environment.python), environment.version)
        result = judge("python", tool, needs, _recreate(project, environment, interpreter))
        if result.status is Status.OK:
            return result
        return replace(result, message=f"{environment.label} uses {result.message}")

    fix = install_for(machine, "python", needs, PYTHON_VERSIONS)
    result = judge("python", interpreter, needs, fix)
    if result.status is not Status.OK and project.tool == "uv" and machine.has("uv"):
        message = "uv downloads the version this repo needs"
        return replace(result, status=Status.OK, message=message, fix=None)
    if result.status is Status.OK and interpreter.command.startswith("python3."):
        return replace(result, message=f"{result.message}, installed as {interpreter.command}")
    return result


# --- environments ---------------------------------------------------------------------


def _find_environment(repo: Repo, machine: Machine, project: Project) -> Environment | None:
    """The virtualenv this project would use, judged by files alone. Nothing is executed."""
    for directory in dict.fromkeys((project.directory, ".")):
        for name in (".venv", "venv", "env"):
            path = join(directory, name)
            if repo.has(join(path, "pyvenv.cfg")):
                folder = name if directory == project.directory else ""
                return _environment(repo.root / path, path, folder)
    for path_outside in _tool_environments(repo, machine, project):
        return _environment(path_outside, f"{project.tool} env")
    active = machine.env.get("VIRTUAL_ENV", "")
    if active and os.path.isdir(active):
        return _environment(Path(active), "active virtualenv")
    conda = machine.env.get("CONDA_PREFIX", "")
    if project.tool in ("conda", "pip") and "envs" in Path(conda).parts:
        return Environment(Path(conda), "conda env")
    return None


def _environment(path: Path, label: str, folder: str = "") -> Environment:
    try:
        config = (path / "pyvenv.cfg").read_text(encoding="utf-8", errors="replace")
    except OSError:
        config = ""
    version = re.search(r"(?m)^version(?:_info)?\s*=\s*(\d+\.\d+(?:\.\d+)?)", config)
    return Environment(path, label, version[1] if version else "", folder)


def _tool_environments(repo: Repo, machine: Machine, project: Project) -> Iterator[Path]:
    """Poetry, Pipenv and Conda keep environments outside the project by default."""
    folder = (repo.root / project.directory).resolve()
    if project.tool == "poetry":
        name = _normalize(str(project.metadata.get("name") or project.poetry.get("name") or ""))
        prefix = f"{name[:42]}-{_fingerprint(os.path.normcase(str(folder)))}-py"
        for cache in (
            machine.env.get("POETRY_CACHE_DIR", ""),
            machine.home / ".cache/pypoetry",
            machine.home / "Library/Caches/pypoetry",
            machine.home / "AppData/Local/pypoetry/Cache",
        ):
            if cache:
                yield from Path(cache, "virtualenvs").glob(f"{glob.escape(prefix)}*")
    elif project.tool == "pipenv":
        default = ".virtualenvs" if model.WINDOWS else ".local/share/virtualenvs"
        home = Path(machine.env.get("WORKON_HOME") or machine.home / default)
        path = home / f"{folder.name}-{_fingerprint(str(folder / 'Pipfile'))}"
        if path.is_dir():
            yield path
    elif project.tool == "conda":
        name = _search(repo, project.path("environment.yml"), r"(?m)^name:\s*(\S+)")
        try:
            known = (machine.home / ".conda/environments.txt").read_text(encoding="utf-8")
        except OSError:
            return
        yield from (Path(line) for line in known.splitlines() if Path(line).name == name)


def _fingerprint(text: str) -> str:
    """The suffix Poetry and Pipenv derive from the project path."""
    return base64.urlsafe_b64encode(hashlib.sha256(text.encode()).digest()).decode()[:8]


def _install_step(repo: Repo, project: Project, folder: str = ".venv") -> Step:
    if project.tool == "pipenv":
        return ("pipenv", "install", "--dev")
    if project.tool == "conda":
        return ("conda", "env", "create", "-f", "environment.yml")
    if project.tool != "pip":
        return (project.tool, "sync" if project.tool == "uv" else "install")
    has_requirements = repo.has(project.path("requirements.txt"))
    target = ("-r", "requirements.txt") if has_requirements else ("-e", ".")
    return (_executable(folder, "python"), "-m", "pip", "install", *target)


def _executable(folder: str, name: str) -> str:
    return rf"{folder}\Scripts\{name}" if model.WINDOWS else f"{folder}/bin/{name}"


def _create_steps(repo: Repo, project: Project, interpreter: Tool) -> tuple[Step, ...]:
    install = _install_step(repo, project)
    if project.tool != "pip":
        return (install,)
    needs = _python_needs(repo, project)
    command = interpreter.command
    if judge("python", interpreter, needs, Fix("")).status is Status.FAIL and not model.WINDOWS:
        # By the time these steps run, the version suggested above will be there.
        command = "python" + ".".join(suggest(needs, PYTHON_VERSIONS).split(".")[:2])
    return ((command, "-m", "venv", ".venv"), install)


def _recreate(project: Project, environment: Environment, interpreter: Tool) -> Fix:
    """Replacing an environment throws things away, so mostly this is advice, not a step."""
    if project.tool == "uv":
        return Fix.run(("uv", "sync"), cwd=project.directory)
    if project.tool == "pip":
        path = environment.folder or str(environment.path)
        command = shell_join((interpreter.command, "-m", "venv", "--clear", path))
        return Fix(in_folder(project.directory, command))
    commands = {
        "poetry": "poetry env remove --all && poetry install",
        "pdm": "pdm venv remove in-project && pdm install",
        "pipenv": "pipenv --rm && pipenv install --dev",
        "conda": "conda env update -f environment.yml --prune",
    }
    return Fix(in_folder(project.directory, commands[project.tool]))


# --- packages -------------------------------------------------------------------------


def _check_packages(
    repo: Repo, project: Project, environment: Environment | None, interpreter: Tool
) -> Iterator[Result]:
    wanted, pins, source = _requirements(repo, project)
    if not wanted and not project.lockfile and project.tool != "conda":
        return  # nothing to install, so no virtualenv to miss

    if environment is None:
        fix = Fix.run(*_create_steps(repo, project, interpreter), cwd=project.directory)
        name = project.path(".venv") if project.tool in ("pip", "uv", "pdm") else "virtualenv"
        message = "not created, so nothing is installed yet"
        yield Result(Area.PACKAGES, name, Status.FAIL, message, source, fix, setup=True)
        return
    label = environment.label
    if environment.version and not os.path.exists(environment.python):
        message = "broken: the Python it was made with is gone"
        fix = _recreate(project, environment, interpreter)
        yield Result(Area.PACKAGES, label, Status.FAIL, message, source, fix)
        return

    installed = _installed(environment)
    if not installed and wanted and not environment.version:
        return  # a layout we do not know, so there is nothing to compare
    fix = Fix.run(
        _install_step(repo, project, environment.folder or ".venv"), cwd=project.directory
    )
    missing = [name for name in wanted if _normalize(name) not in installed]
    changed = [
        f"{name} {installed[name]}, wants {' or '.join(sorted(versions))}"
        for name, versions in pins.items()
        if name in installed and not any(_same(installed[name], pin) for pin in versions)
    ]
    if missing:
        message = f"{plural(len(missing), 'package')} not installed: {summarize(missing)}"
        yield Result(Area.PACKAGES, label, Status.FAIL, message, source, fix)
    elif changed:
        message = f"{plural(len(changed), 'package')} out of date: {summarize(changed, 1)}"
        yield Result(Area.PACKAGES, label, Status.WARN, message, source, fix)
    else:
        yield Result(Area.PACKAGES, label, Status.OK, "packages are up to date", source)


def _normalize(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def _same(installed: str, pinned: str) -> bool:
    """Whether two version strings mean the same release: 4.2 is 4.2.0, 2.3+cpu is 2.3."""
    if "+" not in pinned:
        installed = installed.partition("+")[0]
    return re.sub(r"(\.0)+$", "", installed) == re.sub(r"(\.0)+$", "", pinned)


def _installed(environment: Environment) -> dict[str, str]:
    """Installed distributions as {normalized name: version}, read from folder names."""
    packages: dict[str, str] = {}
    folders = [*environment.path.glob("lib/python*/site-packages")]
    folders.append(environment.path / "Lib" / "site-packages")
    for entry in (entry for folder in folders for entry in folder.glob("*-info")):
        match = re.fullmatch(r"(.+?)-([^-]+)(?:-py[\d.]+)?\.(?:dist|egg)-info", entry.name)
        if match:
            packages[_normalize(match[1])] = match[2]
    return packages


def _requirements(repo: Repo, project: Project) -> tuple[list[str], dict[str, set[str]], str]:
    """What has to be installed: direct dependencies, exact versions, and who says so."""
    if project.tool == "conda":
        return [], {}, project.path("environment.yml")
    if project.tool == "pip" and repo.has(project.path("requirements.txt")):
        path = project.path("requirements.txt")
        found = list(_read_requirements(repo, path, set()))
        exact = {_normalize(name): {version} for name, version in found if version}
        return [name for name, _ in found], exact, path

    names = [name for name, _ in map(_requirement, _strings(project.metadata, "dependencies"))]
    tables = [_table(project.poetry.get("dependencies"))]
    if project.tool == "pipenv":
        tables = [_table(repo.toml(project.path("Pipfile")).get("packages"))]
    for name, spec in (item for table in tables for item in table.items()):
        conditional = {"optional", "markers", "python", "platform"} & _table(spec).keys()
        if name != "python" and not conditional and not isinstance(spec, list):
            names.append(name)
    default = "Pipfile" if project.tool == "pipenv" else "pyproject.toml"
    return (
        [name for name in names if name],
        _locked(repo, project),
        (project.lockfile or project.path(default)),
    )


def _strings(table: dict[str, Any], key: str) -> list[str]:
    value = table.get(key)
    return [item for item in value if isinstance(item, str)] if isinstance(value, list) else []


def _locked(repo: Repo, project: Project) -> dict[str, set[str]]:
    """Every version a lockfile allows, as {normalized name: versions}."""
    pins: dict[str, set[str]] = {}
    if project.lockfile.endswith("Pipfile.lock"):
        lock = repo.json(project.lockfile)
        for section in ("default", "develop"):
            for name, entry in _table(lock.get(section)).items():
                version = str(_table(entry).get("version", "")).lstrip("=")
                if version:
                    pins.setdefault(_normalize(name), set()).add(version)
    elif project.lockfile:
        # uv, Poetry and PDM share this shape, and a regex reads megabytes in no time.
        entry_pattern = r'\[\[package\]\]\r?\nname = "([^"]+)"\r?\nversion = "([^"]+)"'
        for name, version in re.findall(entry_pattern, repo.text(project.lockfile)):
            pins.setdefault(_normalize(name), set()).add(version)
    return pins


def _read_requirements(repo: Repo, path: str, seen: set[str]) -> Iterator[tuple[str, str]]:
    seen.add(path)
    for line in repo.text(path).replace("\\\n", " ").splitlines():
        line = re.split(r"(?:^|\s)#|\s--", line, maxsplit=1)[0].strip()
        include = re.fullmatch(r"(?:-r|--requirement)[\s=]*(\S+)", line)
        if include:
            nested = os.path.normpath(join(path.rpartition("/")[0], include[1])).replace("\\", "/")
            if nested not in seen and not nested.startswith(".."):
                yield from _read_requirements(repo, nested, seen)
            continue
        name, version = _requirement(line)
        if name:
            yield name, version


def _requirement(line: str) -> tuple[str, str]:
    """The name and, for `==` pins, the version. Conditional requirements come back empty."""
    match = re.fullmatch(
        r"([A-Za-z0-9][\w.-]*)\s*(?:\[[^\]]*\])?\s*((?:[<>=!~@(]|$).*)", line.strip()
    )
    if not match or ";" in line:
        return "", ""
    exact = re.fullmatch(r"===?\s*([^\s,*]+)", match[2])
    return match[1], exact[1] if exact else ""


# --- commands -------------------------------------------------------------------------


def start(repo: Repo, machine: Machine) -> Iterator[str]:
    for project in _projects(repo):
        command = _start_command(repo, project)
        if command:
            yield _in_environment(repo, machine, project, command)


def test(repo: Repo, machine: Machine) -> Iterator[str]:
    for project in _projects(repo):
        mentions = "".join(
            repo.text(project.path(name))
            for name in ("pyproject.toml", "requirements.txt", "requirements-dev.txt", "tox.ini")
        )
        if "pytest" in mentions or repo.has(project.path("pytest.ini")):
            yield _in_environment(repo, machine, project, ("pytest",))
        elif repo.has(project.path("tests")):
            yield _in_environment(repo, machine, project, ("python", "-m", "unittest"))


def _start_command(repo: Repo, project: Project) -> Step:
    if repo.has(project.path("manage.py")):
        return ("python", "manage.py", "runserver")
    for name in ENTRY_FILES:
        text = repo.text(project.path(name))
        module = name[: -len(".py")].replace("/", ".")
        application = re.search(r"(?m)^(\w+)\s*(?::[^=\n]+)?=\s*(?:\w+\.)?(FastAPI|Flask)\(", text)
        if application and application[2] == "FastAPI":
            return ("uvicorn", f"{module}:{application[1]}", "--reload")
        if application:
            return ("flask", "--app", module, "run")
        if re.search(r"(?m)^(?:import|from) streamlit", text):
            return ("streamlit", "run", name)
        if "__main__" in text:
            return ("python", name)
    scripts = _table(project.metadata.get("scripts")) or _table(project.poetry.get("scripts"))
    for script, target in scripts.items():
        package = str(target).partition(":")[0].partition(".")[0]
        if any(repo.has(project.path(f"{home}{package}/__main__.py")) for home in ("", "src/")):
            return ("python", "-m", package)
        return (script,)
    return ()


def _in_environment(repo: Repo, machine: Machine, project: Project, command: Step) -> str:
    """Prefix a command so that it works without activating anything first."""
    if project.tool in ("uv", "poetry", "pdm", "pipenv"):
        command = (project.tool, "run", *command)
    elif project.tool == "pip" and not machine.env.get("VIRTUAL_ENV"):
        environment = _find_environment(repo, machine, project)
        if environment or _requirements(repo, project)[0]:
            folder = (environment.folder if environment else "") or ".venv"
            command = (_executable(folder, command[0]), *command[1:])
        elif command[0] == "python" and not model.WINDOWS:
            command = ("python3", *command[1:])
    return Fix.run(command, cwd=project.directory).text


CHECK = Check("Python", check, start, test)
