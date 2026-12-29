import unittest

from runpls.checks.env import CHECK
from runpls.model import Result
from runpls.repo import Repo
from tests.helpers import FAIL, OK, WARN, FakeMachine, Files, RepoTestCase


class TemplateTest(RepoTestCase):
    def env(self, files: Files, **env: str) -> dict[str, Result]:
        return self.run_check(CHECK, files, FakeMachine(env=env))

    def test_missing_file(self) -> None:
        for template, target in (
            (".env.example", ".env"),
            (".env.sample", ".env"),
            ("example.env", ".env"),
            ("env.template", ".env"),
            (".env.local.example", ".env.local"),
            (".env.example.local", ".env"),
            (".dev.vars.example", ".dev.vars"),
        ):
            with self.subTest(template):
                results = self.env({template: "A=1\nB=2\n"})
                fix = f"cp {template} {target}"
                self.assertResult(results[target], FAIL, f"{template} lists 2 variables", fix)
                self.assertTrue(results[target].setup)

    def test_templates_for_other_occasions_are_left_alone(self) -> None:
        for template in (
            ".env.production.example",
            ".env.test.sample",
            ".env.defaults",
            "env.d.ts",
        ):
            with self.subTest(template):
                self.assertEqual(self.env({template: "A=1\n"}), {})

    def test_variables_may_be_set_elsewhere(self) -> None:
        files = {".env.example": "A=1\nB=2\n"}
        self.assertResult(self.env(files, A="1", B="2")[".env"], OK, "not needed")
        self.assertResult(self.env({**files, ".envrc": "export A=1 B=2\nexport B=2"})[".env"], OK)
        self.assertResult(self.env(files, A="1")[".env"], FAIL, "missing")

    def test_missing_variables(self) -> None:
        files = {".env.example": "A=1\nB=2\nC=3\n", ".env": "A=x\n"}
        fix = "grep -E '^(B|C)=' .env.example >> .env"
        self.assertResult(self.env(files)[".env"], WARN, "lacks B, C", fix)

    def test_many_missing_variables_get_no_unreadable_command(self) -> None:
        names = "ABCDEFG"
        files = {".env.example": "".join(f"{name}=1\n" for name in names), ".env": "A=1\n"}
        result = self.env(files)[".env"]
        self.assertResult(result, WARN, "and 2 more", "copy the 6 missing lines from .env.example")
        self.assertEqual(result.fix.steps, (("add-variables", ".env.example", ".env", *"BCDEFG"),))

    def test_a_more_specific_file_stands_in_for_env(self) -> None:
        files = {".env.example": "A=1\nB=2\n", ".env.local": "A=1\nB=2\n"}
        self.assertResult(self.env(files)[".env.local"], OK, "sets everything")

    def test_shared_defaults_do_not_stand_in_for_env_local(self) -> None:
        files = {".env.local.example": "SECRET=\n", ".env": "PORT=1\n"}
        fix = "cp .env.local.example .env.local"
        self.assertResult(self.env(files)[".env.local"], WARN, "missing", fix)

    def test_example_values_that_nobody_replaced(self) -> None:
        for example in ("<your key>", "your-key", "xxxx", "sk-...", "replace me", "key_here"):
            with self.subTest(example):
                files = {".env.example": f"KEY={example}\n", ".env": f"KEY={example}\n"}
                self.assertResult(self.env(files)[".env"], WARN, "example value of KEY")
        for example in ("changeme", "localhost", "development", "", "http://localhost:3000"):
            with self.subTest(example):
                files = {".env.example": f"KEY={example}\n", ".env": f"KEY={example}\n"}
                self.assertIs(self.env(files)[".env"].status, OK)

    def test_nested_projects_have_their_own_file(self) -> None:
        files = {"my api/package.json": "{}", "my api/.env.example": "A=1\n"}
        fix = "cd 'my api' && cp .env.example .env"
        self.assertResult(self.env(files)["my api/.env"], FAIL, fix=fix)

    def test_empty_values_are_mentioned_in_passing(self) -> None:
        files = {".env.example": "A=\nB=\n", ".env": "A=\nB=1\n"}
        self.assertResult(self.env(files)[".env"], OK, "lists (A left empty)")
        self.assertNotIn("empty", self.env(files, A="1")[".env"].message)

    def test_values_never_show_up(self) -> None:
        secret = "hunter2"
        files = {
            ".env.example": f"A={secret}\nB=your-{secret}\nC={secret}\n",
            ".env": f"A={secret}\nB=your-{secret}\n",
        }
        self.assertNotIn(secret, repr(self.env(files, D=secret)))


