<h1 align="center">runpls</h1>

<p align="center">
  <strong>Find out why a repo won't run on your machine, and how to fix it.</strong><br>
  One command. No config. Works in the repos you already have.
</p>

<p align="center">
  <a href="https://github.com/bartlomiejBabij-dev/runpls/actions/workflows/ci.yml"><img alt="CI" src="https://github.com/bartlomiejBabij-dev/runpls/actions/workflows/ci.yml/badge.svg"></a>
  <a href="https://github.com/bartlomiejBabij-dev/runpls/releases/latest"><img alt="Release" src="https://img.shields.io/github/v/release/bartlomiejBabij-dev/runpls"></a>
  <img alt="Python 3.9 or newer" src="https://img.shields.io/badge/python-3.9%2B-blue">
  <img alt="No dependencies" src="https://img.shields.io/badge/dependencies-none-brightgreen">
  <a href="LICENSE"><img alt="MIT license" src="https://img.shields.io/badge/license-MIT-green"></a>
</p>

<p align="center">
  <img alt="runpls lists what keeps a project from running, each line with the command that helps" src="docs/demo.svg" width="800">
</p>

## The problem

You clone a repo, follow the README and get `Unsupported engine`. You fix that and get
`Cannot find module`. Then `DATABASE_URL is undefined`. Then `port 5432 is already allocated`.
Every error hides the next one, and an hour later you still have not seen the app.

## The solution

The repo already says what it needs: in `package.json`, `.nvmrc`, `pyproject.toml`, lockfiles,
`.env.example`, `compose.yaml` and a dozen other files. **runpls reads them all, compares them with
your machine and shows every problem at once**, each with the command that fixes it.

Think `brew doctor`, but for whatever project you are in.

## Quick start

```sh
curl -fsSL https://raw.githubusercontent.com/bartlomiejBabij-dev/runpls/main/install.sh | sh
cd some-project
runpls
```

