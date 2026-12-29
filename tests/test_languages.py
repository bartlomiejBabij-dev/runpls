import os
import unittest

from runpls.checks import golang, java, php, ruby, rust, toolbox
from runpls.checks.common import Check
from runpls.machine import Machine, Output
from runpls.repo import Repo
from tests.helpers import FAIL, OK, WARN, FakeMachine, Files, RepoTestCase

KITS = {check.title: check for check in toolbox.CHECKS}


class LanguageTestCase(RepoTestCase):
    def commands(self, check: Check, files: Files) -> "list[str]":
        repo = Repo(self.folder(files))
        return list(check.start(repo, Machine())) or list(check.test(repo, Machine()))


class GoTest(LanguageTestCase):
    def test_new_enough(self) -> None:
        machine = FakeMachine({"go": "go version go1.22.4 linux/amd64"})
        result = self.run_check(golang.CHECK, {"go.mod": "module x\n\ngo 1.21\n"}, machine)["go"]
        self.assertResult(result, OK, "1.22.4 (needs >=1.21)")

    def test_modern_go_fetches_newer_toolchains(self) -> None:
        files = {"go.mod": "go 1.99.1\n"}
        for version, toolchain, status in (
            ("go1.22.4", "auto", OK),
            ("go1.22.4", "local", FAIL),
            ("go1.20.1", "", FAIL),
        ):
            with self.subTest(version=version, toolchain=toolchain):
                answers = {"go env GOTOOLCHAIN": Output(0, f"{toolchain}\n", "")}
                machine = FakeMachine({"go": f"go version {version}"}, answers=answers)
                self.assertIs(self.run_check(golang.CHECK, files, machine)["go"].status, status)

    def test_commands(self) -> None:
        for files, expected in (
            ({"go.mod": "", "main.go": ""}, "go run ."),
            ({"go.mod": "", "cmd/api/main.go": "", "cmd/api/x.go": ""}, "go run ./cmd/api"),
            ({"go.mod": "", "lib.go": ""}, "go test ./..."),
            ({"backend/go.mod": "", "backend/main.go": ""}, "cd backend && go run ."),
        ):
            with self.subTest(expected):
                self.assertEqual(self.commands(golang.CHECK, files), [expected])


class RustTest(LanguageTestCase):
    def test_minimum_version(self) -> None:
        for manifest in (
            '[package]\nname = "x"\nrust-version = "1.80"',
            '[workspace.package]\nrust-version = "1.80"',
        ):
            with self.subTest(manifest):
                machine = FakeMachine({"rustc": "rustc 1.75.0 (82e1608df 2023-12-21)"})
                result = self.run_check(rust.CHECK, {"Cargo.toml": manifest}, machine)["rust"]
                self.assertResult(result, FAIL, "1.75.0, needs >=1.80")

    def test_rustup_follows_the_toolchain_file(self) -> None:
        files = {"Cargo.toml": "", "rust-toolchain.toml": '[toolchain]\nchannel = "nightly"'}
        machine = FakeMachine({"rustup": "rustup 1.28", "rustc": "rustc 1.75.0"})
        self.assertResult(self.run_check(rust.CHECK, files, machine)["rust"], OK, "nightly")

    def test_without_rustup_the_toolchain_file_is_a_pin(self) -> None:
        files = {"Cargo.toml": "", "rust-toolchain": "1.80.0"}
        for installed, status in (("1.75.0", FAIL), ("1.80.1", OK), ("1.90.0", WARN)):
            with self.subTest(installed):
                machine = FakeMachine({"rustc": f"rustc {installed}"})
                self.assertIs(self.run_check(rust.CHECK, files, machine)["rust"].status, status)

    def test_commands(self) -> None:
        def crate(name: str) -> dict[str, str]:
            folder = f"crates/{name[0]}"
            return {
                f"{folder}/Cargo.toml": f'[package]\nname = "{name}"',
                f"{folder}/src/main.rs": "",
            }

        workspace = {"Cargo.toml": "[workspace]"}
        for files, expected in (
            ({"Cargo.toml": "", "src/main.rs": ""}, "cargo run"),
            ({"Cargo.toml": '[[bin]]\nname = "rg"\npath = "x.rs"'}, "cargo run"),
            ({**workspace, **crate("server"), **crate("xtask")}, "cargo run -p server"),
            ({**workspace, **crate("a"), **crate("b")}, "cargo test"),
            ({**workspace, **crate("a"), **crate("demo")}, "cargo run -p demo"),
            ({**workspace, **crate("a"), "package.json": "{}"}, "cargo test"),
        ):
            with self.subTest(expected, files=files):
                self.assertEqual(self.commands(rust.CHECK, files), [expected])


