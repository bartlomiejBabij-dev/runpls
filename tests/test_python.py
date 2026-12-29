import os
import unittest

from runpls.checks.python import CHECK, _fingerprint
from runpls.repo import Repo
from tests.helpers import FAIL, OK, WARN, FakeMachine, RepoTestCase

PYTHON = {"python3": "Python 3.12.1"}


def venv(version: str = "3.12.1", **packages: str) -> dict[str, str]:
    """The files that make a virtualenv, as far as runpls is concerned."""
    site = ".venv/lib/python3.12/site-packages"
    return {
        ".venv/pyvenv.cfg": f"home = /usr/bin\nversion = {version}\n",
        ".venv/bin/python": "",
        **{f"{site}/{name}-{v}.dist-info/METADATA": "" for name, v in packages.items()},
    }


class InterpreterTest(RepoTestCase):
    def test_too_old(self) -> None:
        files = {"pyproject.toml": '[project]\nrequires-python = ">=3.13"'}
        for tools, fix in (
            ({}, "install Python 3.13 from https://www.python.org/downloads/"),
            ({"uv": "0.9"}, "uv python install 3.13"),
            ({"brew": "4"}, "brew install python@3.13"),
        ):
            with self.subTest(fix):
                python = self.run_check(CHECK, files, FakeMachine({**PYTHON, **tools}))["python"]
                self.assertResult(python, FAIL, "3.12.1, needs >=3.13", fix)

    def test_finds_a_suitable_one_under_another_name(self) -> None:
        files = {"pyproject.toml": '[project]\nrequires-python = "<3.12"\ndependencies = ["a"]'}
        machine = FakeMachine({**PYTHON, "python3.11": "Python 3.11.4"})
        results = self.run_check(CHECK, files, machine)
        self.assertResult(results["python"], OK, "installed as python3.11")
        self.assertTrue(results[".venv"].fix.text.startswith("python3.11 -m venv .venv && "))

    def test_plans_with_the_version_it_told_you_to_install(self) -> None:
        files = {"pyproject.toml": '[project]\nrequires-python = ">=3.14"\ndependencies = ["a"]'}
        results = self.run_check(CHECK, files, FakeMachine(PYTHON))
        self.assertTrue(results[".venv"].fix.text.startswith("python3.14 -m venv .venv && "))

    def test_uv_brings_its_own(self) -> None:
        files = {"pyproject.toml": '[project]\nrequires-python = ">=3.14"', "uv.lock": ""}
        python = self.run_check(CHECK, files, FakeMachine({**PYTHON, "uv": "0.9.0"}))["python"]
        self.assertResult(python, OK, "uv downloads")

    def test_a_pin_leaves_room_for_patch_releases(self) -> None:
        for pinned, status in (
            ("3.12.0", OK),
            ("3.12.4", WARN),
            ("3.11.9", WARN),
            ("3.13.0", FAIL),
            ("3.12", OK),
        ):
            with self.subTest(pinned):
                files = {"requirements.txt": "", ".python-version": pinned}
                python = self.run_check(CHECK, files, FakeMachine(PYTHON))["python"]
                self.assertIs(python.status, status)

    def test_reads_every_place_that_can_ask_for_a_version(self) -> None:
        for files in (
            {"setup.py": "setup(python_requires='>=3.14')"},
            {"setup.py": "", "setup.cfg": "[options]\npython_requires = >=3.14\n"},
            {"pyproject.toml": '[tool.poetry.dependencies]\npython = "^3.14"'},
            {"requirements.txt": "", ".python-version": "3.14"},
            {"requirements.txt": "", ".tool-versions": "python 3.14.0"},
            {"Pipfile": '[requires]\npython_version = "3.14"'},
            {"environment.yml": "dependencies:\n  - python>=3.14\n"},
        ):
            with self.subTest(files=files):
                self.assertIs(
                    self.run_check(CHECK, files, FakeMachine(PYTHON))["python"].status, FAIL
                )