That puts [one small file](https://github.com/bartlomiejBabij-dev/runpls/releases/latest) into
`~/.local/bin`. The only requirement is Python 3.9 or newer.

<details>
<summary>Other ways to get it</summary>

```sh
# try it without installing anything
uvx --from git+https://github.com/bartlomiejBabij-dev/runpls runpls

# install it with pipx
pipx install git+https://github.com/bartlomiejBabij-dev/runpls

# or download runpls.pyz from the releases page and run it as it is
python3 runpls.pyz
```

</details>

## Why runpls?

- **All problems at once.** No more fixing one error only to meet the next.
- **Fixes, not just complaints.** You get `nvm install 24` if you use nvm, `fnm`, `mise` or `brew`
  commands if you use those.
- **Zero setup.** No config file, no account, nothing for the repo's maintainers to adopt.
- **Speaks your stack.** Node.js, Python, Go, Rust, Ruby, Java, PHP, .NET, Docker Compose
  [and more](#what-it-checks), including monorepos that mix them.
- **Fast.** A typical project takes well under a second.
- **Safe on code you do not trust.** It [reads files and never runs them](#is-it-safe).

## Examples

### After `git pull`

A teammate upgraded two packages and added two variables. `-q` prints nothing but problems:

```console
$ runpls -q
  ! .env          lacks REDIS_URL, MAIL_FROM, listed in .env.example
                  → grep -E '^(REDIS_URL|MAIL_FROM)=' .env.example >> .env
  ! node_modules  2 packages out of date: is-odd, ms (package-lock.json)
                  → npm ci
```

Let Git tell you every time, before you wonder why the tests fail:

```sh
echo 'runpls -q || true' >> .git/hooks/post-merge && chmod +x .git/hooks/post-merge
```

### Let it do the work

`--fix` copies `.env` files, adds missing variables, installs packages, creates virtualenvs and
fetches submodules. It shows the commands and asks before it runs them:

```console
$ runpls --fix

runpls is going to run:
  cp .env.example .env
  pnpm install
Go ahead? [Y/n]
```

It never overwrites a file, and it leaves everything outside the project to you, such as
installing Node.js or starting Docker.

### Before you clone

Give it a GitHub repo, or any Git URL. Even large ones take only a few seconds, because runpls
fetches the list of files and a handful of manifests instead of the whole thing:

```console
$ runpls home-assistant/core

  home-assistant/core  Python

  ✗ python  3.13.18, needs >=3.14.2 (requires-python in pyproject.toml)
            → uv python install 3.14

  ✗ Not on this machine yet: 1 blocker.

  To get it running:
    git clone https://github.com/home-assistant/core && cd core
    python3.14 -m venv .venv && .venv/bin/python -m pip install -r requirements.txt
    .venv/bin/python -m homeassistant
```

### For scripts, CI and coding agents

`--json` prints the same report for machines, and the exit code says whether something is in the
way. Coding agents stumble over the same missing `.env` as people do, so tell them in `AGENTS.md`:

```md
If the project does not build or start, run `runpls --json` and apply the fixes it lists.
```

```sh
runpls --json | jq -r '.results[] | select(.status == "fail") | .fix.text'
```

### For maintainers

Answer "it doesn't work" before it is asked. Put this into your README or issue template:

```md
Does it not start? Run `uvx --from git+https://github.com/bartlomiejBabij-dev/runpls runpls`
and it tells you what is missing.
```

## What it checks

| | |
|---|---|
| **Runtimes** | Is the installed version one the repo supports? Reads `engines`, `.nvmrc`, `.python-version`, `requires-python`, `.tool-versions`, `mise.toml`, `go.mod`, `rust-toolchain.toml`, `Gemfile`, `pom.xml`, `global.json` and others. |
| **Package managers** | Is the one that matches the lockfile there, and recent enough? |
| **Packages** | Are `node_modules`, `.venv` and `vendor` there, complete and in line with the lockfile? |
| **Environment** | Does `.env` exist, and does it have everything `.env.example` lists? Are there leftover placeholders? Does the code insist on a variable that is not set? |
| **Services** | Does Docker run? Are the ports of Docker Compose free, and if not, who has them? Does the database in `DATABASE_URL` answer? |
| **Sources** | Were submodules and Git LFS files left behind? |

**Languages and tools:** Node.js (npm, pnpm, Yarn, Bun), Python (pip, uv, Poetry, PDM, Pipenv,
Conda), Go, Rust, Ruby, Java and Kotlin (Maven, Gradle), PHP (Composer, Laravel), .NET, Elixir,
Deno, Dart, Flutter, Swift, Zig, CMake, Terraform, Docker Compose, Make, just, Task.

**What it does not know:** whether Ruby gems are installed (finding out would mean running the
`Gemfile`), and anything that is only written down in prose.

## Options

```
runpls [target]     a folder, a Git URL or a GitHub owner/name (default: current folder)

  --fix             repair what can be repaired, after asking
  -y, --yes         with --fix, do not ask
  -q, --quiet       print nothing but problems
  --json            print a machine-readable report
  --strict          exit with 1 for warnings as well
  --no-color        print plain text

exit codes          0 nothing is in the way, 1 something is missing, 2 could not check
```

## Is it safe?

Checking a repo should not require trusting it. So runpls

- **does not run code from the repo.** It parses files. Even `yarn --version` is asked from your
  home folder, because inside a repo Yarn runs a script that the repo provides.
- **does not use the network** and has no telemetry. Only `runpls owner/name` needs it, to look at
  that repo with Git, and so do the package managers that `--fix` starts.
- **never prints values** from `.env` files, only the names of variables.
- **changes nothing** unless you say `--fix` and confirm. Then it runs what you would run, such as
  `npm ci`, and the install scripts of packages run with it as usual.

## How does it compare?

| | Good at | Different from runpls |
|---|---|---|
| mise, asdf, Nix, dev containers | giving everyone the same tools | The repo has to adopt them first. runpls works with the files that are there, theirs included. |
| `brew doctor`, `flutter doctor` | checking one tool | runpls checks the project in front of you. |
| dotenv linters | comparing `.env` files | For runpls that is one check of many. |

## FAQ

**It reports a problem, but the project runs.** Then runpls is wrong, and that is a bug worth
[reporting](https://github.com/bartlomiejBabij-dev/runpls/issues/new/choose). Good news has to be
reliable, and so does bad news.

**Can I configure it?** No. If a repo's own files do not make clear what it needs, fixing those
files helps everyone, not only the people who use runpls.

**Does it work on Windows?** It should: the tests run there as well. But it was built on Linux, so
please report whatever looks odd.

## Contributing

Pull requests are welcome, and many are small: supporting another tool often takes
[a dozen lines of data](CONTRIBUTING.md#support-another-tool). The tests need nothing but Python:

```sh
git clone https://github.com/bartlomiejBabij-dev/runpls && cd runpls
python3 -m unittest
```

Good places to start: a package manager you miss, a better install command for your system, or a
repo that gets a wrong report. [CONTRIBUTING.md](CONTRIBUTING.md) explains how it all fits together.

If runpls saved you an hour, a star helps others to find it.

## License

[MIT](LICENSE)
