"""Run every check against a repo and a machine, and boil the outcome down to a Report."""

from __future__ import annotations

from collections.abc import Iterable, Iterator
from concurrent.futures import ThreadPoolExecutor
from typing import Callable

from .checks import CHECKS
from .checks.common import Check
from .machine import Machine
from .model import Area, Fix, Report, Result, Status
from .repo import ManifestError, Repo

MAX_COMMANDS = 3
ISSUES = "https://github.com/bartlomiejBabij-dev/runpls/issues"


def scan(repo: Repo, machine: Machine) -> Report:
    # Nearly all the time goes into waiting for `tool --version`, so threads pay off.
    with ThreadPoolExecutor(max_workers=len(CHECKS)) as pool:
        batches = list(pool.map(lambda check: _run(check, repo, machine), CHECKS))
    results = _unique([result for batch in batches for result in batch])
    stacks = dict.fromkeys(
        check.title for check, batch in zip(CHECKS, batches) if check.is_stack and batch
    )
    commands = _commands([check.start for check in CHECKS], repo, machine) or _commands(
        [check.test for check in CHECKS], repo, machine
    )
    return Report(
        repo.name,
        tuple(stacks),
        tuple(sorted(results, key=lambda result: result.area)),
        tuple(commands),
        repo.clone_url,
    )


def _run(check: Check, repo: Repo, machine: Machine) -> list[Result]:
    """Collect what a check has to say. One that crashes must not take the others down."""
    results: list[Result] = []
    try:
        results.extend(check.run(repo, machine))
    except ManifestError as error:
        fix = Fix.advice(f"repair {error.path}")
        results.append(Result(Area.SOURCE, error.path, Status.FAIL, error.reason, error.path, fix))
    except Exception as error:  # a bug in runpls is no reason to leave the user empty-handed
        message = f"check skipped, {type(error).__name__}: {error}"
        fix = Fix.advice(f"please report this at {ISSUES}")
        results.append(Result(Area.SOURCE, check.title, Status.WARN, message, "", fix))
    return results


def _unique(results: list[Result]) -> Iterator[Result]:
    """Say things once. A monorepo checks the same Node.js for each of its packages.

    Good news about something that also has a problem would only confuse, so it goes too.
    """
    seen = {result.name for result in results if result.status is not Status.OK}
    for result in results:
        key = result.name
        if result.status is not Status.OK:
            key += f"\n{result.fix.text if result.fix else result.message}"
        if key not in seen:
            seen.add(key)
            yield result


def _commands(
    sources: list[Callable[[Repo, Machine], Iterable[str]]], repo: Repo, machine: Machine
) -> list[str]:
    commands: dict[str, None] = {}
    for source in sources:
        try:
            commands.update(dict.fromkeys(source(repo, machine)))
        except Exception:  # whatever is wrong has been reported by the check itself
            continue
    return list(commands)[:MAX_COMMANDS]
