"""How to install things on this particular machine.

To teach runpls a better command, add a line to RECIPES. The first line whose program is
present wins, and a line without a program always matches. Placeholders: {version} is what
the repo asks for (`3.12.4`), {minor} is `3.12` and {major} is `3`.
"""

from __future__ import annotations

import re

from .machine import Machine
from .model import Fix

Recipe = tuple[str, str]

RECIPES: dict[str, tuple[Recipe, ...]] = {
    "node": (
        ("fnm", "fnm install {version} && fnm use {version}"),
        ("nvm", "nvm install {version}"),
        ("volta", "volta install node@{version}"),
        ("mise", "mise use --env local node@{version}"),
        ("brew", "brew install node@{major}"),
        ("winget", "winget install OpenJS.NodeJS.LTS"),
        ("", "install Node.js {version} from https://nodejs.org/en/download"),
    ),
    "npm": (("", "npm install -g npm@{major}"),),
    "pnpm": (
        ("corepack", "corepack enable pnpm"),
        ("npm", "npm install -g pnpm@{major}"),
        ("brew", "brew install pnpm"),
        ("", "install pnpm from https://pnpm.io/installation"),
    ),
    "yarn": (
        ("corepack", "corepack enable yarn"),
        ("npm", "npm install -g corepack && corepack enable yarn"),
        ("brew", "brew install yarn"),
        ("", "install Yarn from https://yarnpkg.com/getting-started/install"),
    ),
    "bun": (
        ("brew", "brew install bun"),
        ("npm", "npm install -g bun"),
        ("", "curl -fsSL https://bun.sh/install | bash"),
    ),
    "deno": (
        ("brew", "brew install deno"),
        ("", "install Deno from https://docs.deno.com/runtime/"),
    ),
    "python": (
        ("uv", "uv python install {minor}"),
        ("pyenv", "pyenv install {version}"),
        ("mise", "mise use --env local python@{version}"),
        ("brew", "brew install python@{minor}"),
        ("winget", "winget install Python.Python.{minor}"),
        ("", "install Python {minor} from https://www.python.org/downloads/"),
    ),
    "uv": (
        ("brew", "brew install uv"),
        ("pipx", "pipx install uv"),
        ("winget", "winget install astral-sh.uv"),
        ("", "curl -LsSf https://astral.sh/uv/install.sh | sh"),
    ),
    "poetry": (
        ("pipx", "pipx install poetry"),
        ("uv", "uv tool install poetry"),
        ("brew", "brew install poetry"),
        ("", "install Poetry from https://python-poetry.org/docs/#installation"),
    ),
    "pdm": (
        ("pipx", "pipx install pdm"),
        ("uv", "uv tool install pdm"),
        ("brew", "brew install pdm"),
        ("", "install PDM from https://pdm-project.org"),
    ),
    "pipenv": (
        ("pipx", "pipx install pipenv"),
        ("uv", "uv tool install pipenv"),
        ("brew", "brew install pipenv"),
        ("", "install Pipenv from https://pipenv.pypa.io"),
    ),
    "conda": (
        ("brew", "brew install --cask miniconda"),
        ("", "install Miniconda from https://docs.conda.io"),
    ),
    "go": (
        ("brew", "brew install go"),
        ("winget", "winget install GoLang.Go"),
        ("", "install Go {version} from https://go.dev/dl/"),
    ),
    "rust": (
        ("rustup", "rustup update"),
        ("", "install Rust from https://rustup.rs"),
    ),
    "ruby": (
        ("rbenv", "rbenv install {version}"),
        ("mise", "mise use --env local ruby@{version}"),
        ("brew", "brew install ruby@{minor}"),
        ("", "install Ruby {version} from https://www.ruby-lang.org/en/downloads/"),
    ),
    "bundler": (("", "gem install bundler"),),
    "java": (
        ("mise", "mise use --env local java@{major}"),
        ("brew", "brew install --cask temurin@{major}"),
        ("apt-get", "sudo apt-get install openjdk-{major}-jdk"),
        ("winget", "winget install EclipseAdoptium.Temurin.{major}.JDK"),
        ("", "install Java {major} from https://adoptium.net"),
    ),
    "maven": (
        ("brew", "brew install maven"),
        ("apt-get", "sudo apt-get install maven"),
        ("", "install Maven from https://maven.apache.org/install.html"),
    ),
    "gradle": (
        ("brew", "brew install gradle"),
        ("", "install Gradle from https://gradle.org/install/"),
    ),
    "php": (
        ("brew", "brew install php@{minor}"),
        ("", "install PHP {minor} from https://www.php.net/downloads"),
    ),
    "composer": (
        ("brew", "brew install composer"),
        ("", "install Composer from https://getcomposer.org/download/"),
    ),
    "docker": (
        ("brew", "brew install --cask docker-desktop"),
        ("", "install Docker from https://docs.docker.com/get-docker/"),
    ),
    "git-lfs": (
        ("brew", "brew install git-lfs"),
        ("apt-get", "sudo apt-get install git-lfs"),
        ("dnf", "sudo dnf install git-lfs"),
        ("", "install Git LFS from https://git-lfs.com"),
    ),
    "make": (
        ("apt-get", "sudo apt-get install make"),
        ("dnf", "sudo dnf install make"),
        ("xcode-select", "xcode-select --install"),
        ("", "install GNU Make from https://www.gnu.org/software/make/"),
    ),
    "just": (
        ("brew", "brew install just"),
        ("cargo", "cargo install just"),
        ("", "install just from https://just.systems"),
    ),
    "task": (
        ("brew", "brew install go-task"),
        ("", "install Task from https://taskfile.dev/installation/"),
    ),
    "cmake": (
        ("brew", "brew install cmake"),
        ("apt-get", "sudo apt-get install cmake"),
        ("dnf", "sudo dnf install cmake"),
        ("", "install CMake from https://cmake.org/download/"),
    ),
    "elixir": (
        ("brew", "brew install elixir"),
        ("", "install Elixir from https://elixir-lang.org/install.html"),
    ),
    "flutter": (("", "install Flutter from https://docs.flutter.dev/get-started/install"),),
    "dart": (("", "install Dart from https://dart.dev/get-dart"),),
    "swift": (("", "install Swift from https://www.swift.org/install/"),),
    "zig": (
        ("brew", "brew install zig"),
        ("", "install Zig {version} from https://ziglang.org/download/"),
    ),
    "dotnet": (
        ("winget", "winget install Microsoft.DotNet.SDK.{major}"),
        ("", "install the .NET {major} SDK from https://dotnet.microsoft.com/download"),
    ),
    "terraform": (
        ("brew", "brew install hashicorp/tap/terraform"),
        ("", "install Terraform from https://developer.hashicorp.com/terraform/install"),
    ),
}


def install(machine: Machine, tool: str, version: str = "") -> Fix:
    """The command that installs `tool` here. It is advice: `--fix` never installs tools."""
    # Versions come from untrusted files and end up in something people paste into a shell.
    if not re.fullmatch(r"\d+(\.\d+)*", version):
        version = ""
    parts = version.split(".")
    values = {"version": version, "major": parts[0], "minor": ".".join(parts[:2])}
    template = next(
        command
        for program, command in RECIPES[tool]
        if not program
        or (
            machine.has(program)
            and (version or "{" not in command)
            and (machine.os == "macos" or "--cask" not in command)
        )
    )
    if not version:
        template = re.sub(r"@?\s?\{\w+\}", "", template)
    text = template.format(**values)
    return Fix.advice(text) if text.startswith("install ") else Fix(text)
