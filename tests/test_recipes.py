import unittest

from runpls.checks import toolbox
from runpls.recipes import RECIPES, install
from tests.helpers import FakeMachine


class RecipesTest(unittest.TestCase):
    def test_every_recipe_renders_everywhere(self) -> None:
        for tool, recipes in RECIPES.items():
            self.assertEqual(recipes[-1][0], "", f"{tool} needs a last resort without a program")
            for program, _ in recipes:
                for version in ("", "3", "3.12.4"):
                    with self.subTest(tool, program=program, version=version):
                        machine = FakeMachine({program: ""}, os_name="macos")
                        text = install(machine, tool, version).text
                        self.assertNotRegex(text, r"[{}]|@(\s|$)|  | $")

    def test_every_kit_has_a_recipe(self) -> None:
        self.assertLessEqual({kit.recipe for kit in toolbox.KITS}, RECIPES.keys())

    def test_casks_are_for_macs(self) -> None:
        tools = {"brew": "", "apt-get": ""}
        mac = install(FakeMachine(tools, os_name="macos"), "java", "21")
        linux = install(FakeMachine(tools), "java", "21")
        self.assertEqual(mac.text, "brew install --cask temurin@21")
        self.assertEqual(linux.text, "sudo apt-get install openjdk-21-jdk")

    def test_nothing_from_a_repo_reaches_the_command_line_unchecked(self) -> None:
        for version in ("3; rm -rf ~", "$(id)", "3.12 && id", "../../x", "3.12-dev"):
            with self.subTest(version):
                fix = install(FakeMachine({"uv": ""}), "python", version)
                self.assertEqual(fix.text, "install Python from https://www.python.org/downloads/")

    def test_never_runs_on_its_own(self) -> None:
        self.assertEqual(install(FakeMachine({"uv": ""}), "python", "3.12").steps, ())


if __name__ == "__main__":
    unittest.main()
