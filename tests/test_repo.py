import unittest

from runpls.repo import ManifestError, Repo, find_root
from tests.helpers import RepoTestCase


class LayoutTest(RepoTestCase):
    def test_finds_nested_projects_but_not_side_projects(self) -> None:
        manifest = "package.json"
        root = self.folder(
            {
                f"{path}/{manifest}": "{}"
                for path in (
                    "frontend",
                    "apps/web",
                    "apps/admin",
                    "a/b/too-deep",
                    "examples/basic",
                    "docs",
                    "dev-docs",
                    "node_modules/left-pad",
                    "android",
                    ".hidden",
                )
            }
        )
        self.assertEqual(Repo(root).dirs, [".", "apps/admin", "apps/web", "frontend"])

    def test_the_root_wins_over_nested_projects(self) -> None:
        repo = Repo(self.folder({"go.mod": "", "tools2/go.mod": "", "web/package.json": "{}"}))
        self.assertEqual(repo.where("go.mod"), ["."])
        self.assertEqual(repo.where("package.json"), ["web"])

    def test_a_listing_stands_in_for_files_that_were_not_downloaded(self) -> None:
        listing = frozenset({"api/go.mod", "api/cmd/server/main.go", "README.md"})
        repo = Repo(self.folder(), clone_url="https://example.com/x", listing=listing)
        self.assertTrue(repo.has("api/cmd/server/main.go"))
        self.assertFalse(repo.has("api/main.go"))
        self.assertEqual(repo.text("api/go.mod"), "")
        self.assertEqual(repo.where("go.mod"), ["api"])


class ReadingTest(RepoTestCase):
    def test_text_copes_with_encodings_and_absence(self) -> None:
        root = self.folder(
            {
                "utf16.txt": "flask==3.0\n".encode("utf-16"),
                "bom.txt": b"\xef\xbb\xbfflask",
                "broken.txt": b"caf\xe9",
            }
        )
        repo = Repo(root)
        self.assertEqual(repo.text("utf16.txt"), "flask==3.0\n")
        self.assertEqual(repo.text("bom.txt"), "flask")
        self.assertEqual(repo.text("broken.txt"), "caf\ufffd")
        self.assertEqual(repo.text("missing.txt"), "")
        self.assertEqual(repo.text("."), "")

    def test_word_skips_comments_and_blank_lines(self) -> None:
        repo = Repo(self.folder({".nvmrc": "# pinned\n\n  v20.1.0  # why\n"}))
        self.assertEqual(repo.word(".nvmrc"), "v20.1.0")

    def test_malformed_manifests_name_the_file(self) -> None:
        repo = Repo(
            self.folder({"package.json": '{"name": }', "empty.json": "", "list.json": "[]"})
        )
        with self.assertRaises(ManifestError) as caught:
            repo.json("package.json")
        self.assertEqual(caught.exception.path, "package.json")
        self.assertIn("line 1", caught.exception.reason)
        self.assertEqual(repo.json("empty.json"), {})
        self.assertEqual(repo.json("list.json"), {})


class FindRootTest(RepoTestCase):
    def test_climbs_to_the_monorepo_that_has_the_lockfile(self) -> None:
        root = self.folder(
            {
                ".git/HEAD": "",
                "package.json": "{}",
                "apps/web/package.json": "{}",
                "apps/web/src/a.js": "",
            }
        )
        for start in ("apps/web/src", "apps/web", "apps", "."):
            with self.subTest(start):
                self.assertEqual(find_root(root / start), root)

    def test_stays_with_a_project_that_the_root_would_not_see(self) -> None:
        root = self.folder({".git/HEAD": "", "Makefile": "", "a/b/c/package.json": "{}"})
        self.assertEqual(find_root(root / "a/b/c"), root / "a/b/c")

    def test_ignores_stray_manifests_above_a_folder_without_git(self) -> None:
        root = self.folder({"package.json": "{}", "project/go.mod": ""})
        self.assertEqual(find_root(root / "project"), root / "project")

    def test_never_leaves_the_repository(self) -> None:
        root = self.folder({"package.json": "{}", "inner/.git/HEAD": "", "inner/notes/a.txt": ""})
        self.assertEqual(find_root(root / "inner/notes"), root / "inner/notes")


if __name__ == "__main__":
    unittest.main()
