"""Ruby projects. Whether gems are installed is left open on purpose: finding out would
mean evaluating the Gemfile, and that is code from the repository."""

from __future__ import annotations

import re
from collections.abc import Iterator

from ..machine import Machine
from ..model import Result, in_folder
from ..parsers import parse_tool_versions
from ..recipes import install
from ..repo import Repo, join
from .common import Check, Need, install_for, judge, where_to_ask

RUBY_VERSIONS = ("3.4", "3.3", "3.2", "3.1", "2.7")


def check(repo: Repo, machine: Machine) -> Iterator[Result]:
    for directory in repo.where("Gemfile"):
        gemfile = join(directory, "Gemfile")
        ruby = machine.tool("ruby", cwd=where_to_ask(repo, directory))
        needs = _needs(repo, directory, gemfile)
        yield judge(
            "ruby", ruby, needs, install_for(machine, "ruby", needs, RUBY_VERSIONS), gemfile
        )
        if ruby.found:
            bundler = machine.tool("bundle")
            yield judge("bundler", bundler, [], install(machine, "bundler"), gemfile)


def _needs(repo: Repo, directory: str, gemfile: str) -> list[Need]:
    text = repo.text(gemfile)
    version_file = join(directory, ".ruby-version")
    pinned = repo.word(version_file)
    if pinned.startswith("ruby-"):
        pinned = pinned[len("ruby-") :]
    tools = parse_tool_versions(repo.text(join(directory, ".tool-versions")))

    # Bundler refuses to work with any other Ruby than the one in the Gemfile.
    declared = re.search(r"(?m)^\s*ruby\s*\(?\s*[\"']([^\"']+)[\"']", text)
    from_file = re.search(r"(?m)^\s*ruby\s*\(?\s*file:", text)
    needs = []
    if declared:
        needs.append(Need(declared[1], f"ruby in {gemfile}", dialect="gem"))
    if pinned:
        needs.append(Need(pinned, version_file, pin=not from_file))
    if "ruby" in tools:
        needs.append(Need(tools["ruby"], join(directory, ".tool-versions"), pin=True))
    return needs


def start(repo: Repo, machine: Machine) -> Iterator[str]:
    for directory in repo.where("Gemfile"):
        for marker, command in (
            ("bin/dev", "bin/dev"),
            ("bin/rails", "bin/rails server"),
            ("config.ru", "bundle exec rackup"),
            ("_config.yml", "bundle exec jekyll serve"),
        ):
            if repo.has(join(directory, marker)):
                yield in_folder(directory, f"bundle install && {command}")
                break


def test(repo: Repo, machine: Machine) -> Iterator[str]:
    for directory in repo.where("Gemfile"):
        has_specs = repo.has(join(directory, "spec"))
        command = "bundle exec rspec" if has_specs else "bundle exec rake test"
        yield in_folder(directory, f"bundle install && {command}")


CHECK = Check("Ruby", check, start, test)
