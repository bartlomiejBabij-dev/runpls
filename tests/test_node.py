import os
import time
import unittest
from pathlib import Path

from runpls.checks.common import where_to_ask
from runpls.checks.node import CHECK
from runpls.machine import Machine, Output
from runpls.repo import Repo
from tests.helpers import FAIL, OK, WARN, FakeMachine, RepoTestCase

NODE_22 = {"node": "v22.1.0", "npm": "10.9.0"}
INSTALL_24 = "install Node.js 24 from https://nodejs.org/en/download"


class RuntimeTest(RepoTestCase):
    def test_a_range_is_a_promise(self) -> None:
        files = {"package.json": {"engines": {"node": ">=24"}}}
        node = self.run_check(CHECK, files, FakeMachine(NODE_22))["node"]
        self.assertResult(node, FAIL, "22.1.0, needs >=24", INSTALL_24)
        self.assertEqual(node.source, "engines.node in package.json")

    def test_a_pin_is_a_habit(self) -> None:
        for pinned, installed, status in (
            ("20", "v18.2.0", FAIL),
            ("20", "v20.9.0", OK),
            ("20", "v22.1.0", WARN),
            ("20.11.1", "v20.11.0", WARN),
            ("20.11.1", "v20.18.0", OK),
            ("20.11.1", "v19.9.0", FAIL),
            ("lts/jod", "v22.1.0", OK),
        ):
            with self.subTest(pinned=pinned, installed=installed):
                files = {"package.json": "{}", ".nvmrc": pinned}
                node = self.run_check(CHECK, files, FakeMachine({"node": installed}))["node"]
                self.assertIs(node.status, status)

    def test_an_old_version_within_the_supported_range_is_fine_despite_the_pin(self) -> None:
        files = {"package.json": {"engines": {"node": ">=18"}}, ".nvmrc": "24"}
        node = self.run_check(CHECK, files, FakeMachine(NODE_22))["node"]
        self.assertResult(node, WARN, "this repo is developed with 24")

    def test_reads_every_place_that_can_pin_node(self) -> None:
        for files in (
            {"package.json": {"volta": {"node": "24.1.0"}}},
            {"package.json": "{}", ".node-version": "24"},
            {"package.json": "{}", ".tool-versions": "nodejs 24.0.0"},
            {"package.json": "{}", "mise.toml": '[tools]\nnode = "24"'},
        ):
            with self.subTest(files=files):
                for installed, status in (("v22.1.0", FAIL), ("v24.1.0", OK), ("v26.0.0", WARN)):
                    machine = FakeMachine({"node": installed})
                    self.assertIs(self.run_check(CHECK, files, machine)["node"].status, status)

    def test_npm_is_not_a_second_problem_when_node_is_missing(self) -> None:
        results = self.run_check(CHECK, {"package.json": "{}"}, FakeMachine())
        self.assertEqual(list(results), ["node"])
        self.assertResult(results["node"], FAIL, "not installed", INSTALL_24)

    def test_suggests_the_version_manager_that_is_there(self) -> None:
        folder = self.folder({"nvm.sh": ""})
        files = {"package.json": {"engines": {"node": "^20"}}}
        for machine, expected in (
            (FakeMachine(NODE_22, env={"NVM_DIR": str(folder)}), "nvm install 20"),
            (FakeMachine({**NODE_22, "fnm": "1.0"}), "fnm install 20 && fnm use 20"),
            (FakeMachine({**NODE_22, "brew": "4.0"}), "brew install node@20"),
        ):
            with self.subTest(expected):
                self.assertResult(self.run_check(CHECK, files, machine)["node"], FAIL, fix=expected)


