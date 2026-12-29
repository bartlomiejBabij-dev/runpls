"""Environment variables: the .env file, and variables the code cannot do without.

Only names are ever reported. Values may be secrets, so they stay out of every message.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Iterator

from .. import model
from ..machine import Machine
from ..model import Area, Fix, Result, Status, in_folder
from ..parsers import parse_dotenv
from ..repo import COMPOSE_FILES, TASK_FILES, Repo, join
from .common import Check, plural, summarize

ENV_FILES = (
    ".env",
    ".env.local",
    ".env.development",
    ".env.development.local",
    ".dev.vars",
)
_SUFFIX = r"(?:example|sample|template|tmpl|dist|default)"
_PLACEHOLDER = re.compile(
    r"^<.+>$|^\[.+\]$|^x{3,}$|\.\.\.$|\byour[-_ ]|^(?:replace|insert|todo|fixme|placeholder)\b"
    r"|replace[-_ ]?(?:me|this|with)|[-_ ]here$",
    re.IGNORECASE,
)

# Reads that fail, instead of falling back to something, when the variable is not set.
_HARD_READS = {
    ".py": (r"\bos\.environ\[\s*[\"']([A-Z][A-Z0-9_]+)[\"']\s*\](?!\s*=[^=])",),
    ".rb": (r"\bENV\.fetch\(\s*[\"']([A-Z][A-Z0-9_]+)[\"']\s*\)(?!\s*(?:\{|do\b))",),
    ".rs": (r"\benv::var\(\s*\"([A-Z][A-Z0-9_]+)\"\s*\)\s*\.\s*(?:unwrap|expect)\(",),
    ".js": (
        r"\bprocess\.env\.([A-Z][A-Z0-9_]+)!",
        r"\bif\s*\(\s*!\s*process\.env\.([A-Z][A-Z0-9_]+)\s*\)\s*\{?\s*throw\b",
    ),
}
_JAVASCRIPT = (".js", ".jsx", ".mjs", ".cjs", ".ts", ".tsx", ".mts")
_WRITES = re.compile(
    r"\benviron\[\s*[\"'](\w+)[\"']\s*\]\s*=(?!=)"
    r"|\benviron\.setdefault\(\s*[\"'](\w+)"
    r"|\bENV\[\s*[\"'](\w+)[\"']\s*\]\s*(?:\|\|)?=(?!=)"
    r"|\benv::set_var\(\s*\"(\w+)"
    r"|\bprocess\.env\.(\w+)\s*(?:\?\?|\|\|)?=(?!=)"
)

# Set by the system, the shell or whatever launches the program.
_AMBIENT = re.compile(
    r"^(?:CI|DEBUG|DISPLAY|EDITOR|HOME|HOST|HOSTNAME|LANG|LOGNAME|NODE_ENV|OUT_DIR|PATH|PORT|PROFILE"
    r"|PWD|PYTHONPATH|RACK_ENV|RAILS_ENV|SHELL|TARGET|TEMP|TERM|TMP|TMPDIR|USER|USERNAME"
    r"|VIRTUAL_ENV|RANK|LOCAL_RANK|WORLD_SIZE|CUDA_VISIBLE_DEVICES|DJANGO_SETTINGS_MODULE)$"
    r"|^(?:APPDATA|AWS_LAMBDA|CARGO|COLAB|CONDA|GITHUB|GITLAB|K_|KAGGLE|KUBERNETES|LC|LOCALAPPDATA"
    r"|MASTER|NETLIFY|NPM|OMPI|PROGRAM|PYTEST|RUNNER|SLURM|SYSTEM|TEST|USERPROFILE|VERCEL|WIN|XDG)"
)


def check(repo: Repo, machine: Machine) -> Iterator[Result]:
    for directory in repo.dirs:
        for template, target in _templates(repo, directory).items():
            yield from _check_template(repo, machine, directory, template, target)
    if not repo.clone_url:
        yield from _check_code(repo, machine)


def env_files(repo: Repo, directory: str) -> list[str]:
    """The .env files in `directory`, or the templates they are going to be made from."""
    return _present(repo, directory) or list(_templates(repo, directory))


def read_env(repo: Repo, directory: str) -> dict[str, str]:
    return _read(repo, env_files(repo, directory))


def _present(repo: Repo, directory: str) -> list[str]:
    return [join(directory, name) for name in ENV_FILES if name in repo.names(directory)]


def _read(repo: Repo, paths: Iterable[str]) -> dict[str, str]:
    values: dict[str, str] = {}
    for path in paths:
        values.update(parse_dotenv(repo.text(path)))
    return values


def _templates(repo: Repo, directory: str) -> dict[str, str]:
    """Paths like `.env.example`, each with the path people are supposed to copy it to."""
    found: dict[str, str] = {}
    for name in sorted(repo.names(directory)):
        target = join(directory, _target(name))
        if _target(name) in ENV_FILES and target not in found.values():
            found[join(directory, name)] = target
    return found


def _target(name: str) -> str:
    match = re.fullmatch(rf"(\.env(?:\.[\w-]+)??|\.dev\.vars)[._-]{_SUFFIX}", name)
    if match:
        return match[1]
    if re.fullmatch(rf"\.?{_SUFFIX}\.env|env[._-]{_SUFFIX}|\.env\.{_SUFFIX}\.local", name):
        return ".env"
    return ""


def _check_template(
    repo: Repo, machine: Machine, directory: str, template: str, target: str
) -> Iterator[Result]:
    wanted = parse_dotenv(repo.text(template))
    if not wanted:
        return
    present = _present(repo, directory)
    # direnv exports what an .envrc defines, so that counts too.
    direnv = (".envrc", join(directory, ".envrc"))
    values = _read(repo, (*direnv, *_present(repo, "."), *present))
    absent = [key for key in wanted if key not in values and key not in machine.env]
    source = template.rpartition("/")[2]

    # A more specific file can stand in for .env, but a .env cannot do so for .env.local.
    if target not in present and (not present or target != join(directory, ".env")) and absent:
        message = f"missing, {source} lists {plural(len(wanted), 'variable')}"
        fix = Fix.run(("cp", source, target.rpartition("/")[2]), cwd=directory)
        status = Status.WARN if present else Status.FAIL
        yield Result(Area.CONFIG, target, status, message, template, fix, setup=True)
        return

    place = target if target in present or not present else present[0]
    if absent:
        message = f"lacks {summarize(absent)}, listed in {source}"
        fix = _add(absent, source, place.rpartition("/")[2], directory)
        yield Result(Area.CONFIG, place, Status.WARN, message, template, fix)
    untouched = [
        key
        for key, example in wanted.items()
        if values.get(key) == example and _PLACEHOLDER.search(example) and key not in machine.env
    ]
    if untouched:
        message = f"still has the example value of {summarize(untouched)}"
        fix = Fix.advice(f"edit {place}")
        yield Result(Area.CONFIG, place, Status.WARN, message, template, fix)
    if not absent and not untouched:
        empty = [key for key in wanted if not values.get(key) and not machine.env.get(key)]
        message = f"sets everything {source} lists"
        if not present:
            message = f"not needed, everything {source} lists is set already"
        elif empty:
            message += f" ({summarize(empty, 3)} left empty)"
        yield Result(Area.CONFIG, place, Status.OK, message, template)


def _add(names: list[str], source: str, target: str, directory: str) -> Fix:
    """Copy the missing lines over. Names consist of word characters, so no quoting."""
    steps = (("add-variables", source, target, *names),)
    # Nobody wants to read, let alone type, a long command, and Windows comes without grep.
    if len(names) > 3 or model.WINDOWS:
        text = f"copy the {plural(len(names), 'missing line')} from {join(directory, source)}"
        return Fix(text, steps, directory, is_command=False)
    text = f"grep -E '^({'|'.join(names)})=' {source} >> {target}"
    return Fix(in_folder(directory, text), steps, directory)


# --- variables in code ----------------------------------------------------------------


def _check_code(repo: Repo, machine: Machine) -> Iterator[Result]:
    known = set(machine.env)
    for directory in repo.dirs:
        known.update(read_env(repo, directory), read_env(repo, "."))
    reads = {name: place for name, place in _hard_reads(repo).items() if name not in known}
    if not reads:
        return
    # A variable that some script or container sets is not the user's to provide.
    provided = "\n".join(
        repo.text(join(directory, name))
        for directory in repo.dirs
        for name in (*COMPOSE_FILES, *TASK_FILES, "package.json", "Dockerfile", "Procfile")
    )
    names = [name for name in reads if not re.search(rf"\b{name}\b", provided)]
    if names:
        verb = "is" if len(names) == 1 else "are"
        message = f"{summarize(names)} {verb} not set, and the code has no fallback"
        fix = Fix.advice(f"export {names[0]}=..., or put it in .env if this project reads one")
        source = summarize([reads[name] for name in names], 2)
        yield Result(Area.CONFIG, "variables", Status.WARN, message, source, fix)


def _hard_reads(repo: Repo) -> dict[str, str]:
    """Variables the code insists on, each with the first `file:line` that reads it."""
    reads: dict[str, str] = {}
    assigned: set[str] = set()
    for path, text in repo.sources():
        suffix = "." + path.rpartition(".")[2]
        if "env" not in text.lower():
            continue
        assigned.update(name for groups in _WRITES.findall(text) for name in groups if name)
        for pattern in _HARD_READS[".js" if suffix in _JAVASCRIPT else suffix]:
            for match in re.finditer(pattern, text):
                name = match[1]
                if name in reads or _AMBIENT.match(name) or _is_guarded(text, match, name):
                    continue
                reads[name] = f"{path}:{text.count(chr(10), 0, match.start()) + 1}"
    return {name: place for name, place in reads.items() if name not in assigned}


def _is_guarded(text: str, match: re.Match[str], name: str) -> bool:
    """Whether the read is commented out, or the file copes with the variable being unset."""
    line = text[text.rfind("\n", 0, match.start()) + 1 : match.start()].lstrip()
    if line.startswith(("#", "//", "*")):
        return True
    fallback = (
        rf"[\"']{name}[\"']\s*(?:not\s+)?in\s+os\.environ"
        rf"|(?:getenv|environ\.get)\(\s*[\"']{name}[\"']"
        rf"|process\.env\.{name}\s*(?:\?\?|\|\|)"
    )
    return "except KeyError" in text or bool(re.search(fallback, text))


CHECK = Check("Environment", check, is_stack=False)
