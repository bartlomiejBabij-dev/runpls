"""PHP projects: runtime, extensions, Composer and the vendor folder."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

from ..machine import Machine
from ..model import Area, Fix, Result, Status
from ..recipes import install
from ..repo import Repo, join
from .common import Check, Need, install_for, judge, plural, summarize
from .env import env_files, read_env

PHP_VERSIONS = ("8.4", "8.3", "8.2", "8.1")


def check(repo: Repo, machine: Machine) -> Iterator[Result]:
    for directory in repo.where("composer.json"):
        path = join(directory, "composer.json")
        required = _table(repo.json(path).get("require"))
        constraint = required.get("php")
        needs = []
        if isinstance(constraint, str):
            needs.append(Need(constraint, f"require.php in {path}", dialect="composer"))
        php = machine.tool("php")
        yield judge("php", php, needs, install_for(machine, "php", needs, PHP_VERSIONS), path)
        if php.version:
            yield from _check_extensions(machine, required, path)
        yield judge("composer", machine.tool("composer"), [], install(machine, "composer"), path)
        yield from _check_vendor(repo, directory, required, path)
        yield from _check_app_key(repo, machine, directory)


def _table(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _check_extensions(machine: Machine, required: dict[str, Any], path: str) -> Iterator[Result]:
    wanted = [name[len("ext-") :].lower() for name in required if name.startswith("ext-")]
    if not wanted:
        return
    loaded = {
        line.strip().lower().replace("zend opcache", "opcache")
        for line in machine.run("php", "-m").stdout.splitlines()
    }
    missing = [name for name in wanted if name not in loaded]
    if missing:
        message = f"missing {summarize(missing)}"
        fix = Fix.advice(f"install and enable {summarize(missing)} for this PHP")
        yield Result(Area.TOOLS, "php extensions", Status.FAIL, message, path, fix)
    else:
        yield Result(Area.TOOLS, "php extensions", Status.OK, summarize(wanted), path)


def _check_vendor(
    repo: Repo, directory: str, required: dict[str, Any], path: str
) -> Iterator[Result]:
    if not any("/" in name for name in required):
        return
    name = join(directory, "vendor")
    fix = Fix.run(("composer", "install"), cwd=directory)
    lockfile = join(directory, "composer.lock")
    source = lockfile if repo.has(lockfile) else path
    if not repo.has(f"{name}/autoload.php"):
        yield Result(Area.PACKAGES, name, Status.FAIL, "not installed", source, fix, setup=True)
        return
    wanted = _versions(repo.json(lockfile))
    installed = _versions(repo.json(f"{name}/composer/installed.json"))
    changed = [package for package, version in wanted.items() if installed.get(package) != version]
    if changed and installed:
        message = f"{plural(len(changed), 'package')} out of date: {summarize(changed, 3)}"
        yield Result(Area.PACKAGES, name, Status.WARN, message, source, fix)
    else:
        yield Result(Area.PACKAGES, name, Status.OK, "up to date", source)


def _check_app_key(repo: Repo, machine: Machine, directory: str) -> Iterator[Result]:
    """`No application encryption key has been specified`, the classic of Laravel."""
    values = read_env(repo, directory)
    if not repo.has(join(directory, "artisan")) or values.get("APP_KEY") != "":
        return
    if not machine.env.get("APP_KEY"):
        message = "empty, and Laravel does not serve a page without it"
        fix = Fix.run(("php", "artisan", "key:generate"), cwd=directory)
        source = env_files(repo, directory)[0]
        yield Result(Area.PACKAGES, "APP_KEY", Status.FAIL, message, source, fix, setup=True)


def _versions(lock: dict[str, Any]) -> dict[str, str]:
    packages = lock.get("packages")
    entries = packages if isinstance(packages, list) else []
    return {str(entry.get("name")): str(entry.get("version")) for entry in entries}


def start(repo: Repo, machine: Machine) -> Iterator[str]:
    for directory in repo.where("composer.json"):
        if repo.has(join(directory, "artisan")):
            yield Fix.run(("php", "artisan", "serve"), cwd=directory).text
        elif repo.has(join(directory, "public/index.php")):
            yield Fix.run(("php", "-S", "localhost:8000", "-t", "public"), cwd=directory).text


def test(repo: Repo, machine: Machine) -> Iterator[str]:
    for directory in repo.where("composer.json"):
        scripts = _table(repo.json(join(directory, "composer.json")).get("scripts"))
        if "test" in scripts:
            yield Fix.run(("composer", "test"), cwd=directory).text
        elif repo.has(join(directory, "phpunit.xml.dist")) or repo.has(
            join(directory, "phpunit.xml")
        ):
            yield Fix.run(("vendor/bin/phpunit",), cwd=directory).text


CHECK = Check("PHP", check, start, test)