class PackageManagerTest(RepoTestCase):
    def check(self, files, **tools):  # type: ignore[no-untyped-def]
        return self.run_check(CHECK, files, FakeMachine({**NODE_22, **tools}))

    def test_the_lockfile_decides(self) -> None:
        for lockfile, manager in (
            ("pnpm-lock.yaml", "pnpm"),
            ("yarn.lock", "yarn"),
            ("bun.lock", "bun"),
            ("package-lock.json", "npm"),
        ):
            with self.subTest(lockfile):
                files = {"package.json": {"dependencies": {"a": "1"}}, lockfile: "{}"}
                results = self.check(files, npm="10.0.0")
                self.assertIn(manager, results)
                self.assertTrue(results["node_modules"].fix.text.startswith(manager))

    def test_missing_manager(self) -> None:
        files = {"package.json": {"packageManager": "pnpm@9.1.0"}}
        self.assertResult(self.check(files)["pnpm"], FAIL, "not installed", "npm install -g pnpm@9")
        self.assertResult(
            self.check(files, corepack="0.3")["pnpm"], FAIL, fix="corepack enable pnpm"
        )

    def test_pnpm_10_switches_by_itself(self) -> None:
        files = {"package.json": {"packageManager": "pnpm@11.1.0"}}
        self.assertIs(self.check(files, pnpm="9.0.0")["pnpm"].status, FAIL)
        self.assertResult(self.check(files, pnpm="10.2.0")["pnpm"], OK, "switches")

    def test_newer_than_pinned_is_worth_a_look(self) -> None:
        files = {"package.json": {"packageManager": "yarn@3.8.0"}}
        self.assertResult(self.check(files, yarn="4.1.0")["yarn"], WARN, "developed with 3")

    def test_volta_is_not_asked_because_it_would_download_the_answer(self) -> None:
        class Volta(FakeMachine):
            def which(self, command: str) -> str:
                return super().which(command) and f"/home/me/.volta/bin/{command}"

        files = {
            "package.json": {"volta": {"node": "20.11.0", "yarn": "4.1.0"}},
            "yarn.lock": "",
        }
        machine = Volta({"node": "v22.1.0", "yarn": "1.22.22"})
        results = self.run_check(CHECK, files, machine)
        self.assertResult(results["node"], OK, "20.11.0")
        self.assertResult(results["yarn"], OK, "4.1.0, provided by Volta")
        self.assertEqual(machine.asked, [])
        self.assertResult(self.run_check(CHECK, files, FakeMachine(NODE_22))["node"], WARN)

    def test_knows_what_mise_wants(self) -> None:
        not_trusted = (
            "mise ERROR error parsing config file: ~/x/mise.toml\n"
            "mise ERROR Config files in ~/x/mise.toml are not trusted.\n"
        )
        not_installed = "mise ERROR Tool not installed for shim: node\nMissing: node@20.11.0\n"
        for error, message, fix in (
            (not_trusted, "are not trusted", "mise trust && mise install"),
            (not_installed, "not installed for shim: node", "mise install"),
        ):
            machine = FakeMachine(NODE_22, answers={"node --version": Output(1, "", error)})
            node = self.run_check(CHECK, {"package.json": {}}, machine)["node"]
            self.assertResult(node, FAIL, message, fix)
            self.assertEqual(node.fix.steps, ())  # whom to trust is not for a program to say

    def test_never_lets_asdf_start_programs_from_the_repo(self) -> None:
        for version, trusted in (("22.1.0", True), ("path:./evil", False)):
            for folder in ("", "web/", "web/app/"):
                files = {f"{folder}.tool-versions": f"nodejs {version}", "web/app/package.json": {}}
                repo = Repo(self.folder(files))
                expected = repo.root / "web/app" if trusted else None
                self.assertEqual(where_to_ask(repo, "web/app"), expected)

    def test_corepack_picks_the_right_version(self) -> None:
        class Corepack(FakeMachine):
            def which(self, command: str) -> str:
                return super().which(command) and f"/lib/node_modules/corepack/dist/{command}.js"

        files = {"package.json": {"packageManager": "yarn@4.1.0"}}
        machine = Corepack({**NODE_22, "yarn": "1.22.22"})
        self.assertResult(self.run_check(CHECK, files, machine)["yarn"], OK, "Corepack")

    def test_classic_yarn_hands_over_to_the_bundled_release(self) -> None:
        files = {"package.json": {"packageManager": "yarn@4.1.0"}}
        self.assertIs(self.check(files, yarn="1.22.22")["yarn"].status, FAIL)
        files[".yarnrc.yml"] = "yarnPath: .yarn/releases/yarn-4.1.0.cjs"
        self.assertIs(self.check(files, yarn="1.22.22")["yarn"].status, OK)

    def test_never_asks_a_package_manager_from_inside_the_repo(self) -> None:
        # `yarnPath` would make `yarn --version` run a script from the repository.
        seen = []

        class Watching(FakeMachine):
            def _execute(self, argv, cwd, timeout):  # type: ignore[no-untyped-def]
                seen.append((argv[0], cwd))
                return super()._execute(argv, cwd, timeout)

        repo = Repo(self.folder({"package.json": "{}", "yarn.lock": ""}))
        list(CHECK.run(repo, Watching({**NODE_22, "yarn": "1.22.22"})))
        self.assertIn(("yarn", Path("/nowhere")), seen)
        self.assertNotIn(("yarn", repo.root), seen)


