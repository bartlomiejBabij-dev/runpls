"""The real thing: these tests start processes and open ports."""

import os
import socket
import sys
import unittest
from pathlib import Path
from unittest import mock

from runpls.machine import Machine, Output
from tests.helpers import FakeMachine, RepoTestCase


@unittest.skipIf(os.name == "nt", "needs shell scripts")
class CommandTest(RepoTestCase):
    def machine(self, **scripts: str) -> Machine:
        """A computer whose only commands are the given shell scripts."""
        self.home = self.folder({"counter": ""})
        self.bin = self.folder({name: f"#!/bin/sh\n{code}\n" for name, code in scripts.items()})
        for name in scripts:
            (self.bin / name).chmod(0o755)
        return Machine(env={"PATH": str(self.bin)}, home=self.home)

    def test_reads_the_version_wherever_it_is_printed(self) -> None:
        machine = self.machine(java="echo 'openjdk version \"21.0.4\"' >&2", quiet="true")
        self.assertEqual(machine.tool("java").version, "21.0.4")
        self.assertEqual(machine.tool("java").path, str(self.bin / "java"))
        self.assertEqual(machine.tool("quiet").version, "")
        self.assertFalse(machine.tool("missing").found)

    def test_a_tool_that_does_not_start_tells_why(self) -> None:
        tool = self.machine(broken="echo; echo 'libfoo is missing' >&2; exit 1").tool("broken")
        self.assertEqual((tool.found, tool.version, tool.error), (True, "", "libfoo is missing"))

    def test_programs_in_the_repository_do_not_count(self) -> None:
        self.machine(tool="echo 1.2.3")
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(self.bin.parent)
        machine = Machine(env={"PATH": os.pathsep.join(("", ".", "./demo", "demo"))})
        self.assertFalse(machine.has("tool"))
        self.assertEqual(machine.env["PATH"], "")
        with mock.patch("shutil.which", return_value=".\\tool.exe"):  # what Windows does
            self.assertFalse(machine.has("tool"))

    def test_asks_once_and_from_the_home_folder(self) -> None:
        machine = self.machine(tool='echo x >> counter; echo "1.2.3"')
        self.assertEqual([machine.tool("tool").version for _ in range(3)], ["1.2.3"] * 3)
        self.assertEqual((self.home / "counter").read_text(), "x\n")
        machine.run("tool", cache=False)
        machine.run("tool", cache=False)
        self.assertEqual((self.home / "counter").read_text(), "x\n" * 3)

    def test_gives_up_on_tools_that_hang(self) -> None:
        output = self.machine(slow="exec /bin/sleep 5").run("slow", timeout=0.1)
        self.assertEqual((output.code, output.error), (124, "no answer within 0.1 seconds"))

    def test_missing_commands(self) -> None:
        self.assertEqual(self.machine().run("missing").code, 127)

    def test_nvm_is_a_function_and_not_a_command(self) -> None:
        folder = self.folder({"nvm.sh": ""})
        self.assertFalse(Machine(env={}, home=folder).has("nvm"))
        self.assertTrue(Machine(env={"NVM_DIR": str(folder)}, home=folder).has("nvm"))


class VirtualenvTest(unittest.TestCase):
    """`uvx runpls` must not mistake its own Python for the user's."""

    def path(self, prefix: str, **env: str) -> str:
        own, other = str(Path(prefix, "bin")), str(Path("/usr/bin"))
        path = os.pathsep.join((own, other))
        with (
            mock.patch.object(sys, "prefix", prefix),
            mock.patch.object(sys, "base_prefix", "/usr"),
        ):
            return Machine(env={"PATH": path, **env}).env["PATH"]

    def test_hides_the_environment_it_runs_in(self) -> None:
        self.assertEqual(self.path("/cache/uvx"), str(Path("/usr/bin")))

    def test_unless_the_user_activated_it(self) -> None:
        self.assertIn("project", self.path("/project/.venv", VIRTUAL_ENV="/project/.venv"))


class PortTest(unittest.TestCase):
    def test_listening(self) -> None:
        with socket.create_server(("127.0.0.1", 0)) as server:
            port = server.getsockname()[1]
            self.assertTrue(Machine().listening(port))
        self.assertFalse(Machine().listening(port))

    def test_owner(self) -> None:
        lsof = "lsof -nP -iTCP:5432 -sTCP:LISTEN -Fpc"
        ss = "ss -ltnpH sport = :5432"
        line = 'LISTEN 0 244 127.0.0.1:5432 0.0.0.0:* users:(("postgres",pid=812,fd=6))'
        for tool, answers in (
            ("lsof", {lsof: Output(0, "p812\ncpostgres\nf6\n", "")}),
            ("ss", {ss: Output(0, line, "")}),
        ):
            with self.subTest(tool):
                machine = FakeMachine({tool: ""}, answers=answers)
                self.assertEqual(Machine.port_owner(machine, 5432), "postgres (pid 812)")
                self.assertEqual(Machine.port_owner(FakeMachine({tool: ""}), 5432), "")
        self.assertEqual(Machine.port_owner(FakeMachine(), 5432), "")


if __name__ == "__main__":
    unittest.main()
