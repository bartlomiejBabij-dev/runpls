# Contributing

Thank you for helping! You need Python 3.9 or newer, and nothing else to run the tests:

```sh
git clone https://github.com/bartlomiejBabij-dev/runpls && cd runpls
python3 -m runpls some/folder   # run it from the source
python3 -m unittest             # takes a few seconds
make lint                       # what CI checks as well, needs ruff and mypy
```

## Principles

1. **A false alarm is worse than a missed problem.** People stop reading a tool that cries wolf. If
   a constraint or a file is not understood, say nothing.
2. **Never run code from the repo that is checked**, and never use the network for it.
3. **Every problem comes with a way out**, preferably a command that works on this very machine.
4. **`--fix` stays inside the project.** Installing runtimes and starting services is for people.
5. **No dependencies.** That is what makes one small file possible.

## How it fits together

```
runpls/
  cli.py        arguments, exit codes, the conversation around --fix
  scan.py       runs all checks and sums them up in a Report
  repo.py       what the repository says: files, manifests, nested projects
  machine.py    what the computer has: commands, versions, ports
  recipes.py    how to install things, per package manager
  versions.py   version ranges in the dialects of npm, Python, Ruby and PHP
  checks/       one module per topic, each turns a Repo and a Machine into Results
  render.py     Report to text or JSON
  fixer.py      carries out fixes
  remote.py     looks at repositories that are not cloned
```

## Support another tool

If all it takes is finding a program and comparing its version, it is data. Add a `Kit` to
[`runpls/checks/toolbox.py`](runpls/checks/toolbox.py):

```python
(
    Kit(
        "Crystal",
        "crystal",
        ("shard.yml",),
        ("crystal",),
        declared=r"(?m)^crystal:\s*[\"']?([^\"'\n]+)",
        declared_as="crystal",
        start=(("", "shards install && shards run"),),
    ),
)
```

and tell people how to install it in [`runpls/recipes.py`](runpls/recipes.py). The first line whose
program is present wins:

```python
"crystal": (
    ("brew", "brew install crystal"),
    ("", "install Crystal from https://crystal-lang.org/install/"),
),
```

`shard.yml` marks a project of its own, so it also goes into `MANIFESTS` in
[`runpls/repo.py`](runpls/repo.py). Add a line to `KitTest` in
[`tests/test_languages.py`](tests/test_languages.py), and you are done.

## Fix a wrong report

Start with a test that describes the repo and the machine. Neither has to exist:

```python
def test_a_range_is_a_promise(self) -> None:
    files = {"package.json": {"engines": {"node": ">=24"}}}
    node = self.run_check(CHECK, files, FakeMachine({"node": "v22.1.0"}))["node"]
    self.assertResult(node, FAIL, "22.1.0, needs >=24")
```

## Pull requests

Keep them small and explain which problem they solve. If you change any wording, run
`python3 scripts/render_demo.py` to redraw the picture in the README.
