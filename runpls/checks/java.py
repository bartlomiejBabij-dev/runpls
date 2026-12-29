"""Java and Kotlin projects built with Maven or Gradle."""

from __future__ import annotations

import os
import re
from collections.abc import Iterator
from dataclasses import replace

from ..machine import Machine, Tool
from ..model import Area, Fix, Result, Status
from ..recipes import install
from ..repo import Repo, join
from ..versions import parse_version
from .common import Check, Need, install_for, judge

BUILD_FILES = ("pom.xml", "build.gradle", "build.gradle.kts")
JAVA_VERSIONS = ("21", "25", "17", "11", "8")

# The first Gradle that runs on each Java, from Gradle's own compatibility matrix.
FIRST_GRADLE = {
    9: (4, 3),
    10: (4, 7),
    11: (5, 0),
    12: (5, 4),
    13: (6, 0),
    14: (6, 3),
    15: (6, 7),
    16: (7, 0),
    17: (7, 3),
    18: (7, 5),
    19: (7, 6),
    20: (8, 3),
    21: (8, 5),
    22: (8, 8),
    23: (8, 10),
    24: (8, 14),
    25: (9, 1),
    26: (9, 4),
    27: (9, 8),
}

_DECLARATIONS = {
    "pom.xml": r"<(?:maven\.compiler\.release|java\.version|maven\.compiler\.source|release)>"
    r"\s*([\d.]+)\s*<",
    "gradle": r"(?:JavaLanguageVersion\.of\(|jvmToolchain\(|sourceCompatibility\s*=\s*"
    r"(?:JavaVersion\.VERSION_)?[\"']?)\s*([\d._]+)",
}


def check(repo: Repo, machine: Machine) -> Iterator[Result]:
    for directory in repo.where(*BUILD_FILES):
        path = repo.first(directory, *BUILD_FILES)
        needs = _needs(repo, path)
        fix = install_for(machine, "java", needs, JAVA_VERSIONS)
        home = machine.env.get("JAVA_HOME", "")
        java = _java(machine, home)
        if home and not java.found:
            message = f"JAVA_HOME points to {home}, which has no Java in it"
            yield Result(Area.TOOLS, "java", Status.FAIL, message, path, Fix("unset JAVA_HOME"))
        else:
            yield judge("java", java, needs, fix, path)
        if java.version:
            yield from _check_gradle_version(repo, directory, java)
        yield from _check_build_tool(repo, machine, directory, path)


def _java(machine: Machine, home: str) -> Tool:
    """Maven and Gradle prefer JAVA_HOME to whatever `java` is on PATH."""
    command = os.path.join(home, "bin", "java") if home else "java"
    java = machine.tool(command, "-version", pattern=r"version \"([^\"]+)\"")
    return replace(java, command="java", version=_modern(java.version))


def _modern(version: str) -> str:
    """Java 8 introduces itself as 1.8."""
    return version[2:] if version.startswith("1.") else version


def _needs(repo: Repo, path: str) -> list[Need]:
    kind = "pom.xml" if path.endswith("pom.xml") else "gradle"
    match = re.search(_DECLARATIONS[kind], repo.text(path))
    if not match:
        return []
    version = _modern(match[1].replace("_", ".").strip("."))
    return [Need(f">={version}", f"Java version in {path}")]


def _check_gradle_version(repo: Repo, directory: str, java: Tool) -> Iterator[Result]:
    """Catch the infamous `Unsupported class file major version`."""
    path = join(directory, "gradle/wrapper/gradle-wrapper.properties")
    match = re.search(r"distributionUrl=.*gradle-(\d+(?:\.\d+)*)", repo.text(path))
    gradle = parse_version(match[1]) if match else None
    installed = parse_version(java.version)
    if not match or not gradle or not installed:
        return
    major = installed[0]
    required = FIRST_GRADLE.get(major)
    if required and gradle < required:
        newest = max((java for java, first in FIRST_GRADLE.items() if first <= gradle), default=8)
        message = f"Java {major} is too new for Gradle {match[1]}, which runs on {newest} at most"
    elif gradle >= (9,) and major < 17:
        message = f"Java {major} is too old for Gradle {match[1]}, which needs 17 or newer"
    else:
        return
    fix = Fix.advice("point JAVA_HOME at a matching Java")
    yield Result(Area.TOOLS, "gradle", Status.FAIL, message, path, fix)


def _check_build_tool(repo: Repo, machine: Machine, directory: str, path: str) -> Iterator[Result]:
    maven = path.endswith("pom.xml")
    wrapper = join(directory, "mvnw" if maven else "gradlew")
    if not repo.has(wrapper):
        name, command = ("maven", "mvn") if maven else ("gradle", "gradle")
        yield judge(name, machine.tool(command), [], install(machine, name), path)
    elif repo.clone_url or machine.os == "windows":
        return  # there are no file permissions to look at
    elif not os.access(repo.root / wrapper, os.X_OK):
        fix = Fix.run(("chmod", "+x", wrapper))
        yield Result(Area.SOURCE, wrapper, Status.FAIL, "not executable", wrapper, fix)


def start(repo: Repo, machine: Machine) -> Iterator[str]:
    for directory in repo.where(*BUILD_FILES):
        path = repo.first(directory, *BUILD_FILES)
        text = repo.text(path)
        if path.endswith("pom.xml"):
            goal = "spring-boot:run" if "spring-boot" in text else ""
        elif "org.springframework.boot" in text or "spring.boot" in text:
            goal = "bootRun"
        else:
            goal = "run" if re.search(r"\bapplication\b", text) else ""
        if goal:
            yield Fix.run((_launcher(repo, directory, path), goal), cwd=directory).text


def test(repo: Repo, machine: Machine) -> Iterator[str]:
    for directory in repo.where(*BUILD_FILES):
        path = repo.first(directory, *BUILD_FILES)
        yield Fix.run((_launcher(repo, directory, path), "test"), cwd=directory).text


def _launcher(repo: Repo, directory: str, path: str) -> str:
    wrapper, command = ("mvnw", "mvn") if path.endswith("pom.xml") else ("gradlew", "gradle")
    return f"./{wrapper}" if repo.has(join(directory, wrapper)) else command


CHECK = Check("Java", check, start, test)