class ToolTest(RepoTestCase):
    def test_recognizes_the_tool_and_how_it_installs(self) -> None:
        project = '[project]\nname = "x"\ndependencies = ["a"]'
        for files, tool, command in (
            ({"pyproject.toml": project, "uv.lock": ""}, "uv", "uv sync"),
            ({"pyproject.toml": "[tool.poetry]", "poetry.lock": ""}, "poetry", "poetry install"),
            ({"pyproject.toml": project, "pdm.lock": ""}, "pdm", "pdm install"),
            ({"Pipfile": '[packages]\na = "*"'}, "pipenv", "pipenv install --dev"),
            ({"environment.yml": "name: x"}, "conda", "conda env create -f environment.yml"),
        ):
            with self.subTest(tool):
                results = self.run_check(CHECK, files, FakeMachine(PYTHON))
                self.assertResult(results[tool], FAIL, "not installed")
                self.assertIn(
                    command, [result.fix.text for result in results.values() if result.fix]
                )

    def test_a_project_in_the_root_speaks_for_everything_below(self) -> None:
        files = {"requirements.txt": "a", "worker/requirements.txt": "b"}
        results = self.run_check(CHECK, files, FakeMachine(PYTHON))
        self.assertEqual(list(results), ["python", ".venv"])
        del files["requirements.txt"]
        files["api/requirements.txt"] = "c"
        results = self.run_check(CHECK, files, FakeMachine(PYTHON))
        self.assertEqual(list(results), ["python", "api/.venv", "worker/.venv"])

    def test_a_pyproject_for_linters_is_no_project(self) -> None:
        files = {"pyproject.toml": "[tool.ruff]\nline-length = 100"}
        self.assertEqual(self.run_check(CHECK, files, FakeMachine(PYTHON)), {})


class PackagesTest(RepoTestCase):
    def packages(self, files):  # type: ignore[no-untyped-def]
        return self.run_check(CHECK, files, FakeMachine(PYTHON)).get(".venv")

    def test_no_environment(self) -> None:
        result = self.packages({"requirements.txt": "flask\n"})
        fix = "python3 -m venv .venv && .venv/bin/python -m pip install -r requirements.txt"
        self.assertResult(result, FAIL, "not created", fix)
        self.assertTrue(result.setup)

    def test_nothing_required_nothing_missing(self) -> None:
        self.assertIsNone(self.packages({"requirements.txt": "# nothing yet\n"}))

    def test_complete(self) -> None:
        files = {"requirements.txt": "Flask-Cors==4.0\n", **venv(flask_cors="4.0.0")}
        self.assertResult(self.packages(files), OK, "up to date")

    def test_missing_packages(self) -> None:
        files = {
            "requirements.txt": "flask>=2\n-r more.txt\n",
            "more.txt": "-r requirements.txt\nredis[hiredis]\npywin32; sys_platform == 'win32'\n",
            **venv(flask="3.0.0"),
        }
        result = self.packages(files)
        self.assertResult(result, FAIL, "1 package not installed: redis")
        self.assertEqual(result.fix.text, ".venv/bin/python -m pip install -r requirements.txt")

    def test_outdated_packages(self) -> None:
        files = {"requirements.txt": "flask==3.0.1\n", **venv(flask="2.0.0")}
        self.assertResult(self.packages(files), WARN, "flask 2.0.0, wants 3.0.1")

    def test_local_builds_match_their_public_version(self) -> None:
        files = {"requirements.txt": "torch==2.3.0\n", **venv(torch="2.3.0+cpu")}
        self.assertIs(self.packages(files).status, OK)

    def test_environment_that_lost_its_python(self) -> None:
        files = {"requirements.txt": "flask\n", **venv(flask="3.0.0")}
        del files[".venv/bin/python"]
        result = self.packages(files)
        self.assertResult(result, FAIL, "broken", "python3 -m venv --clear .venv")
        self.assertEqual(result.fix.steps, (), "throwing things away is for people to decide")

    def test_environment_made_with_the_wrong_python(self) -> None:
        files = {"requirements.txt": "", ".python-version": "3.12", **venv("3.9.1")}
        python = self.run_check(CHECK, files, FakeMachine(PYTHON))["python"]
        self.assertResult(python, FAIL, ".venv uses 3.9.1")

    def test_finds_the_environment_poetry_keeps_elsewhere(self) -> None:
        root = self.folder({"pyproject.toml": '[tool.poetry]\nname = "My.App"', "poetry.lock": ""})
        home = self.folder()
        fingerprint = _fingerprint(os.path.normcase(root))
        name = f".cache/pypoetry/virtualenvs/my-app-{fingerprint}-py3.12"
        self.write(home, {f"{name}/pyvenv.cfg": "version = 3.12.1", f"{name}/bin/python": ""})
        machine = FakeMachine({**PYTHON, "poetry": "Poetry (version 2.0.0)"}, home=home)
        results = {result.name: result for result in CHECK.run(Repo(root), machine)}
        self.assertResult(results["poetry env"], OK, "up to date")


