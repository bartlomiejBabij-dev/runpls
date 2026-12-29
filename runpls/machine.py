"""What this computer has to offer: commands, their versions, open ports."""

from __future__ import annotations

import os
import re
import shutil
import socket
import subprocess
import sys
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import NamedTuple

# Asking a tool for its version must not download anything or phone home.
_QUIET_ENV = {
    "COREPACK_ENABLE_NETWORK": "0",
    "COREPACK_ENABLE_DOWNLOAD_PROMPT": "0",
    "RUSTUP_AUTO_INSTALL": "0",
    "MISE_NOT_FOUND_AUTO_INSTALL": "0",
    "HOMEBREW_NO_AUTO_UPDATE": "1",
    "DOTNET_CLI_TELEMETRY_OPTOUT": "1",
    "DOTNET_NOLOGO": "1",
    "NO_UPDATE_NOTIFIER": "1",
    "COMPOSER_ALLOW_SUPERUSER": "1",
    "COMPOSE_EXPERIMENTAL_GIT_REMOTE": "0",  # compose files may include others by URL
    "COMPOSE_EXPERIMENTAL_OCI_REMOTE": "0",
    "NO_COLOR": "1",
    "LC_ALL": "C",
}


class Output(NamedTuple):
    code: int
    stdout: str
    stderr: str

    @property
    def text(self) -> str:
        return f"{self.stdout}\n{self.stderr}"

    @property
    def error(self) -> str:
        """The line that most likely explains a failure."""
        lines = [line.strip() for line in (self.stderr or self.stdout).splitlines()]
        lines.sort(key=lambda line: "not trusted" not in line)  # mise buries its lead
        return next((line for line in lines if line), f"exit code {self.code}")


@dataclass(frozen=True)
class Tool:
    """A command and its version. `error` is set when it is there but refuses to start."""

    command: str
    path: str = ""
    version: str = ""
    error: str = ""

    @property
    def found(self) -> bool:
        return bool(self.path)


class Machine:
    def __init__(self, env: Mapping[str, str] | None = None, home: Path | None = None):
        self.env = dict(os.environ if env is None else env)
        self.home = home or Path.home()
        self.os = {"darwin": "macos", "win32": "windows"}.get(sys.platform, "linux")
        self._tools: dict[tuple[object, ...], Tool] = {}
        self._outputs: dict[tuple[object, ...], Output] = {}
        self.env["PATH"] = self._own_path()

    def _own_path(self) -> str:
        """PATH without the folders whose programs are not the user's.

        Relative ones, such as the `./bin` that many Rails developers have, lead into the
        repository. And `uvx` adds the environment that runs us, with a Python of its own.
        """
        ours = set()
        if sys.prefix != sys.base_prefix and self.env.get("VIRTUAL_ENV") != sys.prefix:
            ours = {os.path.join(sys.prefix, name) for name in ("bin", "Scripts")}
        folders = self.env.get("PATH", "").split(os.pathsep)
        return os.pathsep.join(path for path in folders if os.path.isabs(path) and path not in ours)

    def which(self, command: str) -> str:
        found = shutil.which(command, path=self.env["PATH"]) or ""
        # Windows also looks into the current folder, which means into the repository.
        return found if os.path.isabs(found) else ""

    def has(self, command: str) -> bool:
        if command == "nvm":  # a shell function, so it is never on PATH
            folder = self.env.get("NVM_DIR") or str(self.home / ".nvm")
            return os.path.exists(os.path.join(folder, "nvm.sh"))
        return bool(self.which(command))

    def run(
        self, *argv: str, cwd: Path | None = None, timeout: float = 10, cache: bool = True
    ) -> Output:
        """Run a command quietly.

        It runs in the home directory unless told otherwise: inside an untrusted repository
        some tools execute what they find there. Yarn, for one, starts the script that
        `yarnPath` points to, even for `yarn --version`.
        """
        key = (argv, cwd)
        if not cache or key not in self._outputs:
            self._outputs[key] = self._execute(argv, cwd or self.home, timeout)
        return self._outputs[key]

    def _execute(self, argv: Sequence[str], cwd: Path, timeout: float) -> Output:
        path = self.which(argv[0])
        if not path:
            return Output(127, "", f"{argv[0]}: command not found")
        try:
            done = subprocess.run(
                [path, *argv[1:]],
                cwd=cwd if cwd.is_dir() else None,
                env={**self.env, **_QUIET_ENV},
                stdin=subprocess.DEVNULL,
                capture_output=True,
                timeout=timeout,
                encoding="utf-8",
                errors="replace",
            )
        except subprocess.TimeoutExpired:
            return Output(124, "", f"no answer within {timeout:g} seconds")
        except OSError as error:
            return Output(126, "", str(error))
        return Output(done.returncode, done.stdout, done.stderr)

    def tool(
        self,
        command: str,
        *args: str,
        cwd: Path | None = None,
        pattern: str = r"(\d+(?:\.\d+)+)",
    ) -> Tool:
        """Find a command and ask for its version, with `--version` unless given `args`."""
        key = (command, args, cwd, pattern)
        if key not in self._tools:
            self._tools[key] = self._probe(command, args or ("--version",), cwd, pattern)
        return self._tools[key]

    def _probe(self, command: str, args: tuple[str, ...], cwd: Path | None, pattern: str) -> Tool:
        path = self.which(command)
        if not path:
            return Tool(command)
        path = os.path.realpath(path)
        output = self.run(command, *args, cwd=cwd)
        match = re.search(pattern, output.text)
        if output.code != 0:
            return Tool(command, path, error=output.error)
        return Tool(command, path, match.group(1) if match else "")

    # --- ports ------------------------------------------------------------------------

    def listening(self, port: int) -> bool:
        """Whether anything on this machine accepts connections on `port`."""
        for family, host in ((socket.AF_INET, "127.0.0.1"), (socket.AF_INET6, "::1")):
            try:
                with socket.socket(family, socket.SOCK_STREAM) as probe:
                    probe.settimeout(0.3)
                    if probe.connect_ex((host, port)) == 0:
                        return True
            except OSError:  # no IPv6 here
                continue
        return False

    def port_owner(self, port: int) -> str:
        """Who listens on `port`, as `postgres (pid 812)`, or an empty string if hidden."""
        if self.which("lsof"):
            listing = self.run("lsof", "-nP", f"-iTCP:{port}", "-sTCP:LISTEN", "-Fpc").stdout
            pid = re.search(r"^p(\d+)$", listing, re.MULTILINE)
            command = re.search(r"^c(.+)$", listing, re.MULTILINE)
            return f"{command[1]} (pid {pid[1]})" if pid and command else ""
        if self.which("ss"):
            listing = self.run("ss", "-ltnpH", f"sport = :{port}").stdout
            process = re.search(r'"([^"]+)",pid=(\d+)', listing)
            return f"{process[1]} (pid {process[2]})" if process else ""
        return ""