class RubyTest(LanguageTestCase):
    def test_the_gemfile_is_strict_and_the_version_file_is_not(self) -> None:
        machine = FakeMachine(
            {"ruby": "ruby 3.3.6 (2024-11-05)", "bundle": "Bundler version 2.6.2"}
        )
        for files, status in (
            ({"Gemfile": 'ruby "3.2.1"'}, FAIL),
            ({"Gemfile": 'ruby "~> 3.2"'}, OK),
            ({"Gemfile": "", ".ruby-version": "ruby-3.2.1"}, WARN),
            ({"Gemfile": "", ".ruby-version": "3.4.0"}, FAIL),
            ({"Gemfile": 'ruby file: ".ruby-version"', ".ruby-version": "3.2.1"}, FAIL),
        ):
            with self.subTest(files=files):
                results = self.run_check(ruby.CHECK, files, machine)
                self.assertIs(results["ruby"].status, status)
                self.assertResult(results["bundler"], OK, "2.6.2")

    def test_commands(self) -> None:
        for files, expected in (
            ({"Gemfile": "", "bin/dev": ""}, "bundle install && bin/dev"),
            ({"Gemfile": "", "bin/rails": ""}, "bundle install && bin/rails server"),
            ({"Gemfile": "", "spec/x.rb": ""}, "bundle install && bundle exec rspec"),
            ({"$(id)/Gemfile": "", "$(id)/bin/dev": ""}, "cd '$(id)' && bundle install && bin/dev"),
        ):
            with self.subTest(expected):
                self.assertEqual(self.commands(ruby.CHECK, files), [expected])