class CommandsTest(RepoTestCase):
    def start(self, files):  # type: ignore[no-untyped-def]
        return list(CHECK.start(Repo(self.folder(files)), FakeMachine(PYTHON)))

    def test_start(self) -> None:
        requirements = {"requirements.txt": "x\n"}
        for files, expected in (
            ({"manage.py": ""}, ".venv/bin/python manage.py runserver"),
            ({"main.py": "app = FastAPI()"}, ".venv/bin/uvicorn main:app --reload"),
            (
                {"app/main.py": "api: X = fastapi.FastAPI("},
                ".venv/bin/uvicorn app.main:api --reload",
            ),
            ({"app.py": "app = Flask(__name__)"}, ".venv/bin/flask --app app run"),
            ({"app.py": "import streamlit as st"}, ".venv/bin/streamlit run app.py"),
            ({"bot.py": 'if __name__ == "__main__":'}, ".venv/bin/python bot.py"),
        ):
            with self.subTest(expected):
                self.assertEqual(self.start({**requirements, **files}), [expected])

    def test_start_goes_through_the_project_tool(self) -> None:
        files = {"pyproject.toml": '[project.scripts]\nserve = "x:main"', "uv.lock": ""}
        self.assertEqual(self.start(files), ["uv run serve"])

    def test_projects_without_dependencies_need_no_environment(self) -> None:
        files = {"requirements.txt": "", "main.py": 'if __name__ == "__main__": pass'}
        self.assertEqual(self.start(files), ["python3 main.py"])


class WindowsTest(RepoTestCase):
    windows = True

    def test_virtualenvs_are_laid_out_differently(self) -> None:
        files = {"requirements.txt": "flask\n", "main.py": "app = FastAPI()"}
        root = self.folder(files)
        result = {result.name: result for result in CHECK.run(Repo(root), FakeMachine(PYTHON))}
        fix = r"python3 -m venv .venv && .venv\Scripts\python -m pip install -r requirements.txt"
        self.assertResult(result[".venv"], FAIL, "not created", fix)
        self.assertEqual(
            list(CHECK.start(Repo(root), FakeMachine(PYTHON))),
            [r".venv\Scripts\uvicorn main:app --reload"],
        )

    def test_recognizes_one_that_is_complete(self) -> None:
        site = ".venv/Lib/site-packages/flask-3.0.0.dist-info/METADATA"
        files = {
            "requirements.txt": "flask\n",
            ".venv/pyvenv.cfg": "version = 3.12.1",
            ".venv/Scripts/python.exe": "",
            site: "",
        }
        result = self.run_check(CHECK, files, FakeMachine(PYTHON))[".venv"]
        self.assertResult(result, OK, "up to date")


if __name__ == "__main__":
    unittest.main()
