# Changelog

The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and versions follow
[Semantic Versioning](https://semver.org/). The fields of `--json` are part of the public interface.

## [0.1.0] - 2026-12-29

First release.

- Compares what a repo asks for with what the machine has: runtimes, package managers, installed
  packages, environment variables, Docker, ports, databases, submodules and Git LFS files.
- Knows Node.js, Python, Go, Rust, Ruby, Java, PHP, .NET, Elixir, Deno, Dart, Flutter, Swift, Zig,
  CMake, Terraform, Docker Compose, Make, just and Task.
- `--fix` repairs what can be repaired inside the project, after asking.
- `runpls owner/name` checks a repo before it is cloned and prints the way to get it running.
- `--json`, `--quiet` and `--strict` for scripts, Git hooks, CI and coding agents.

[0.1.0]: https://github.com/bartlomiejBabij-dev/runpls/releases/tag/v0.1.0
