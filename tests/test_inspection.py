"""Local inspection of divergent checkouts, sibling repositories and task worktrees."""
import json
from pathlib import Path

import test_framework as base
import test_workspace as helpers


class InspectionTests(base.ProjectFixture):
    git = helpers.WorkspaceTests.git

    def setUp(self):
        super().setUp()
        self.git(self.base, "init", "-q", "-b", "main", str(self.project))
        self.tasks = self.project / "docs/tasks"
        self.tasks.mkdir(parents=True)
        self.template("1.0.0")
        self.checkpoint("APP-4")
        self.commit()

    def template(self, version):
        path = self.project / ".project/template-state.json"
        path.parent.mkdir(exist_ok=True)
        path.write_text(json.dumps({"schema_version": 1, "template_version": version,
                                    "answers": {"kind": "workspace", "name": "private-manifest"}}))

    def checkpoint(self, task, note="draft"):
        (self.tasks / f"{task}.json").write_text(json.dumps({"summary": "private-task " + note}))

    def inspect(self, root, *args, expected=0):
        # Include the index, refs and reflogs so even a silent status refresh is visible.
        def snapshot():
            return {p: (p.stat().st_mtime_ns, p.read_bytes()) for p in root.rglob("*") if p.is_file()}

        before = snapshot()
        result = base.run(base.FRAMEWORK, "inspect", root, *args)
        self.assertEqual(snapshot(), before)
        self.assertEqual(result.returncode, expected, result.stdout + result.stderr)
        self.assertNotIn("private-", result.stdout + result.stderr)
        value = json.loads(result.stdout)
        self.assertEqual(value["remote_operations"], [])
        return value

    def test_distinguishes_working_head_and_target_and_reports_checkpoint_collisions(self):
        self.git(self.project, "switch", "-qc", "develop")
        self.template("1.2.0")
        self.checkpoint("APP-1", "on target")
        self.commit()
        self.checkpoint("APP-3")
        self.commit()
        target = self.git(self.project, "rev-parse", "HEAD").stdout.strip()
        self.git(self.project, "remote", "add", "origin", str(self.base / "private-origin"))
        self.git(self.project, "update-ref", "refs/remotes/origin/develop", target)
        self.git(self.project, "switch", "-q", "main")
        self.git(self.project, "branch", "--set-upstream-to=origin/develop")
        self.template("1.1.0")
        self.checkpoint("APP-2")
        self.commit()
        head = self.git(self.project, "rev-parse", "HEAD").stdout.strip()
        self.template("1.3.0")
        self.checkpoint("APP-1", "untracked collision")
        self.checkpoint("APP-4", "edited")
        (self.project / "private-unrelated.txt").write_text("private-content")

        report = self.inspect(self.project, "--target", "origin/develop", "--task", "APP-1")
        self.assertEqual(report["status"], "inspected")
        item, = report["checkouts"]
        self.assertEqual((item["branch"], item["head"], item["dirty"]), ("main", head, True))
        comparison = item["target"]
        self.assertEqual((comparison["head"], comparison["ahead"], comparison["behind"]), (target, 1, 2))
        self.assertEqual([template["version"] for template in
                          (item["working_template"], item["head_template"], comparison["template"])],
                         ["1.3.0", "1.1.0", "1.2.0"])
        checkpoints = item["checkpoints"]
        self.assertEqual((checkpoints["local"], checkpoints["local_only"], checkpoints["target_only"]), (3, 1, 1))
        self.assertEqual((checkpoints["uncommitted"], checkpoints["untracked"]), (2, 1))
        self.assertEqual(checkpoints["untracked_on_target"], ["APP-1"])
        self.assertEqual(checkpoints["task"], {"id": "APP-1", "git_status": "??", "local": True, "on_target": True})

        # Without --target the locally cached upstream is used, even with no reachable remote.
        upstream = self.inspect(self.project, "--task", "APP-3")["checkouts"][0]
        self.assertEqual(upstream["target"]["ref"], "refs/remotes/origin/develop")
        self.assertEqual(upstream["target"]["head"], target)
        self.assertEqual(upstream["checkpoints"]["task"],
                         {"id": "APP-3", "git_status": None, "local": False, "on_target": True})

    def test_sibling_discovery_matches_the_task_branch_in_linked_worktrees_only(self):
        self.git(self.project, "branch", "-m", "feature/APP-10")
        linked = self.base / "archive" / "checkout with spaces"
        self.git(self.project, "worktree", "add", "-q", "-b", "fix/APP-1-login", str(linked))
        sibling = self.base / "web"
        self.git(self.base, "init", "-q", "-b", "main", str(sibling))
        report = self.inspect(self.base, "--task", "APP-1")
        self.assertEqual(report["status"], "inspected")
        first, second = report["checkouts"]
        self.assertEqual([Path(item["path"]) for item in (first, second)],
                         [self.project.resolve(), sibling.resolve()])
        self.assertEqual(first["branch"], "feature/APP-10")
        self.assertEqual(first["worktrees"]["count"], 2)
        match, = first["worktrees"]["branch_matches"]
        self.assertEqual(Path(match["path"]).resolve(), linked.resolve())
        self.assertEqual((match["branch"], match["head"]), ("fix/APP-1-login", first["head"]))
        self.assertEqual(second["worktrees"]["branch_matches"], [])
        self.assertEqual(second["working_template"]["state"], "absent")
        self.assertIsNone(second["head"])
        self.assertIsNone(second["target"])

    def test_missing_ref_is_unknown_not_an_empty_destination(self):
        report = self.inspect(self.project, "--target", "origin/missing", "--task", "APP-4", expected=2)
        self.assertEqual(report["status"], "partial")
        item, = report["checkouts"]
        self.assertTrue(item["error"])
        self.assertEqual(item["target"], {"ref": "origin/missing", "head": None})
        self.assertTrue(item["checkpoints"]["task"]["local"])
        self.assertIsNone(item["checkpoints"]["task"]["on_target"])
        self.assertNotIn("target_only", item["checkpoints"])
        self.assertNotIn("local_only", item["checkpoints"])

    def test_shallow_history_cannot_establish_divergence(self):
        self.git(self.project, "branch", "old")
        self.template("1.2.0")
        self.commit()
        copy = self.base / "shallow"
        self.git(self.base, "clone", "--depth=1", "--no-single-branch", self.project.as_uri(), str(copy))
        report = self.inspect(copy, "--target", "origin/old", expected=2)
        item, = report["checkouts"]
        self.assertIn("Shallow", item["error"])
        self.assertNotIn("behind", item["target"])
        self.assertEqual(item["target"]["template"]["version"], "1.0.0")

    def test_missing_blob_in_a_partial_checkout_does_not_imply_absent_template(self):
        # A tree can name a blob that isn't available locally. Leave the working index alone.
        import subprocess
        sha = self.git(self.project, "rev-parse", "HEAD").stdout.strip()

        def tree(record):
            return subprocess.run(["git", "-C", str(self.project), "mktree", "--missing"], text=True,
                                  input=record, capture_output=True, check=True).stdout.strip()

        meta = tree(f"100644 blob {'a' * len(sha)}\ttemplate-state.json\n")
        root = tree(f"040000 tree {meta}\t.project\n")
        target = self.git(self.project, "commit-tree", root, "-m", "Unmaterialized template").stdout.strip()
        self.git(self.project, "update-ref", "refs/remotes/origin/other", target)
        report = self.inspect(self.project, "--target", "origin/other", expected=2)
        self.assertEqual(report["status"], "partial")
        self.assertEqual(report["checkouts"][0]["target"]["template"]["state"], "unavailable")

    def test_a_vanished_upstream_still_identifies_the_intended_target(self):
        ref = "refs/remotes/origin/develop"
        self.git(self.project, "remote", "add", "origin", str(self.base / "private-origin"))
        self.git(self.project, "update-ref", ref, "HEAD")
        self.git(self.project, "branch", "--set-upstream-to=origin/develop")
        self.git(self.project, "update-ref", "-d", ref)
        report = self.inspect(self.project, expected=2)
        self.assertEqual(report["status"], "partial")
        item, = report["checkouts"]
        self.assertEqual(item["upstream"], ref)
        self.assertEqual(item["target"], {"ref": ref, "head": None})
        self.assertTrue(item["error"])

    def test_ambiguous_short_ref_requires_a_qualified_target(self):
        ref = "refs/remotes/origin/main"
        target = self.git(self.project, "rev-parse", "HEAD").stdout.strip()
        self.git(self.project, "update-ref", ref, target)
        self.template("1.2.0")
        self.commit()
        self.git(self.project, "branch", "origin/main")
        ambiguous = self.inspect(self.project, "--target", "origin/main", expected=2)
        self.assertEqual(ambiguous["status"], "partial")
        item, = ambiguous["checkouts"]
        self.assertTrue(item["error"])
        self.assertIsNone(item["target"]["head"])
        self.assertNotIn("ahead", item["target"])

        report = self.inspect(self.project, "--target", ref)
        self.assertEqual(report["status"], "inspected")
        item, = report["checkouts"]
        self.assertEqual(item["target"]["head"], target)
        self.assertEqual(item["target"]["template"]["version"], "1.0.0")
        self.assertEqual(item["head_template"]["version"], "1.2.0")