class JavaTest(LanguageTestCase):
    JAVA_21 = 'openjdk version "21.0.4" 2024-07-16'

    def test_version(self) -> None:
        machine = FakeMachine({"java": self.JAVA_21, "mvn": "Apache Maven 3.9.1", "gradle": "8.1"})
        for files, status in (
            ({"pom.xml": "<maven.compiler.release>25</maven.compiler.release>"}, FAIL),
            ({"pom.xml": "<java.version>17</java.version>"}, OK),
            ({"pom.xml": "<java.version>1.8</java.version>"}, OK),
            ({"build.gradle": "sourceCompatibility = JavaVersion.VERSION_1_8"}, OK),
            (
                {"build.gradle.kts": "languageVersion = JavaLanguageVersion.of(25)"},
                FAIL,
            ),
        ):
            with self.subTest(files=files):
                self.assertIs(self.run_check(java.CHECK, files, machine)["java"].status, status)

    def test_old_java_introduces_itself_differently(self) -> None:
        machine = FakeMachine({"java": 'java version "1.8.0_392"', "mvn": "Apache Maven 3.9.1"})
        files = {"pom.xml": "<java.version>17</java.version>"}
        self.assertResult(self.run_check(java.CHECK, files, machine)["java"], FAIL, "8.0_392")

    def test_java_too_new_for_gradle(self) -> None:
        files = {
            "build.gradle": "",
            "gradlew": "",
            "gradle/wrapper/gradle-wrapper.properties": "distributionUrl=x/gradle-7.6-bin.zip",
        }
        result = self.run_check(java.CHECK, files, FakeMachine({"java": self.JAVA_21}))["gradle"]
        self.assertResult(
            result, FAIL, "Java 21 is too new for Gradle 7.6, which runs on 19 at most"
        )

    def test_java_too_old_for_gradle(self) -> None:
        wrapper = "gradle/wrapper/gradle-wrapper.properties"
        files = {"build.gradle": "", "gradlew": "", wrapper: "distributionUrl=x/gradle-9.1-bin.zip"}
        old = FakeMachine({"java": 'openjdk version "11.0.2"'})
        result = self.run_check(java.CHECK, files, old)["gradle"]
        self.assertResult(result, FAIL, "Java 11 is too old for Gradle 9.1, which needs 17")
        new = FakeMachine({"java": self.JAVA_21})
        self.assertNotIn("gradle", self.run_check(java.CHECK, files, new))

    def test_not_installed(self) -> None:
        result = self.run_check(java.CHECK, {"pom.xml": "<java.version>17</java.version>"})["java"]
        fix = "install Java 21 from https://adoptium.net"
        self.assertResult(result, FAIL, "not installed, needs >=17", fix)

    @unittest.skipIf(os.name == "nt", "Windows knows no executable bit")
    def test_wrapper_that_lost_its_executable_bit(self) -> None:
        root = self.folder({"build.gradle": "", "gradlew": ""})
        machine = FakeMachine({"java": self.JAVA_21})
        found = {result.name: result for result in java.CHECK.run(Repo(root), machine)}
        self.assertResult(found["gradlew"], FAIL, "not executable", "chmod +x gradlew")
        (root / "gradlew").chmod(0o755)
        names = [result.name for result in java.CHECK.run(Repo(root), machine)]
        self.assertNotIn("gradlew", names)

    def test_java_home_that_leads_nowhere(self) -> None:
        machine = FakeMachine({"java": self.JAVA_21}, env={"JAVA_HOME": "/gone"})
        result = self.run_check(java.CHECK, {"pom.xml": ""}, machine)["java"]
        self.assertResult(result, FAIL, "JAVA_HOME points to /gone", "unset JAVA_HOME")

    def test_commands(self) -> None:
        for files, expected in (
            ({"pom.xml": "spring-boot-starter", "mvnw": ""}, "./mvnw spring-boot:run"),
            ({"build.gradle": "id 'org.springframework.boot'", "gradlew": ""}, "./gradlew bootRun"),
            ({"build.gradle.kts": "plugins { application }"}, "gradle run"),
            ({"pom.xml": ""}, "mvn test"),
        ):
            with self.subTest(expected):
                self.assertEqual(self.commands(java.CHECK, files), [expected])


class PhpTest(LanguageTestCase):
    def check(self, files: Files):  # type: ignore[no-untyped-def]
        answers = {"php -m": Output(0, "[PHP Modules]\nctype\nZend OPcache\n", "")}
        tools = {"php": "PHP 8.3.6 (cli)", "composer": "Composer version 2.8.12"}
        return self.run_check(php.CHECK, files, FakeMachine(tools, answers=answers))

    def test_version_and_extensions(self) -> None:
        require = {"php": "^8.4", "ext-ctype": "*", "ext-opcache": "*", "ext-intl": "*"}
        results = self.check({"composer.json": {"require": require}})
        self.assertResult(results["php"], FAIL, "8.3.6, needs ^8.4")
        self.assertResult(results["php extensions"], FAIL, "missing intl")
        self.assertNotIn("vendor", results)

    def test_vendor(self) -> None:
        def lock(version: str) -> dict:
            return {"packages": [{"name": "psr/log", "version": version}]}

        files = {"composer.json": {"require": {"psr/log": "^3"}}, "composer.lock": lock("3.0.2")}
        self.assertResult(self.check(files)["vendor"], FAIL, "not installed", "composer install")
        self.assertTrue(self.check(files)["vendor"].setup)
        files |= {"vendor/autoload.php": "", "vendor/composer/installed.json": lock("3.0.0")}
        self.assertResult(self.check(files)["vendor"], WARN, "1 package out of date: psr/log")
        files["vendor/composer/installed.json"] = lock("3.0.2")
        self.assertIs(self.check(files)["vendor"].status, OK)

    def test_laravel_without_a_key(self) -> None:
        files = {"composer.json": "{}", "artisan": "", ".env": "APP_KEY=\n"}
        self.assertResult(self.check(files)["APP_KEY"], FAIL, "empty", "php artisan key:generate")
        self.assertNotIn("APP_KEY", self.check({**files, ".env": "APP_KEY=base64:x\n"}))