class NodeModulesTest(RepoTestCase):
    def modules(self, files):  # type: ignore[no-untyped-def]
        tools = {**NODE_22, "pnpm": "10.0.0", "yarn": "1.22.22"}
        return self.run_check(CHECK, files, FakeMachine(tools)).get("node_modules")

    def test_missing(self) -> None:
        package = {"dependencies": {"a": "1"}}
        result = self.modules({"package.json": package})
        self.assertResult(result, FAIL, "not installed", "npm install")
        self.assertTrue(result.setup)
        result = self.modules({"package.json": package, "package-lock.json": "{}"})
        self.assertResult(result, FAIL, "not installed", "npm ci")

    def test_nothing_to_install(self) -> None:
        self.assertIsNone(self.modules({"package.json": {"scripts": {"dev": "node ."}}}))

    def test_npm_drift_is_read_from_both_lockfiles(self) -> None:
        def lock(**versions: str) -> dict:
            entries = {f"node_modules/{name}": {"version": v} for name, v in versions.items()}
            return {"packages": {"": {}, **entries}}

        files = {
            "package.json": {"dependencies": {"a": "1", "b": "1"}},
            "package-lock.json": lock(a="1.0.0", b="2.0.0"),
            "node_modules/.package-lock.json": lock(a="1.0.0", b="1.0.0"),
        }
        self.assertResult(self.modules(files), WARN, "1 package out of date: b", "npm ci")
        files["node_modules/.package-lock.json"] = lock(a="1.0.0", b="2.0.0")
        self.assertResult(self.modules(files), OK, "up to date")

    def test_optional_packages_for_other_platforms_are_no_drift(self) -> None:
        entry = {"version": "1.0.0"}
        files = {
            "package.json": {"dependencies": {"a": "1"}},
            "package-lock.json": {
                "packages": {
                    "node_modules/a": entry,
                    "node_modules/a-win32": {**entry, "optional": True},
                    "node_modules/ui": {"resolved": "packages/ui", "link": True},
                    "packages/ui": entry,
                }
            },
            "node_modules/.package-lock.json": {"packages": {"node_modules/a": entry}},
        }
        self.assertIs(self.modules(files).status, OK)

    def test_pnpm_keeps_a_copy_of_the_lockfile(self) -> None:
        files = {
            "package.json": {"dependencies": {"a": "1"}},
            "pnpm-lock.yaml": "a: 1",
            "node_modules/.pnpm/lock.yaml": "a: 1",
        }
        self.assertResult(self.modules(files), OK, "up to date")

    def test_plug_n_play_has_no_node_modules(self) -> None:
        for marker in (".pnp.cjs", ".pnp.js"):
            files = {"package.json": {"dependencies": {"a": "1"}}, "yarn.lock": "", marker: ""}
            results = self.run_check(CHECK, files, FakeMachine({**NODE_22, "yarn": "4.1.0"}))
            self.assertResult(results["packages"], OK, "Plug'n'Play")
            self.assertNotIn("node_modules", results)

    def test_yarn_goes_by_time(self) -> None:
        root = self.folder(
            {
                "package.json": {"dependencies": {"a": "1"}},
                "yarn.lock": "",
                "node_modules/.yarn-integrity": "",
            }
        )
        machine = FakeMachine({**NODE_22, "yarn": "1.22.22"})
        for age, status in ((-60, OK), (60, WARN)):
            moment = time.time() + age
            os.utime(root / "yarn.lock", (moment, moment))
            results = {result.name: result for result in CHECK.run(Repo(root), machine)}
            self.assertIs(results["node_modules"].status, status)


class CommandsTest(RepoTestCase):
    def test_start(self) -> None:
        for files, expected in (
            ({"package.json": {"scripts": {"start": "x", "dev": "y"}}}, ["npm run dev"]),
            ({"package.json": {"scripts": {"start": "x"}}}, ["npm start"]),
            ({"package.json": {"scripts": {"dev": "x"}}, "pnpm-lock.yaml": ""}, ["pnpm dev"]),
            ({"package.json": {"scripts": {"dev": "x"}}, "bun.lock": ""}, ["bun run dev"]),
            ({"web app/package.json": {"scripts": {"dev": "x"}}}, ["cd 'web app' && npm run dev"]),
            ({"package.json": {"scripts": {"build": "x"}}}, []),
        ):
            with self.subTest(expected):
                repo = Repo(self.folder(files))
                self.assertEqual(list(CHECK.start(repo, Machine())), expected)

    def test_nested_projects_count_when_they_have_their_own_lockfile(self) -> None:
        script = {"scripts": {"dev": "x"}}
        files = {
            "package.json": {"scripts": {"dev": "x"}, "workspaces": ["packages/*"]},
            "packages/ui/package.json": script,
            "client/package.json": script,
            "client/yarn.lock": "",
        }
        commands = list(CHECK.start(Repo(self.folder(files)), Machine()))
        self.assertEqual(commands, ["npm run dev", "cd client && yarn dev"])


if __name__ == "__main__":
    unittest.main()
