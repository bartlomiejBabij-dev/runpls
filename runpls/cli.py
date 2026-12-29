"""The command line: arguments in, report out, exit code for scripts."""

from __future__ import annotations

import argparse
import os
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import TextIO

from . import __version__
from .fixer import FixFailed, apply, automatic_fixes
from .machine import Machine
from .model import Fix, Report, Status
from .remote import RemoteError, inspect
from .render import Style, clean, render_json, render_text
from .repo import Repo, find_root
from .scan import scan

READY, BLOCKED, UNKNOWN = 0, 1, 2
MAX_FIX_ROUNDS = 3

DESCRIPTION = "Find out why a repo won't run on your machine, and how to fix it."
EPILOG = """\
examples:
  runpls                    check the current folder
  runpls --fix              check, then repair what can be repaired automatically
  runpls pallets/flask      check a GitHub repo before you clone it

exit codes:
  0  nothing is in the way
  1  something is missing
  2  there was nothing to check, or the target could not be read
"""


class UsageError(Exception):
    pass


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="runpls",
        description=DESCRIPTION,
        epilog=EPILOG,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument(
        "target",
        nargs="?",
        default=".",
        help="a folder, a Git URL or a GitHub owner/name (default: current folder)",
    )
    parser.add_argument(
        "--fix",
        action="store_true",
        help="copy .env files, install packages, fetch submodules; asks first",
    )
    parser.add_argument("-y", "--yes", action="store_true", help="with --fix, do not ask")
    parser.add_argument("-q", "--quiet", action="store_true", help="print nothing but problems")
    parser.add_argument("--json", action="store_true", help="print a machine-readable report")
    parser.add_argument("--strict", action="store_true", help="exit with 1 for warnings as well")
    parser.add_argument("--no-color", action="store_true", help="print plain text")
    parser.add_argument("--version", action="version", version=f"runpls {__version__}")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        return _run(args)
    except (UsageError, RemoteError) as error:
        print(f"runpls: {clean(str(error))}", file=sys.stderr)
        return UNKNOWN
    except KeyboardInterrupt:
        print(file=sys.stderr)
        return 130
    except BrokenPipeError:  # the reader, such as `head`, has seen enough
        os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())
        return 141


def _run(args: argparse.Namespace) -> int:
    if args.yes and not args.fix:
        raise UsageError("--yes only makes sense together with --fix")
    machine = Machine()
    folder = Path(args.target).expanduser()
    if folder.is_dir():
        root = find_root(folder.resolve())
        report = scan(Repo(root), machine)
        if args.fix:
            report = _fix(report, root, args)
    elif folder.exists():
        raise UsageError(f"{args.target} is a file, not a folder")
    elif args.fix:
        raise UsageError("--fix needs a folder on this machine")
    else:
        with inspect(args.target, machine) as repo:
            report = scan(repo, machine)
    return _show(report, args)


def _show(report: Report, args: argparse.Namespace) -> int:
    if args.json:
        _write(render_json(report))
    elif report.results:
        style = Style.for_stream(sys.stdout, dict(os.environ), color=not args.no_color)
        _write(render_text(report, style, quiet=args.quiet))
    if not report.results:
        raise UsageError(
            f"nothing to check in {report.name}. It has no package.json, pyproject.toml, go.mod, "
            "Cargo.toml, compose.yaml or any other project file I know."
        )
    failed = report.count(Status.FAIL) or (args.strict and report.count(Status.WARN))
    return BLOCKED if failed else READY


def _write(text: str, stream: TextIO | None = None) -> None:
    stream = stream or sys.stdout
    encoding = stream.encoding or "utf-8"
    # Windows consoles with a legacy code page would otherwise choke on a file name.
    stream.write(text.encode(encoding, errors="replace").decode(encoding))
    stream.flush()


# --- fixing ---------------------------------------------------------------------------


def _fix(report: Report, root: Path, args: argparse.Namespace) -> Report:
    """Apply what can be applied. One fix may reveal the next, hence the rounds."""
    attempted: set[Fix] = set()
    for _ in range(MAX_FIX_ROUNDS):
        fixes = [fix for fix in automatic_fixes(report) if fix not in attempted]
        if not fixes:
            break
        _say("\nrunpls is going to run:")
        for fix in fixes:
            _say(f"  {clean(fix.text)}")
        if not args.yes and not _confirm("Go ahead? [Y/n] "):
            _say("Stopped there." if attempted else "Nothing was changed.")
            break
        for fix in fixes:
            attempted.add(fix)
            _say(f"\n{'$ ' if fix.is_command else ''}{clean(fix.text)}")
            try:
                apply(fix, root, Machine())
            except FixFailed as error:
                _say(f"  did not work: {clean(str(error))}")
        report = scan(Repo(root), Machine())  # start afresh, nothing cached
    if not attempted and not automatic_fixes(report):
        _say("There is nothing here that runpls can fix by itself.")
    return report


def _confirm(question: str) -> bool:
    if not sys.stdin.isatty():
        raise UsageError("--fix asks before it acts, and there is no terminal. Add --yes.")
    print(question, end="", file=sys.stderr, flush=True)
    try:
        return input().strip().lower() in ("", "y", "yes")
    except EOFError:
        return False


def _say(text: str) -> None:
    """Progress goes to stderr, which keeps stdout clean for --json."""
    _write(text + "\n", sys.stderr)
