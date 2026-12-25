"""Verify component identity and update only the intended Git branch. All remotes are local."""
import json

import test_framework as base
import test_workspace as helpers


class RepositoryIdentityTests(base.ProjectFixture):
    git = helpers.WorkspaceTests.git
    workspace = helpers.WorkspaceTests.workspace
    remotes = helpers.WorkspaceTests.remotes
    repos = helpers.WorkspaceTests.repos
    checkpoint = helpers.WorkspaceTests.checkpoint

    def setUp(self):
        super().setUp()
        self.workspace()
        result = self.remotes("backend")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.checkout = self.project / "repos/backend"
        self.remote = self.base / "remotes/backend"

    def test_https_and_ssh_preserve_the_entire_namespace_without_printing_credentials(self):
        url = "https://example.invalid/team/services/backend.git"
        self.assertEqual(base.run(self.script, "repo", "--name", "backend", "--url", url, "--apply").returncode, 0)
        for remote, matches in [
                ("git@EXAMPLE.invalid:team/services/backend.git", True),
                ("ssh://git@example.invalid:22/team/services/backend/", True),
                ("https://user:test-private@example.invalid:443/team/services/backend", True),
                ("https://user:test-private@example.invalid/elsewhere/services/backend", False),
                ("git@other.invalid:team/services/backend.git", False),
                ("ssh://git@example.invalid:2022/team/services/backend.git", False)]:
            with self.subTest(remote=remote):
                self.git(self.checkout, "remote", "set-url", "origin", remote)
                state = base.run(self.script, "status")
                self.assertIs(json.loads(state.stdout)["repositories"][0]["remote_mismatch"], not matches)
                result = base.run(self.script, "verify", "--repo", "backend")
                self.assertEqual(result.returncode, 0 if matches else 2, result.stdout)
                self.assertNotIn("test-private", state.stdout + state.stderr + result.stdout + result.stderr)

    def test_branch_remote_overrides_origin_and_invalidates_an_earlier_pass(self):
        self.assertEqual(base.run(self.script, "verify").returncode, 0)
        self.git(self.checkout, "remote", "add", "other", "https://example.invalid/org/other")
        self.git(self.checkout, "config", "branch.main.remote", "other")
        self.assertEqual(self.checkpoint("--repo", "backend").returncode, 2)
        self.assertEqual(base.run(self.script, "verify").returncode, 2)
        item = json.loads(base.run(self.script, "status").stdout)["repositories"][0]
        self.assertTrue(item["remote_mismatch"])
        self.assertNotEqual(item["verification"], "passed")
        self.git(self.checkout, "config", "--unset", "branch.main.remote")
        self.git(self.checkout, "remote", "remove", "origin")
        self.assertEqual(base.run(self.script, "verify").returncode, 2)

    def test_a_folder_is_recognized_by_any_name_the_system_accepts_for_it(self):
        worktree = self.base / "caf\u00e9-task"
        self.git(self.checkout, "worktree", "add", "-q", "--detach", str(worktree))
        names = [name for name in ("CAF\u00c9-Task", "cafe\u0301-task") if (self.base / name).exists()]
        if not names:
            self.skipTest("this file system tells these names apart")
        for name in names:
            with self.subTest(name=ascii(name)):
                result = base.run(self.script, "verify", "--repo", f"backend={self.base / name}")
                self.assertEqual(result.returncode, 0, result.stdout)
        (self.checkout / "inner").mkdir()
        self.assertEqual(base.run(self.script, "verify", "--repo", f"backend={self.checkout / 'inner'}").returncode, 2)

    def test_selecting_two_worktrees_for_one_component_cannot_discard_the_first(self):
        worktree = self.base / "other"
        self.git(self.checkout, "worktree", "add", "-q", "--detach", str(worktree))
        selectors = ["--repo", "backend", "--repo", f"backend={worktree}"]
        self.assertEqual(base.run(self.script, "verify", *selectors).returncode, 2)
        self.assertFalse((self.project / ".project/local/verification.json").exists())
        self.assertEqual(base.run(self.script, "verify", "--repo", "backend").returncode, 0)
        self.assertEqual(self.checkpoint(*selectors).returncode, 2)

    def test_local_component_without_a_registered_url_still_supports_checks(self):
        config = self.project / ".project/config.json"
        value = json.loads(config.read_text())
        value["repositories"][0]["url"] = ""
        config.write_text(json.dumps(value))
        self.git(self.checkout, "remote", "remove", "origin")
        self.assertIsNone(json.loads(self.repos().stdout)["repositories"][0]["remote_mismatch"])
        self.assertEqual(base.run(self.script, "verify").returncode, 0)
        self.assertEqual(self.checkpoint("--repo", "backend").returncode, 0)

    def test_update_skips_unsuitable_checkouts_before_fetching(self):
        self.git(self.remote, "commit", "-qm", "Remote change", "--allow-empty")
        self.git(self.remote, "branch", "release")
        original = self.git(self.checkout, "rev-parse", "HEAD").stdout

        def skipped(code):
            result = self.repos("--update")
            self.assertEqual(result.returncode, code, result.stdout)
            report = json.loads(result.stdout)
            self.assertEqual(report["status"], "failed" if code else "partial")
            self.assertEqual(report["updates"][0]["action"], "left_as_is")
            self.assertTrue(report["updates"][0]["reason"])
            self.assertFalse((self.checkout / ".git/FETCH_HEAD").exists())
            for ref in ("HEAD", "origin/main"):
                self.assertEqual(self.git(self.checkout, "rev-parse", ref).stdout, original)

        self.git(self.checkout, "switch", "-q", "--detach")
        skipped(0)
        self.git(self.checkout, "switch", "-q", "-c", "feature")
        skipped(0)
        self.git(self.checkout, "switch", "-q", "main")
        (self.checkout / "app.py").write_text("value = 2\n")
        skipped(0)
        (self.checkout / "app.py").write_text("value = 1\n")
        self.git(self.checkout, "config", "branch.main.merge", "refs/heads/release")
        skipped(1)
        self.git(self.checkout, "config", "--unset", "branch.main.merge")
        skipped(1)
        self.git(self.checkout, "config", "branch.main.merge", "refs/heads/main")
        self.git(self.checkout, "remote", "set-url", "origin", "https://example.invalid/org/different")
        skipped(1)

    def test_update_advances_the_branch_even_with_local_squash_preferences(self):
        self.git(self.checkout, "config", "branch.main.mergeOptions", "--squash")
        (self.remote / "app.py").write_text("value = 3\n")
        self.git(self.remote, "commit", "-qam", "Remote change")
        result = self.repos("--update")
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertEqual(json.loads(result.stdout)["updates"][0]["action"], "updated")
        self.assertEqual(self.git(self.checkout, "rev-parse", "HEAD").stdout,
                         self.git(self.remote, "rev-parse", "HEAD").stdout)
        self.assertFalse(self.git(self.checkout, "status", "--porcelain").stdout)

    def test_update_protects_ignored_files_when_the_target_adds_that_path(self):
        private = self.checkout / "local.settings"
        private.write_text("local")
        (self.checkout / ".git/info/exclude").write_text("local.settings\n")
        (self.remote / "local.settings").write_text("default")
        self.git(self.remote, "add", "local.settings")
        self.git(self.remote, "commit", "-qm", "Add settings")
        before = self.git(self.checkout, "rev-parse", "HEAD").stdout
        result = self.repos("--update")
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertEqual(json.loads(result.stdout)["status"], "failed")
        self.assertEqual(private.read_text(), "local")
        self.assertEqual(self.git(self.checkout, "rev-parse", "HEAD").stdout, before)

    def test_update_distinguishes_current_diverged_and_unreachable(self):
        result = self.repos("--update")
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertEqual(json.loads(result.stdout)["updates"][0]["action"], "up_to_date")
        self.git(self.checkout, "commit", "-qm", "Local change", "--allow-empty")
        self.git(self.remote, "commit", "-qm", "Remote change", "--allow-empty")
        original = self.git(self.checkout, "rev-parse", "HEAD").stdout
        result = self.repos("--update")
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertIn("fast-forward", json.loads(result.stdout)["updates"][0]["reason"])
        self.assertEqual(self.git(self.checkout, "rev-parse", "HEAD").stdout, original)
        self.remote.rename(self.remote.with_name("unavailable"))
        result = self.repos("--update")
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertEqual(json.loads(result.stdout)["updates"][0]["reason"], "fetch failed")
        self.assertEqual(self.git(self.checkout, "rev-parse", "HEAD").stdout, original)