class KitTest(LanguageTestCase):
    def test_reads_the_version_a_project_declares(self) -> None:
        for title, files, tools, name, status in (
            (
                "Elixir",
                {"mix.exs": 'elixir: "~> 1.15",'},
                {"elixir": "Elixir 1.14.0"},
                "elixir",
                FAIL,
            ),
            (
                "Dart",
                {"pubspec.yaml": "environment:\n  sdk: ^3.5.0"},
                {"dart": "Dart SDK version: 3.6.1"},
                "dart",
                OK,
            ),
            (
                "Swift",
                {"Package.swift": "// swift-tools-version: 6.0"},
                {"swift": "Swift version 5.9"},
                "swift",
                FAIL,
            ),
            (
                "Zig",
                {"build.zig.zon": '.minimum_zig_version = "0.14.0"'},
                {"zig": "0.15.1"},
                "zig",
                OK,
            ),
            (
                ".NET",
                {"App.csproj": "<TargetFramework>net9.0</TargetFramework>"},
                {"dotnet": "8.0.100"},
                "dotnet",
                FAIL,
            ),
            (
                ".NET",
                {"App.csproj": "<TargetFramework>net8.0</TargetFramework>"},
                {"dotnet": "9.0.100"},
                "dotnet",
                OK,
            ),
            (
                "Terraform",
                {"main.tf": 'required_version = ">= 1.9"'},
                {"tofu": "OpenTofu v1.10.0"},
                "terraform",
                OK,
            ),
        ):
            with self.subTest(title, files=files):
                results = self.run_check(KITS[title], files, FakeMachine(tools))
                self.assertIs(results[name].status, status)

    def test_a_missing_task_runner_is_no_blocker_when_there_is_code(self) -> None:
        make = KITS["Make"]
        self.assertIs(self.run_check(make, {"Makefile": ""})["make"].status, FAIL)
        self.assertIs(self.run_check(make, {"Makefile": "", "go.mod": ""})["make"].status, WARN)
        mix = {"mix.exs": "", "package.json": "{}"}
        self.assertIs(self.run_check(KITS["Elixir"], mix)["elixir"].status, FAIL)

    def test_flutter_and_dart_tell_each_other_apart(self) -> None:
        flutter = {"pubspec.yaml": "dependencies:\n  flutter:\n    sdk: flutter"}
        self.assertEqual(list(self.run_check(KITS["Flutter"], flutter)), ["flutter"])
        self.assertEqual(self.run_check(KITS["Dart"], flutter), {})

    def test_commands(self) -> None:
        phoenix = "{:phoenix, x}\nsetup: [x]"
        web = '<Project Sdk="Microsoft.NET.Sdk.Web">'
        for title, files, expected in (
            ("Make", {"Makefile": "VAR := 1\ntest:\n\ndev: deps\n\tx\n"}, "make dev"),
            ("just", {"justfile": "run := 'x'\n@dev port='1': build\n  x\n"}, "just dev"),
            ("Task", {"Taskfile.yml": "tasks:\n  build:\n  start:\n"}, "task start"),
            ("Elixir", {"mix.exs": phoenix}, "mix setup && mix phx.server"),
            ("Elixir", {"mix.exs": "{:phoenix, x}"}, "mix deps.get && iex -S mix"),
            (".NET", {"App.sln": "", "src/App/App.csproj": web}, "cd src/App && dotnet run"),
            (".NET", {"App.sln": "", "src/Lib/Lib.csproj": ""}, "dotnet test"),
            ("CMake", {"CMakeLists.txt": ""}, "cmake -B build && cmake --build build"),
        ):
            with self.subTest(expected):
                self.assertEqual(self.commands(KITS[title], files), [expected])

    def test_a_makefile_without_such_targets_starts_nothing(self) -> None:
        self.assertEqual(self.commands(KITS["Make"], {"Makefile": "run := 1\nbuild:\n"}), [])


if __name__ == "__main__":
    unittest.main()
