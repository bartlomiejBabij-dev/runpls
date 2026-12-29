"""Commands have to survive being pasted, even if a folder has a name made to do harm."""

import base64
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from runpls import model
from runpls.model import Fix, shell_join

WORDS = {
    "web/app": "web/app",
    "my app": '"my app"',
    "it's": '"it\'s"',
    "R&D": '"R&D"',
    "a|b;c": '"a|b;c"',
    "a^b<c>": '"a^b<c>"',
    "@scope/ui": '"@scope/ui"',
    "a,b": '"a,b"',
    "{x}(y)#z": '"{x}(y)#z"',
    "żółw": '"żółw"',
    "$(boom)": '"?(boom)"',
    "`boom`": '"?boom?"',
    "%PATH%": '"?PATH?"',
    "!x": '"?x"',
    'a" & boom "': '"a? & boom ?"',
    "a\u201d; boom \u201c": '"a?; boom ?"',
    "a\nboom": '"a?boom"',
}


def in_powershell(program: str, line: str) -> "list[str]":
    encoded = base64.b64encode(line.encode("utf-16-le")).decode()
    return [program, "-NoProfile", "-NonInteractive", "-EncodedCommand", encoded]


class ShellTest(unittest.TestCase):
    def test_posix(self) -> None:
        with mock.patch.object(model, "WINDOWS", False):
            self.assertEqual(Fix.run(("a", "b c"), cwd="$(x)").text, "cd '$(x)' && a 'b c'")

    def test_windows(self) -> None:
        with mock.patch.object(model, "WINDOWS", True):
            for word, expected in WORDS.items():
                with self.subTest(word):
                    self.assertEqual(shell_join((word,)), expected)
            command = (r".venv\Scripts\python", "-m", "pip")
            self.assertEqual(shell_join(command), r".venv\Scripts\python -m pip")
            self.assertEqual(Fix.run(("a", "b c"), cwd="R&D").text, 'cd "R&D" && a "b c"')

    def test_real_shells_see_one_harmless_word_each(self) -> None:
        python = Path(sys.executable)
        with mock.patch.object(model, "WINDOWS", True):
            line = f"{python.name} show.py {shell_join(tuple(WORDS))}"
        expected = [quoted.strip('"') for quoted in WORDS.values()]
        commands: dict[str, str | list[str]] = {
            name: in_powershell(name, line) for name in ("pwsh", "powershell")
        }
        if os.name == "nt":
            commands["cmd"] = f'cmd /d /s /c "{line}"'
        else:
            commands["bash"] = ["bash", "-c", line]
        env = {**os.environ, "PATH": os.pathsep.join((str(python.parent), os.environ["PATH"]))}
        with tempfile.TemporaryDirectory() as folder:
            script = "import json, sys; print(json.dumps(sys.argv[1:]))"
            Path(folder, "show.py").write_text(script)
            for name, command in commands.items():
                if shutil.which(name):
                    with self.subTest(name):
                        done = subprocess.run(
                            command, cwd=folder, env=env, capture_output=True, encoding="utf-8"
                        )
                        self.assertEqual(json.loads(done.stdout or "null"), expected, done.stderr)


if __name__ == "__main__":
    unittest.main()