class WindowsTest(RepoTestCase):
    windows = True

    def test_there_is_no_grep(self) -> None:
        files = {"api/package.json": "{}", "api/.env.example": "A=\nB=\n", "api/.env": "A=1\n"}
        fix = self.run_check(CHECK, files)["api/.env"].fix
        self.assertEqual(fix.text, "copy the 1 missing line from api/.env.example")
        self.assertFalse(fix.is_command)
        self.assertEqual(fix.steps, (("add-variables", ".env.example", ".env", "B"),))


class CodeTest(RepoTestCase):
    def variables(self, files: Files, **env: str) -> str:
        result = self.run_check(CHECK, files, FakeMachine(env=env)).get("variables")
        return result.message if result else ""

    def test_reads_without_a_fallback(self) -> None:
        for path, code in (
            ("app.py", 'import os\nkey = os.environ["API_KEY"]'),
            ("app.rb", 'key = ENV.fetch("API_KEY")'),
            ("src/main.rs", 'let key = env::var("API_KEY").expect("no key");'),
            ("src/app.ts", "const key = process.env.API_KEY!;"),
            ("app.js", 'if (!process.env.API_KEY) {\n  throw new Error("no key")\n}'),
        ):
            with self.subTest(path):
                self.assertIn("API_KEY is not set", self.variables({path: code}))
                self.assertEqual(self.variables({path: code}, API_KEY="x"), "")
                self.assertEqual(self.variables({path: code, ".env": "API_KEY=x"}), "")

    def test_names_the_line(self) -> None:
        files = {"app.py": 'import os\n\nkey = os.environ["API_KEY"]'}
        self.assertEqual(self.run_check(CHECK, files)["variables"].source, "app.py:3")

    def test_reads_that_cope_or_are_none_of_our_business(self) -> None:
        for path, code in (
            ("app.py", 'os.environ["API_KEY"] = "x"'),
            ("app.py", '# os.environ["API_KEY"]'),
            ("app.py", 'if "API_KEY" in os.environ: x = os.environ["API_KEY"]'),
            ("app.py", 'try:\n  os.environ["API_KEY"]\nexcept KeyError: pass'),
            ("app.py", 'os.environ.setdefault("API_KEY", "x"); os.environ["API_KEY"]'),
            ("app.py", 'os.environ["HOME"]'),
            ("app.rb", 'ENV.fetch("API_KEY") { "x" }'),
            ("app.rb", 'ENV.fetch("API_KEY", "x")'),
            ("app.ts", "process.env.API_KEY ?? 'x'; process.env.API_KEY!"),
            ("test_app.py", 'os.environ["API_KEY"]'),
            ("tests/app.py", 'os.environ["API_KEY"]'),
        ):
            with self.subTest(code):
                self.assertEqual(self.variables({path: code}), "")

    def test_variables_that_a_script_or_container_provides(self) -> None:
        files = {"app.py": 'os.environ["API_KEY"]', "compose.yaml": "environment:\n  API_KEY: x"}
        self.assertEqual(self.variables(files), "")

    def test_repositories_that_are_not_cloned_have_no_code_to_read(self) -> None:
        root = self.folder({"app.py": 'os.environ["API_KEY"]'})
        repo = Repo(root, clone_url="https://example.com/x")
        self.assertEqual(list(CHECK.run(repo, FakeMachine())), [])


if __name__ == "__main__":
    unittest.main()
