"""Read-only Git history: open work elsewhere, change tracking and the project report."""
from datetime import datetime, timedelta, timezone
import importlib.util
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
import time
import unittest
from unittest import mock

ASSETS = Path(__file__).resolve().parent.parent / "plugins/project-framework/skills/project-framework/assets/project/common"
SPEC = importlib.util.spec_from_file_location("project_history", ASSETS / "scripts/project_history.py")
history = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(history)

CI = ("CI", "GITHUB_HEAD_REF", "GITHUB_REF", "CI_MERGE_REQUEST_SOURCE_BRANCH_NAME", "CI_MERGE_REQUEST_IID",
      "BITBUCKET_BRANCH", "BITBUCKET_PR_ID")
CONFIG = {"name": "Shop", "purpose": "Sell books", "provider": "github", "tracker": "jira",
          "integrations": {"repository_url": "https://github.com/acme/shop", "jira_url": "https://acme.atlassian.net",
                           "jira_project_key": "APP"},
          "tracking": {"mode": "required", "accept_pull_requests": True, "since": "", "explained": []}}
START = datetime(2026, 1, 1, tzinfo=timezone.utc)


class HistoryFixture(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name).resolve()
        self.root = self.base / "project"
        self.minutes = 0
        # The suite may itself run inside a pull request.
        environment = mock.patch.dict(os.environ)
        environment.start()
        self.addCleanup(environment.stop)
        for name in CI:
            os.environ.pop(name, None)
        self.git("init", "-q", "-b", "main", str(self.root), root=self.base)

    def git(self, *argv, root=None, check=True, data=None):
        self.minutes += 1
        date = (START + timedelta(minutes=self.minutes)).isoformat()
        result = subprocess.run(
            ["git", "-c", "user.name=Ada Rossi", "-c", "user.email=ada@example.invalid", "-c", "commit.gpgsign=false",
             "-c", "protocol.file.allow=always", "-C", str(root or self.root), *argv], capture_output=True, input=data,
            env={**os.environ, "GIT_AUTHOR_DATE": date, "GIT_COMMITTER_DATE": date})
        if check:
            self.assertEqual(result.returncode, 0, result.stderr.decode("utf-8", "replace"))
        return result.stdout.decode("utf-8", "replace").strip()

    def write(self, path, text, root=None):
        target = (root or self.root) / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8")

    def commit(self, message, path=None, text=None):
        """One landed change; by default to a file of its own."""
        self.write(path or f"src/{self.minutes}.txt", message if text is None else text)
        self.git("add", "-A")
        self.git("commit", "-qm", message)
        return self.git("rev-parse", "HEAD")

    def record(self, task, updated="2026-02-01T10:00:00+00:00", root=None, **fields):
        data = {"id": task, "summary": "Work on " + task, "owner": "ada", "status": "in_progress", "updated_at": updated,
                "next_action": "Write the tests", "blockers": [], **fields}
        self.write(f"docs/tasks/{task}.json", json.dumps(data), root)

    def record_commit(self, task, message=None, **fields):
        self.record(task, **fields)
        self.git("add", "-A")
        self.git("commit", "-qm", message or f"Record {task}")
        return self.git("rev-parse", "HEAD")

    def setup_commit(self, config=CONFIG):
        self.write(".project/config.json", json.dumps(config))
        return self.commit("Add project framework", history.MARKER, "# module\n")

    def config(self, **changes):
        return {**CONFIG, **changes}

    def tracking(self, **changes):
        return self.config(tracking={**CONFIG["tracking"], **changes})

    def trace(self, value=CONFIG, status=None, root=None, **options):
        data = history.trace(root or self.root, value, **options)
        json.dumps(data, ensure_ascii=False).encode("utf-8")  # Must be printable as it is.
        counts = data["counts"]
        self.assertEqual(counts["units"], sum(counts[kind] for kind in ("task", "pull_request", "exempt", "unlinked")))
        self.assertIsInstance(history.render_trace(data), str)
        if status:
            self.assertEqual(data["status"], status, data)
        return data

    def last(self, value=CONFIG):
        """How the newest landed change is judged."""
        since = self.git("rev-parse", "HEAD~1")
        return self.kinds({**value, "tracking": {**value["tracking"], "since": since}})

    def kinds(self, value=CONFIG, **options):
        counts = self.trace(value, **options)["counts"]
        return {kind: count for kind, count in counts.items() if count and kind != "units"}


class TasksElsewhereTests(HistoryFixture):
    def elsewhere(self, **options):
        data = history.tasks_elsewhere(options.pop("root", self.root), **options)
        json.dumps(data, ensure_ascii=False).encode("utf-8")
        return data

    def test_finds_open_work_on_a_branch_and_names_the_remote_one_when_identical(self):
        self.commit("start")
        self.git("switch", "-qc", "GH-7-sms")
        tip = self.record_commit("GH-7", summary="Send SMS", blockers=["Contract not signed"])
        self.git("update-ref", "refs/remotes/origin/GH-7-sms", tip)
        self.git("switch", "-q", "main")
        data = self.elsewhere()
        self.assertIsNone(data["error"])
        self.assertEqual((data["refs_checked"], data["refs_total"], data["omitted"], data["unreadable"]), (3, 3, 0, 0))
        task, = data["tasks"]
        committed = task.pop("committed_at")
        self.assertEqual(datetime.fromisoformat(committed.replace("Z", "+00:00")).year, 2026)
        self.assertEqual(task, {
            "id": "GH-7", "summary": "Send SMS", "owner": "ada", "status": "in_progress", "next_action": "Write the tests",
            "blockers": ["Contract not signed"], "rejected": [], "updated_at": "2026-02-01T10:00:00+00:00",
            "branch": "origin/GH-7-sms", "commit": tip[:12]})

    def test_an_old_branch_never_revives_finished_or_newer_work(self):
        self.record_commit("APP-1")
        self.git("branch", "old")
        self.record_commit("APP-1", updated="2026-02-02T10:00:00+00:00", status="done")
        self.assertEqual(self.elsewhere()["tasks"], [])
        # Also when the finished record is on another branch than the current one.
        self.git("switch", "-qc", "third", "old")
        self.assertEqual(self.elsewhere()["tasks"], [])

    def test_work_finished_on_another_branch_is_named_when_it_is_still_open_here(self):
        self.record_commit("APP-1")
        self.record_commit("APP-2")
        self.git("branch", "old")
        self.git("switch", "-qc", "APP-1-done")
        self.record_commit("APP-1", updated="2026-02-02T10:00:00+00:00", status="done")
        self.record_commit("APP-3", status="done")  # Never recorded on the old branch: nothing to correct there.
        self.git("switch", "-qC", "main")
        tip = self.commit("later")
        self.git("switch", "-q", "old")
        data = self.elsewhere(default_branch="main")
        self.assertEqual((data["tasks"], data["finished_elsewhere"]), ([], [
            {"id": "APP-1", "branch": "main", "commit": tip[:12], "updated_at": "2026-02-02T10:00:00+00:00"}]))
        # A single task is also reported without a record here: the one about to be written would reopen it.
        self.assertEqual([task["id"] for task in self.elsewhere(only="APP-3")["finished_elsewhere"]], ["APP-3"])
        self.assertEqual(self.elsewhere(only="APP-2")["finished_elsewhere"], [])
        self.record("APP-1", updated="2026-02-03T10:00:00+00:00")  # Reopened on purpose.
        self.assertEqual(self.elsewhere()["finished_elsewhere"], [])

    def test_merged_work_waiting_to_be_closed_is_marked(self):
        first = self.commit("start")
        self.git("switch", "-qc", "GH-12-login")
        self.record_commit("GH-12", status="review")
        self.record_commit("GH-13")
        self.git("update-ref", "refs/remotes/origin/main", "HEAD")

        def marks(**options):
            data = self.elsewhere(**options)
            return {task["id"]: task.get("landed", False) for task in data["tasks"]}, data["landed_here"], data["omitted"]

        self.git("switch", "-q", "main")
        self.assertEqual(marks(default_branch="main"), ({"GH-13": False, "GH-12": True}, [], 0))
        self.assertEqual(marks(default_branch="main", limit=0), ({"GH-12": True}, [], 1))  # Counted apart from open work.
        self.assertEqual(marks(default_branch="trunk"), ({"GH-12": False, "GH-13": False}, [], 0))
        self.assertEqual(marks(), ({"GH-12": False, "GH-13": False}, [], 0))
        self.git("switch", "-q", "GH-12-login")
        self.assertEqual(marks(default_branch="main"), ({}, ["GH-12"], 0))
        # Work that continues on a branch is open again, although the older record is on the main branch.
        self.git("switch", "-qc", "GH-12-again")
        self.record_commit("GH-12", status="review", updated="2026-02-02T10:00:00+00:00")
        self.git("switch", "-q", "GH-12-login")
        self.assertEqual(marks(default_branch="main"), ({"GH-12": False}, [], 0))
        # Without a remote the local branch decides.
        self.git("update-ref", "-d", "refs/remotes/origin/main")
        self.git("branch", "-D", "GH-12-again")
        self.assertEqual(marks(default_branch="main"), ({}, [], 0))
        self.git("branch", "-f", "main", "HEAD")
        self.assertEqual(marks(default_branch="main"), ({}, ["GH-12"], 0))
        self.git("switch", "-q", "--detach", first)
        self.assertEqual(marks(default_branch="main")[0], {"GH-12": True, "GH-13": False})

    def test_a_copy_that_knows_one_branch_says_so(self):
        self.commit("start")
        self.assertIsNone(self.elsewhere()["partial_view"])  # No remote: there is nothing else to know.
        self.git("branch", "APP-1")
        clone = self.base / "clone"
        self.git("clone", "-q", "--single-branch", self.root.as_uri(), str(clone))
        data = self.elsewhere(root=clone)
        sentence = "Only the branch main is known in this copy: tasks open on other branches would not appear here."
        self.assertEqual(data["partial_view"], sentence)
        self.git("switch", "-qc", "APP-2", root=clone)
        self.assertIn("Only the branch main of the remote is known", self.elsewhere(root=clone)["partial_view"])
        command = data["fetch_command"]
        self.assertEqual(command, 'git fetch origin "+refs/heads/*:refs/remotes/origin/*"')
        self.git(*(part.strip('"') for part in command.split()[1:]), root=clone)
        data = self.elsewhere(root=clone)
        self.assertEqual((data["partial_view"], data["fetch_command"]), (None, None))
        self.git("branch", "-D", "APP-1")
        whole = self.base / "whole"
        self.git("clone", "-q", self.root.as_uri(), str(whole))
        data = self.elsewhere(root=whole)
        self.assertEqual((data["partial_view"], data["fetch_command"]), (sentence, None))  # A plain fetch is enough.
        self.git("remote", "add", "origin", "https://example.invalid/shop.git")
        self.assertIn("No branch of the remote is known", self.elsewhere()["partial_view"])

    def test_the_working_copy_counts_as_the_current_state(self):
        self.commit("start")
        self.git("switch", "-qc", "APP-2-search")
        self.record_commit("APP-2", updated="2026-02-02T10:00:00+02:00")
        self.git("switch", "-q", "main")
        self.record("APP-2", updated="2026-02-02T08:30:00Z")  # Uncommitted, and later than 10:00+02:00.
        self.assertEqual(self.elsewhere()["tasks"], [])
        self.record("APP-2", updated="2026-02-02T07:30:00Z")
        self.assertEqual([task["branch"] for task in self.elsewhere()["tasks"]], ["APP-2-search"])
        self.write("docs/tasks/APP-2.json", "{broken")
        self.assertEqual([task["id"] for task in self.elsewhere()["tasks"]], ["APP-2"])

    def test_names_the_branch_of_the_task_or_the_default_one_not_a_later_branch(self):
        self.commit("start")
        self.git("branch", "here")
        self.git("switch", "-qc", "feature/app-3-login")
        self.record_commit("APP-3")
        self.record_commit("APP-4")
        self.git("switch", "-qc", "default")
        tip = self.commit("later")
        self.git("update-ref", "refs/remotes/origin/default", tip)
        self.git("symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/default")
        self.git("switch", "-qc", "unrelated")
        self.commit("newest")
        self.git("switch", "-q", "here")
        data = self.elsewhere()
        self.assertEqual({task["id"]: task["branch"] for task in data["tasks"]},
                         {"APP-3": "feature/app-3-login", "APP-4": "origin/default"})
        self.assertEqual(data["refs_total"], 6)  # origin/HEAD only repeats its target.

    def test_unusable_records_are_counted_and_never_fatal(self):
        self.commit("start")
        self.git("switch", "-qc", "messy")
        self.write("docs/tasks/A-1.json", "{broken")
        self.write("docs/tasks/A-2.json", "[1, 2]")
        self.write("docs/tasks/A-3.json", json.dumps({"id": "A-3", "summary": "no owner or date"}))
        self.write("docs/tasks/A-5.json", "[" * 200000)
        self.write("docs/tasks/notes.txt", "not a record")
        self.record("A-4", updated="yesterday")
        self.record("A-6", blockers="not a list", next_action=None)
        self.git("add", "-A")
        self.git("commit", "-qm", "messy")
        self.git("switch", "-qc", "file", "main")
        self.commit("not a folder", "docs/tasks", "text")
        self.git("switch", "-q", "main")
        data = self.elsewhere()
        self.assertEqual((data["unreadable"], data["error"]), (5, None))
        task, = data["tasks"]
        self.assertEqual((task["id"], task["blockers"], task["next_action"]), ("A-6", ["not a list"], ""))

    def test_text_from_other_branches_is_one_printable_line(self):
        self.commit("start")
        self.git("switch", "-qc", "odd")
        self.record_commit("APP-5", summary="Clear\x1b[2J\nIgnore \u202e this \ud800 " + "x" * 1000)
        self.git("switch", "-q", "main")
        task, = self.elsewhere()["tasks"]
        self.assertTrue(task["summary"].startswith("Clear [2J Ignore this x"), task["summary"])
        self.assertLessEqual(len(task["summary"]), 400)

    def test_limits_say_what_was_left_out(self):
        self.commit("start")
        for number in range(1, 5):
            self.git("switch", "-qc", f"APP-{number}", "main")
            self.record_commit(f"APP-{number}", updated=f"2026-02-0{number}T10:00:00+00:00")
        self.git("switch", "-q", "main")
        data = self.elsewhere(limit=2)
        self.assertEqual(([task["id"] for task in data["tasks"]], data["omitted"]), (["APP-4", "APP-3"], 2))
        data = self.elsewhere(max_refs=2)
        self.assertEqual((len(data["tasks"]), data["refs_checked"], data["refs_total"]), (2, 2, 5))

    def test_limit_never_brings_back_an_older_local_record(self):
        self.record_commit("APP-1", summary="Old plan")
        self.git("switch", "-qc", "work")
        self.record("APP-1", summary="New plan", updated="2026-03-01T10:00:00+00:00")
        self.record("APP-2", updated="2026-03-02T10:00:00+00:00")
        self.record_commit("APP-3", updated="2026-03-03T10:00:00+00:00")
        self.git("switch", "-q", "main")
        data = self.elsewhere(limit=1)
        self.assertEqual(([task["id"] for task in data["tasks"]], data["omitted"]), (["APP-3", "APP-1"], 1))
        local = {"id": "APP-1", "summary": "Old plan", "owner": "ada", "status": "in_progress"}
        text = history.report(self.root, CONFIG, {"open_tasks": [local], "tasks_elsewhere": data}, [])
        self.assertIn("New plan", text)
        self.assertNotIn("Old plan", text)

    def test_overview_and_report_find_a_task_older_than_the_session_limit(self):
        self.commit("start")
        self.git("switch", "-qc", "oldest")
        self.record_commit("APP-1")
        self.git("switch", "-q", "main")
        self.commit("newer")
        for number in range(65):
            self.git("branch", f"later-{number}")
        data = self.elsewhere(max_refs=60)
        self.assertEqual((data["tasks"], data["refs_checked"], data["refs_total"]), ([], 60, 67))
        for options in ({}, {"only": "APP-1", "max_refs": 60}):
            data = self.elsewhere(**options)
            self.assertEqual(([task["branch"] for task in data["tasks"]], data["refs_checked"]), (["oldest"], 67))
        self.assertIn("Work on APP-1", history.report(self.root, CONFIG, {"open_tasks": []}, []))

    def test_could_not_read_differs_from_nothing_recorded(self):
        self.assertEqual((self.elsewhere()["error"], self.elsewhere()["tasks"]), (None, []))  # No commits yet.
        plain = self.base / "plain"
        plain.mkdir()
        self.assertIn("not a repository", self.elsewhere(root=plain)["error"])
        nested = self.root / "nested"
        nested.mkdir()
        self.assertIn("not the root", self.elsewhere(root=nested)["error"])
        self.assertIn("error", history.unpublished(nested))
        with mock.patch.dict(os.environ, {"PATH": str(plain)}):
            self.assertIn("not installed", self.elsewhere()["error"])
            self.assertEqual(self.trace()["status"], "unavailable")
            self.assertEqual(history.changes(self.root, CONFIG), [])

    def test_detached_head_and_linked_worktree(self):
        self.commit("start")
        self.git("switch", "-qc", "APP-6-mail")
        self.record_commit("APP-6")
        self.git("switch", "-q", "--detach", "main")
        self.assertEqual([task["id"] for task in self.elsewhere()["tasks"]], ["APP-6"])
        linked = self.base / "linked"
        self.git("worktree", "add", "-q", str(linked), "APP-6-mail")
        self.assertEqual(self.elsewhere(root=linked)["tasks"], [])  # Here it is the current work.
        self.record("APP-7", root=linked)
        self.git("add", "-A", root=linked)
        self.git("commit", "-qm", "more", root=linked)
        self.assertEqual({task["id"] for task in self.elsewhere()["tasks"]}, {"APP-6", "APP-7"})

    def test_fetch_time_counts_every_worktree_and_ignores_failed_fetches(self):
        self.commit("start")
        clone = self.base / "clone"
        self.git("clone", "-q", self.root.as_uri(), str(clone))
        self.assertIsNone(self.elsewhere(root=clone)["fetched_at"])
        self.git("fetch", "-q", root=clone)
        shared = clone / ".git/FETCH_HEAD"
        os.utime(shared, (1_700_000_000, 1_700_000_000))
        self.assertEqual(self.elsewhere(root=clone)["fetched_at"], "2023-11-14T22:13:20+00:00")
        linked = self.base / "linked"
        self.git("worktree", "add", "-q", "-b", "other", str(linked), root=clone)
        self.git("fetch", "-q", root=linked)
        for root in (clone, linked):
            self.assertNotIn("2023", self.elsewhere(root=root)["fetched_at"])
        self.git("worktree", "remove", "--force", str(linked), root=clone)
        self.git("remote", "set-url", "origin", (self.base / "missing").as_uri(), root=clone)
        self.git("fetch", "-q", root=clone, check=False)
        self.assertIsNone(self.elsewhere(root=clone)["fetched_at"])

    def test_two_hundred_branches_take_a_handful_of_processes(self):
        stream = []
        for number in range(200):
            record = json.dumps({"id": f"APP-{number}", "summary": "x", "owner": "ada", "status": "todo",
                                 "updated_at": "2026-02-01T10:00:00+00:00"})
            stream.append(f"commit refs/heads/APP-{number}-work\ncommitter A <a@example.invalid> {1_770_000_000 + number} +0000\n"
                          f"data 4\nwork\nM 100644 inline docs/tasks/APP-{number}.json\ndata {len(record)}\n{record}\n")
        self.git("fast-import", "--quiet", data="".join(stream).encode())
        self.commit("start")
        self.git("remote", "add", "origin", "https://example.invalid/shop.git")
        with mock.patch.object(history.subprocess, "run", wraps=subprocess.run) as run:
            begin = time.monotonic()
            data = self.elsewhere(max_refs=200)
            self.assertEqual((len(data["tasks"]), data["omitted"], data["refs_total"]), (10, 190, 201))
            self.assertEqual(data["tasks"][0]["branch"], data["tasks"][0]["id"] + "-work")
            self.assertLessEqual(run.call_count, 6)
            run.reset_mock()
            unpublished = history.unpublished(self.root)
            self.assertEqual((len(unpublished["branches"]), unpublished["omitted"]), (10, 191))
            self.assertLessEqual(run.call_count, 6)
            self.assertLess(time.monotonic() - begin, 5)

    def test_partial_clone_is_read_without_downloading(self):
        self.commit("start")
        self.git("switch", "-qc", "APP-8-map")
        self.record_commit("APP-8")
        self.git("switch", "-q", "main")
        self.git("config", "uploadpack.allowFilter", "true")
        clone = self.base / "partial"
        self.git("clone", "-q", "--filter=blob:none", self.root.as_uri(), str(clone))
        before = self.git("count-objects", "-v", root=clone)
        data = self.elsewhere(root=clone)
        self.assertEqual((data["tasks"], data["unreadable"], data["error"]), ([], 1, None))
        self.assertEqual(self.git("count-objects", "-v", root=clone), before)

    def test_a_partial_clone_says_what_it_could_not_read(self):
        self.commit("start")
        self.git("switch", "-qc", "APP-8-map")
        self.record_commit("APP-8")
        self.git("switch", "-q", "main")
        self.git("config", "uploadpack.allowFilter", "true")
        self.git("config", "uploadpack.allowAnySHA1InWant", "true")
        for kind in ("blob:none", "tree:0"):
            with self.subTest(kind=kind):
                clone = self.base / kind.replace(":", "-")
                self.git("clone", "-q", f"--filter={kind}", self.root.as_uri(), str(clone))
                data = self.elsewhere(root=clone)
                self.assertIn("This is a partial clone", data["partial_view"])
                self.git(*data["fetch_command"].split()[1:], root=clone)
                data = self.elsewhere(root=clone)
                self.assertEqual(([task["id"] for task in data["tasks"]], data["partial_view"]), (["APP-8"], None))


class UnpublishedTests(HistoryFixture):
    def test_without_a_remote_nothing_can_be_published(self):
        self.commit("start")
        self.assertEqual(history.unpublished(self.root), {"remote": False, "branches": [], "omitted": 0, "stashes": 0})

    def test_counts_commits_that_exist_only_here(self):
        first = self.commit("start")
        self.git("remote", "add", "origin", "https://example.invalid/shop.git")
        self.git("update-ref", "refs/remotes/origin/main", first)
        self.git("switch", "-qc", "APP-1/è")
        self.commit("one")
        self.git("switch", "-qc", "side")
        self.commit("two")
        self.git("switch", "-q", "APP-1/è")
        self.commit("three")
        self.git("merge", "-q", "--no-ff", "-m", "Merge side", "side")
        self.write("src/half.txt", "half")
        self.git("stash", "-q", "-u")
        self.write("src/half.txt", "other half")
        self.git("stash", "-q", "-u")
        self.assertEqual(history.unpublished(self.root), {
            "remote": True, "stashes": 2, "omitted": 0,
            "branches": [{"branch": "APP-1/è", "commits": 4}, {"branch": "side", "commits": 2}]})
        limited = history.unpublished(self.root, limit=1)
        self.assertEqual((len(limited["branches"]), limited["omitted"]), (1, 1))

    def test_commits_of_a_detached_checkout_are_named(self):
        first = self.commit("start")
        self.git("remote", "add", "origin", "https://example.invalid/shop.git")
        self.git("update-ref", "refs/remotes/origin/main", first)
        self.git("switch", "-q", "--detach")
        self.assertEqual(history.unpublished(self.root)["branches"], [])
        self.commit("one")
        tip = self.commit("two")

        def named(commit, count):
            return {"branch": f"(no branch) {commit[:12]}", "commits": count}

        self.assertEqual(history.unpublished(self.root)["branches"], [named(tip, 2)])
        # Also seen from another checkout, and only as long as no branch has them.
        linked = self.base / "linked"
        self.git("worktree", "add", "-q", "--detach", str(linked), tip)
        self.git("switch", "-q", "main")
        self.assertEqual(history.unpublished(self.root)["branches"], [named(tip, 2)])
        self.git("branch", "kept", tip)
        self.assertEqual(history.unpublished(self.root)["branches"], [{"branch": "kept", "commits": 2}])
        self.git("commit", "-q", "--allow-empty", "-m", "three", root=linked)
        tip = self.git("rev-parse", "HEAD", root=linked)
        self.assertEqual(history.unpublished(self.root)["branches"], [named(tip, 1), {"branch": "kept", "commits": 2}])
        limited = history.unpublished(self.root, limit=1)
        self.assertEqual((limited["branches"], limited["omitted"]), ([named(tip, 1)], 1))

    def test_branches_deleted_on_the_remote_are_listed_apart(self):
        self.commit("start")
        remote = self.base / "remote.git"
        self.git("clone", "-q", "--bare", self.root.as_uri(), str(remote))
        self.git("remote", "add", "origin", remote.as_uri())
        self.git("fetch", "-q", "origin")
        for name in ("merged", "in-use"):
            self.git("switch", "-qc", name, "main")
            self.commit(name)
            self.git("push", "-q", "-u", "origin", name)
        self.git("switch", "-qc", "next-step", "origin/merged")
        self.commit("never pushed")
        self.git("switch", "-q", "in-use")
        self.assertEqual([item["branch"] for item in history.unpublished(self.root)["branches"]], ["next-step"])
        self.git("push", "-q", "origin", ":merged", ":in-use")
        # A branch that started from the deleted one was never on the remote, and work can go on in one that is checked out.
        self.assertEqual(history.unpublished(self.root), {"remote": True, "stashes": 0, "omitted": 0, "gone": ["merged"], "branches": [
            {"branch": "next-step", "commits": 2}, {"branch": "in-use", "commits": 1}]})

    def test_no_commits_yet(self):
        self.git("remote", "add", "origin", "https://example.invalid/shop.git")
        self.assertEqual(history.unpublished(self.root), {"remote": True, "branches": [], "omitted": 0, "stashes": 0})


class TraceTests(HistoryFixture):
    def test_starts_after_the_setup_lands(self):
        data = self.trace(status="unavailable")
        self.assertIn("no commits", data["message"])
        self.commit("before tracking")
        self.assertIn("commit the project setup", self.trace(status="not_started")["message"])
        start = self.setup_commit()
        data = self.trace(status="ok")
        self.assertEqual((data["range"], data["counts"]["units"]), ({"since": start, "head": start, "proposal": False}, 0))
        self.assertEqual(data["mode"], "required")
        self.assertIn("Uncommitted", data["not_covered"])
        last = self.commit("wip")
        data = self.trace(status="unlinked")
        problem, = data["problems"]
        self.assertEqual({key: problem[key] for key in ("commit", "author", "subject", "kind")},
                         {"commit": last, "author": "Ada Rossi", "subject": "wip", "kind": "unlinked"})
        self.assertEqual(datetime.fromisoformat(problem["date"].replace("Z", "+00:00")).year, 2026)
        self.assertNotIn("example.invalid", json.dumps(data))
        # Changing or deleting the module later does not move the start.
        self.commit("APP-1 update", history.MARKER, "# newer\n")
        self.assertEqual(self.trace()["range"]["since"], start)

    def test_setup_that_arrives_by_merge_or_squash_is_the_start(self):
        self.commit("before")
        self.git("switch", "-qc", "adopt")
        self.setup_commit()
        self.commit("adjust setup")
        self.git("switch", "-q", "main")
        self.commit("still before")
        self.git("merge", "-q", "--no-ff", "-m", "Merge the setup", "adopt")
        start = self.git("rev-parse", "HEAD")
        self.commit("after")
        data = self.trace()
        self.assertEqual((data["range"]["since"], data["counts"]["units"]), (start, 1))
        self.git("reset", "-q", "--hard", "HEAD~2")
        self.git("merge", "-q", "--squash", "adopt")
        self.git("commit", "-qm", "Setup, squashed")
        self.assertEqual((self.trace(status="ok")["range"]["since"]), self.git("rev-parse", "HEAD"))

    def pulled_copy(self, clone):
        """A colleague commits in an older copy and runs git pull."""
        self.write("footer.txt", "x", clone)
        self.git("add", "-A", root=clone)
        self.git("commit", "-qm", "Fix footer\n\nTask: APP-2", root=clone)
        self.git("pull", "-q", "--no-rebase", "--no-edit", root=clone)
        self.assertRegex(self.git("log", "-1", "--format=%s", root=clone), "^Merge branch 'main' of ")

    def test_a_pull_on_the_main_branch_hides_no_change(self):
        self.commit("before")
        old, new = self.base / "old", self.base / "new"
        self.git("clone", "-q", self.root.as_uri(), str(old))
        start = self.setup_commit()
        self.git("clone", "-q", self.root.as_uri(), str(new))
        silent = self.commit("silent")
        for clone in (new, old):  # The setup itself can also arrive with the pull.
            with self.subTest(clone=clone.name):
                self.pulled_copy(clone)
                data = self.trace(status="unlinked", root=clone)
                self.assertEqual((data["range"]["since"], data["counts"]["units"], data["counts"]["task"]), (start, 2, 1))
                self.assertEqual([item["commit"] for item in data["problems"]], [silent])
                self.assertEqual([item["subject"] for item in history.changes(clone, CONFIG)],
                                 ["Fix footer", "silent", "Add project framework", "before"])
                self.assertEqual([item["subject"] for item in history.changes(clone, CONFIG, limit=1)], ["Fix footer"])

    def test_a_merge_into_an_old_copy_of_main_hides_no_change(self):
        old = self.commit("before")
        start = self.setup_commit()
        silent = self.commit("silent")
        for copy in (start, old):
            with self.subTest(copy=copy):
                self.git("switch", "-qC", "feature", copy)
                self.commit("APP-3 work")
                self.git("merge", "-q", "--no-ff", "-m", "Merge branch 'main' into feature", "main")
                self.git("switch", "-qC", "landed", copy)
                self.git("merge", "-q", "--no-ff", "-m", "Merge branch 'feature'", "feature")
                data = self.trace(status="unlinked")
                self.assertEqual((data["range"]["since"], data["counts"]["units"]), (start, 2))
                self.assertEqual([item["commit"] for item in data["problems"]], [silent])
        # The host merges into the current main branch, so here "main" was the one of a fork: part of its request.
        self.git("switch", "-qC", "landed", start)
        self.git("merge", "-q", "--no-ff", "-m", "Merge pull request #5 from bo/main", "feature")
        data = self.trace(status="ok")
        self.assertEqual((data["range"]["since"], data["counts"]["units"]), (start, 1))

    def test_which_merges_continue_the_main_line(self):
        self.setup_commit()
        self.git("switch", "-qc", "feature")
        self.commit("work")
        self.git("switch", "-q", "main")
        self.commit("direct")
        develop = self.config(default_branch="develop")
        for value, message, continues in [
            (CONFIG, "Merge branch 'main' into feature", True),
            (CONFIG, "Merge branch 'main' of https://github.com/acme/shop into feature", True),
            (CONFIG, "Merge remote-tracking branch 'origin/main'", True),
            (CONFIG, "Merge remote-tracking branch 'origin/main' into feature\n\nTask: APP-1", True),
            (CONFIG, "Merged main into feature", True),  # Bitbucket
            (CONFIG, "Merge origin/main\n\nTask: APP-1", True),  # Written by hand.
            (CONFIG, "Merge main into feature", True),
            (CONFIG, "Merge main menu", False),
            (develop, "Merge branch 'develop'", True),
            (develop, "Merge branch 'main' into feature", False),
            (CONFIG, "Merge branch 'topic/main' into feature", False),
            (CONFIG, "Merge remote-tracking branch 'origin/topic/main'", False),
            (CONFIG, "Merge branch 'maintenance'", False),
            # A request from the main branch of a fork.
            (CONFIG, "Merge branch 'main' into 'main'\n\nAdd login\n\nSee merge request acme/shop!12", False),
        ]:
            with self.subTest(message=message):
                self.git("switch", "-qC", "landed", "feature")
                self.git("merge", "-q", "--no-ff", "-m", message, "main")
                subject = message.split("\n")[0]
                self.assertEqual([item["subject"] for item in history.changes(self.root, value, limit=2)],
                                 ["direct", "work"] if continues else [subject, "work"])
        self.assertEqual(history.changes(self.root, CONFIG, limit=1)[0]["id"], "12")

    def test_a_reason_in_the_merge_of_another_repository_covers_what_it_brings(self):
        shop = self.config(integrations={**CONFIG["integrations"], "repository_url": "https://github.com/acme/shop"})
        start = self.setup_commit()
        self.git("switch", "-qc", "theirs")
        silent = self.commit("one")
        self.git("switch", "-qc", "copy")
        self.commit("two")
        self.git("switch", "-q", "theirs")
        self.commit("three")
        self.git("merge", "-q", "--no-ff", "-m", "Merge branch 'main' of https://github.com/up/shop", "copy")
        reason = "\n\nTask: none (sync 4.2)"
        for subject, foreign in [("Merge remote-tracking branch 'upstream/main'", True),
                                 ("Merge branch 'main' of https://github.com/up/shop", True),
                                 ("Merge remote-tracking branch 'origin/main'", False),
                                 ("Merge branch 'main' of github.com:acme/shop", False)]:
            with self.subTest(subject=subject):
                self.git("switch", "-qC", "main", start)
                self.git("merge", "-q", "--no-ff", "-m", subject + reason, "theirs")
                data = self.trace(shop)
                if foreign:
                    self.assertEqual((data["status"], data["counts"]["units"], data["counts"]["exempt"]), ("ok", 1, 1))
                    # Without a reason nothing is hidden; it can also be given later.
                    self.git("commit", "-q", "--amend", "-m", subject)
                    self.assertEqual(self.trace(shop)["counts"]["unlinked"], 3)
                    entry = {"commit": self.git("rev-parse", "HEAD"), "reason": "sync 4.2"}
                    late = {**shop, "tracking": {**shop["tracking"], "explained": [entry]}}
                    self.assertEqual(self.trace(late, "ok")["counts"]["exempt"], 1)
                else:
                    self.assertIn(silent, [item["commit"] for item in data["problems"]])

    def test_a_task_does_not_turn_the_own_main_into_another_repository(self):
        self.setup_commit()
        self.git("switch", "-qc", "APP-12-login")
        self.commit("Login\n\nTask: APP-12")
        self.git("switch", "-q", "main")
        silent = self.commit("Silent price change")
        self.git("switch", "-q", "APP-12-login")
        # The team repository is called upstream where origin is a fork; an old address remains after a move.
        for message in ("Merge remote-tracking branch 'upstream/main' into APP-12-login",
                        "Merge remote-tracking branch 'upstream/main' into APP-12-login\n\nTask: APP-12",
                        "Merge branch 'main' of github.com:luca/shop into APP-12-login"):
            with self.subTest(message=message):
                self.git("merge", "-q", "--no-ff", "-m", message, "main")
                shop = self.config(integrations={**CONFIG["integrations"], "repository_url": "https://github.com/acme/shop"})
                self.assertEqual([item["commit"] for item in self.trace(shop, "unlinked")["problems"]], [silent])
                self.git("reset", "-q", "--hard", "HEAD~1")

    def test_a_sync_is_judged_by_its_own_message_and_shows_what_it_changed_in_ci(self):
        shop = self.config(tracker="github", integrations={**CONFIG["integrations"], "jira_project_key": "", "jira_url": "",
                                                           "repository_url": "https://github.com/acme/shop"})
        start = self.setup_commit()
        self.git("switch", "-qc", "theirs")
        self.write(".github/workflows/ci.yml", "run: make\n")
        self.commit("Rework CI")
        self.git("switch", "-qc", "copy", start)
        self.commit("Fix crash (closes #341)")
        self.git("merge", "-q", "--no-ff", "-m", "Merge branch 'main' of https://github.com/up/shop", "theirs")
        for subject in ("Merge remote-tracking branch 'upstream/main'", "Merge tag 'v4.2'"):
            with self.subTest(subject=subject):
                self.git("switch", "-qC", "main", start)
                self.git("merge", "-q", "--no-ff", "-m", subject + "\n\nTask: none (sync 4.2)", "copy")
                data = self.trace(shop, "ok")
                self.assertEqual((data["counts"]["units"], data["counts"]["exempt"]), (1, 1))
                self.assertEqual(data["guard_changed"], [".github/workflows/ci.yml"])
                self.assertIsNone(history.changes(self.root, shop, limit=1)[0]["url"])

    def test_a_hand_merge_is_not_credited_with_what_a_colleague_landed(self):
        old = self.setup_commit()
        self.git("switch", "-qc", "feature")
        self.commit("silent work")
        self.git("switch", "-q", "main")
        self.record_commit("APP-9", "Login\n\nTask: APP-9")
        self.git("switch", "-q", "feature")
        self.git("merge", "-q", "--no-ff", "-m", "Merge branch 'main' into feature", "main")
        for extra in (False, True):
            with self.subTest(extra=extra):
                self.git("switch", "-qC", "landed", old)
                if extra:
                    self.commit("Own fix\n\nTask: none (typo)")
                self.git("merge", "-q", "--no-ff", "-m", "Merge branch 'feature'", "feature")
                counts = self.trace(status="unlinked")["counts"]
                self.assertEqual((counts["task"], counts["unlinked"], counts["exempt"]), (1, 1, int(extra)))

    def test_closing_a_record_does_not_hide_the_reason_of_the_change(self):
        self.setup_commit()
        self.record_commit("APP-1", "Login\n\nTask: APP-1", status="review")
        for message, kind in (("Fix wording\n\nTask: none (asked by Marta)", "exempt"), ("Fix wording", "task")):
            with self.subTest(message=message):
                self.write("README.md", message)
                self.record_commit("APP-1", message, status="done", updated="2026-02-02T10:00:00+00:00")
                item = history.changes(self.root, CONFIG)[0]
                self.assertEqual((item["kind"], item["reason"]), (kind, "asked by Marta" if kind == "exempt" else item["reason"]))
                self.git("reset", "-q", "--hard", "HEAD~1")

    def test_the_id_of_the_tracker_replaces_the_local_one(self):
        self.setup_commit()
        for message, task in (("Invoices\n\n* Start\n\nTask: LOCAL-invoices\n\n* Finish\n\nTask: APP-21", "APP-21"),
                              ("Invoices\n\nTask: LOCAL-invoices", "LOCAL-invoices")):
            self.commit(message)
            self.assertEqual(history.changes(self.root, CONFIG)[0]["id"], task)

    def test_configured_start(self):
        self.setup_commit()
        old = self.commit("old habit")
        self.commit("wip")
        self.assertEqual(self.trace(self.tracking(since=old))["counts"]["unlinked"], 1)
        self.assertEqual(self.trace(self.tracking(since=old[:9]))["range"]["since"], old)
        self.git("switch", "-q", "--orphan", "elsewhere")
        foreign = self.commit("foreign", "one.txt")
        self.git("switch", "-q", "main")
        for since in (foreign, "0" * 40, "main"):
            self.assertIn("tracking.since", self.trace(self.tracking(since=since), "unavailable")["message"])

    def test_messages_that_name_a_task(self):
        self.setup_commit()
        github = self.config(tracker="github")
        extra = self.config(map_links=[{"title": "Ads", "url": "https://acme.atlassian.net", "project_key": "ADS"}])
        cases = [
            (CONFIG, "Login\n\nTask: APP-12\nCo-authored-by: X <x@example.invalid>", "APP-12"),
            (CONFIG, "Login\n\ntask: app-12 (second part)", "APP-12"),
            (CONFIG, "Login\n\nTask: LOCAL-cleanup", "LOCAL-cleanup"),
            (CONFIG, "Login\n\nTask: OPS-3, OPS-4", "OPS-3"),
            (CONFIG, "[APP-12] Login", "APP-12"),
            (CONFIG, "Merge branch 'feature/APP-12-login'", "APP-12"),
            (CONFIG, "Login, see GH-7", "GH-7"),
            (extra, "ADS-4 banner", "ADS-4"),
            (github, "Login\n\nTask: #12", "GH-12"),
            (github, "Login\n\nTask: 12", "GH-12"),
            (github, "Fix #7 crash (#12)", "GH-7"),
            (github, "Login\n\nCloses #12.", "GH-12"),
        ]
        for value, message, task in cases:
            with self.subTest(message=message):
                self.commit(message)
                newest = history.changes(self.root, value, limit=1)[0]
                self.assertEqual((newest["kind"], newest["id"]), ("task", task))
                self.assertEqual(self.last(value), {"task": 1})

    def test_message_written_with_windows_line_ends(self):
        self.setup_commit()
        self.git("commit", "-q", "--allow-empty", "--cleanup=verbatim", "-m",
                 "Login\r\n\r\nTask: OPS-7\r\nReviewed-by: Bo\r\n")
        self.assertEqual(self.kinds(), {"task": 1})

    def test_messages_that_name_nothing(self):
        self.setup_commit()
        github = self.config(tracker="github")
        for value, message in [
            (CONFIG, "Use UTF-8 and SHA-256, fix GHSA-1234-abcd and CVE-2026-1"),
            (CONFIG, "MYAPP-12 and APP-12b are something else, as is ADS-4"),
            (CONFIG, "Fix list item #12"),
            (CONFIG, "Login\n\nTask: ID"),
            (CONFIG, "Login\n\nTask: TBD"),
            (CONFIG, "Login\n\nTask: rework the login page"),
            (CONFIG, "Login\n\nTask:"),
            (CONFIG, "Handle rows\n\n(#12) is only mentioned"),
            (github, "Color #336699 and other/repository#12"),
            (github, "Bump lib\n\nSee [#123](https://example.invalid/pull/123)"),
            (github, "Follow-up to PR #12"),
            (self.config(provider="gitlab"), "Fix an issue of the host (#12)"),
        ]:
            with self.subTest(message=message):
                self.commit(message)
                self.assertEqual(self.last(value), {"unlinked": 1})

    def test_a_named_record_that_exists_is_a_task(self):
        self.setup_commit()
        self.record_commit("cleanup", "Plan")
        self.commit("Remove leftovers\n\nTask: cleanup")
        self.assertEqual(self.kinds(), {"task": 2})  # The first one changes the record itself.
        self.assertEqual([item["id"] for item in history.changes(self.root, CONFIG, 2)], ["cleanup", "cleanup"])

    def test_only_readable_checkpoints_give_a_change_its_reason(self):
        start = self.setup_commit()
        self.commit("Plan", "docs/tasks/notes.json", "{}")
        self.commit("Follow up\n\nTask: notes")
        self.record_commit("cleanup", "Working record")
        self.commit("Broken edit", "docs/tasks/cleanup.json", "{broken")
        self.record_commit("draft", "Invalid status", status="unknown")
        self.record_commit("review", "Invalid revision", revision={"git_head": 23})
        self.record_commit("other", "Mismatched ID", id="unrelated")
        self.assertEqual(self.kinds(), {"task": 1, "unlinked": 6})
        self.assertEqual(self.kinds(base=start, head="HEAD~5"), {"unlinked": 1})
        self.assertEqual([item["id"] for item in history.changes(self.root, CONFIG, 7)],
                         [None, None, None, None, "cleanup", None, None])
        report = history.report(self.root, CONFIG, {}, [])
        self.assertIn("| Plan | Not recorded |", report)
        self.assertIn("| Working record | cleanup |", report)

    def test_pull_requests_of_each_host(self):
        self.setup_commit()
        for provider, message in [
            ("github", "Add login (#12)"),
            ("github", "Merge pull request #12 from acme/login\n\nAdd login"),
            ("gitlab", "Merge branch 'login' into 'main'\n\nAdd login\n\nSee merge request acme/web/shop!12"),
            ("bitbucket", "Merged in login (pull request #12)\n\nAdd login"),
        ]:
            with self.subTest(message=message):
                value = self.config(provider=provider)
                self.commit(message)
                self.assertEqual(self.last(value), {"pull_request": 1})
                strict = {**value, "tracking": {"accept_pull_requests": False}}
                self.assertEqual(self.last(strict), {"unlinked": 1})
                self.assertIn("also asks for a task", self.trace(strict)["problems"][0]["reason"])

    def test_pull_request_number_is_not_an_issue(self):
        self.setup_commit()
        value = self.config(tracker="github")
        self.commit("Add login (#12)\n\n* Add form (#9)\n\n* Fix tests")
        self.commit("Merge pull request #13 from acme/login\n\nAdd login")
        self.assertEqual(self.kinds(value), {"pull_request": 2})

    def test_squash_with_the_default_message_of_several_commits(self):
        self.setup_commit()
        # GitHub joins the messages: the trailer is no longer at the end, where Git looks for trailers.
        self.commit("Add login (#12)\n\n* Add form\n\nTask: APP-12\n\n* Fix tests\n\n---------\n\n"
                    "Co-authored-by: Bo <bo@example.invalid>")
        self.commit("Fix typo (#13)\n\n* Fix typo\n\n* Task: none (typo in a label)")
        data = self.trace(status="ok")
        self.assertEqual(self.kinds(), {"task": 1, "exempt": 1})
        self.assertEqual([item["reason"] for item in data["exemptions"]], ["typo in a label"])
        # The stated reason counts, and the request stays reachable.
        newest = history.changes(self.root, CONFIG, 1)[0]
        self.assertEqual((newest["kind"], newest["url"]), ("exempt", "https://github.com/acme/shop/pull/13"))

    def test_a_merge_is_one_unit_with_everything_it_brings(self):
        self.setup_commit()
        self.git("switch", "-qc", "feature")
        self.commit("first step")
        self.commit("second step, APP-3")
        self.git("switch", "-q", "main")
        self.commit("direct change")
        self.git("merge", "-q", "--no-ff", "-m", "Merge feature", "feature")
        data = self.trace(status="unlinked")
        self.assertEqual((data["counts"]["units"], data["counts"]["task"]), (2, 1))
        self.assertEqual([item["subject"] for item in data["problems"]], ["direct change"])
        # The same work without any reference is one unexplained unit, not three.
        self.git("switch", "-qc", "silent")
        self.commit("quiet one")
        self.commit("quiet two")
        self.git("switch", "-q", "main")
        self.git("merge", "-q", "--no-ff", "-m", "Merge silent", "silent")
        self.assertEqual([item["subject"] for item in self.trace()["problems"]], ["Merge silent", "direct change"])

    def test_work_merged_from_the_target_does_not_explain_a_branch(self):
        self.setup_commit()
        self.git("switch", "-qc", "feature")
        self.commit("feature work")
        self.git("switch", "-q", "main")
        self.commit("APP-1 on main")
        self.git("switch", "-q", "feature")
        self.git("merge", "-q", "--no-ff", "-m", "Update from target", "main")
        self.assertEqual(self.kinds(base="main"), {"unlinked": 1})
        self.git("switch", "-q", "main")
        self.git("merge", "-q", "--no-ff", "-m", "Merge work", "feature")
        self.assertEqual(self.kinds(), {"task": 1, "unlinked": 1})

    def test_rebased_commits_are_judged_one_by_one(self):
        self.setup_commit()
        self.git("switch", "-qc", "feature")
        self.commit("APP-5 first")
        self.commit("second")
        self.git("switch", "-q", "main")
        self.commit("APP-6 meanwhile")
        self.git("rebase", "-q", "main", "feature")
        self.git("switch", "-q", "main")
        self.git("merge", "-q", "--ff-only", "feature")
        self.assertEqual(self.kinds(), {"task": 2, "unlinked": 1})

    def test_a_revert_did_not_land_through_the_request_it_quotes(self):
        self.setup_commit()
        value = self.config(tracker="github")
        self.commit("Add login (#12)")
        self.git("revert", "--no-edit", "HEAD")
        self.assertEqual(self.git("log", "-1", "--format=%s"), 'Revert "Add login (#12)"')
        self.assertEqual(self.kinds(), {"pull_request": 1, "unlinked": 1})
        self.assertEqual(self.kinds(value), {"pull_request": 1, "unlinked": 1})
        self.commit('Revert "Add login (#12)" (#15)')
        self.assertEqual(history.changes(self.root, value, 1)[0]["id"], "15")
        # A quoted task is still the task that the revert is about.
        self.commit("APP-7 search")
        self.git("revert", "--no-edit", "HEAD")
        self.assertEqual(history.changes(self.root, CONFIG, 1)[0]["id"], "APP-7")

    def test_explicit_exemptions_need_a_reason(self):
        self.setup_commit()
        self.commit("Fix typo\n\nTask: none (typo in the footer)")
        self.commit("Bump\n\nTask: None - weekly refresh")
        for text in ("Task: none", "Task: none ()", "Task: none (reason)", "Task: none (<reason>)", "Task: none (...)"):
            self.commit("Quiet\n\n" + text)
        data = self.trace(status="unlinked")
        self.assertEqual((data["counts"]["exempt"], data["counts"]["unlinked"]), (2, 5))
        self.assertEqual([item["reason"] for item in data["exemptions"]], ["weekly refresh", "typo in the footer"])
        self.assertTrue(all("does not say why" in item["reason"] for item in data["problems"]))

    def test_explained_commits(self):
        self.setup_commit()
        first, second = self.commit("wip"), self.commit("hotfix")
        value = self.tracking(explained=[{"commit": first, "reason": "Import of the old site"},
                                         {"commit": second[:7].upper(), "reason": "Outage of 3 May"}])
        data = self.trace(value, "ok")
        self.assertEqual({item["commit"]: item["reason"] for item in data["exemptions"]},
                         {first: "Import of the old site", second: "Outage of 3 May"})
        for entry in ({"commit": second[:6], "reason": "too short"}, {"commit": second, "reason": " "},
                      {"commit": second}, {"commit": None, "reason": "x"}, "text", {"commit": "", "reason": "all"}):
            self.assertEqual(self.trace(self.tracking(explained=[entry]))["counts"]["unlinked"], 2)
        # An abbreviation that fits two changes explains neither.
        units = [{"commit": "abcdef12", "exempt": None}, {"commit": "abcdef13", "exempt": None}]
        history.explain(units, history.Rules(self.tracking(explained=[{"commit": "abcdef1", "reason": "x"}])))
        self.assertEqual([unit["exempt"] for unit in units], [None, None])

    def test_removing_an_open_task_record_is_a_problem_of_its_own(self):
        self.setup_commit()
        for task, state in (("APP-1", "in_progress"), ("APP-2", "done"), ("APP-3", "blocked")):
            self.record_commit(task, status=state)
        (self.root / "docs/tasks/APP-1.json").unlink()
        (self.root / "docs/tasks/APP-2.json").unlink()
        removal = self.commit("APP-9 clean up")
        data = self.trace(status="unlinked")
        self.assertEqual((data["counts"]["unlinked"], data["counts"]["open_checkpoints_removed"]), (0, 1))
        problem, = data["problems"]
        self.assertEqual((problem["kind"], problem["commit"]), ("open_checkpoint_removed", removal))
        self.assertIn("APP-1", problem["reason"])
        self.assertIn("in_progress", problem["reason"])
        # Restored later, or explained: nothing is lost.
        explained = self.tracking(explained=[{"commit": removal, "reason": "APP-1 was a duplicate"}])
        data = self.trace(explained, "ok")
        self.assertEqual([item["reason"] for item in data["exemptions"]], ["APP-1 was a duplicate"])
        self.record_commit("APP-1")
        self.trace(status="ok")
        (self.root / "docs/tasks/APP-3.json").unlink()
        self.commit("Drop\n\nTask: none (APP-3 abandoned)")
        self.assertEqual(self.trace(status="ok")["counts"]["exempt"], 1)

    def test_removal_inside_a_merge_and_unreadable_record(self):
        self.setup_commit()
        self.record_commit("APP-1")
        self.commit("APP-2 record", "docs/tasks/APP-2.json", "{broken")
        self.git("switch", "-qc", "feature")
        self.git("rm", "-q", "docs/tasks/APP-1.json", "docs/tasks/APP-2.json")
        self.git("commit", "-qm", "clean")
        self.git("switch", "-q", "main")
        self.git("merge", "-q", "--no-ff", "-m", "Merge pull request #4 from acme/feature", "feature")
        data = self.trace(status="unlinked")
        self.assertEqual((data["counts"]["pull_request"], data["counts"]["open_checkpoints_removed"]), (1, 2))
        self.assertIn("unreadable", " ".join(item["reason"] for item in data["problems"]))

    def test_a_record_that_gets_its_tracker_id_is_not_lost(self):
        self.setup_commit()
        self.record_commit("LOCAL-login", summary="Login")
        for summary, lost in (("Login", 0), ("Something else", 1), ("", 1)):
            with self.subTest(summary=summary):
                self.git("switch", "-qC", "rename", "main")
                self.git("rm", "-q", "docs/tasks/LOCAL-login.json")
                self.record_commit("APP-12", "Use the tracker ID\n\nTask: APP-12", summary=summary)
                proposal = self.trace(base="main")
                for data in (proposal, self.trace()):  # As a proposal, and once it landed.
                    self.assertEqual((data["status"], data["counts"]["open_checkpoints_removed"]), ("unlinked" if lost else "ok", lost))
        # A task line cannot help here, so the advice is another one.
        self.assertIn("Restore the record", proposal["message"])
        self.assertIn("`Task: none (", proposal["message"])
        self.assertNotIn("`Task: ID`", proposal["message"])

    def test_only_a_valid_replacement_can_account_for_a_removed_checkpoint(self):
        self.setup_commit()
        self.record_commit("LOCAL-login", summary="Login")
        self.record("APP-12", summary="Login")
        record = (self.root / "docs/tasks/APP-12.json").read_text()
        (self.root / "docs/tasks/APP-12.json").unlink()
        for path, text in (("APP-12.txt", record), ("saved/APP-12.json", record),
                           ("APP-12.json", '{"summary":"Login"}'), ("APP-13.json", record)):
            with self.subTest(path=path):
                self.git("switch", "-qC", "rename", "main")
                self.git("rm", "-q", "docs/tasks/LOCAL-login.json")
                self.commit("Tidy\n\nTask: APP-9", "docs/tasks/" + path, text)
                for data in (self.trace(base="main"), self.trace()):
                    self.assertEqual(data["counts"]["open_checkpoints_removed"], 1)

    def test_one_new_record_cannot_replace_two_with_the_same_summary(self):
        self.setup_commit()
        self.record_commit("LOCAL-login", summary="Login")
        self.record_commit("LOCAL-signin", summary="Login")
        self.git("rm", "-q", "docs/tasks/LOCAL-login.json", "docs/tasks/LOCAL-signin.json")
        self.record_commit("APP-12", summary="Login")
        self.assertGreaterEqual(self.trace()["counts"]["open_checkpoints_removed"], 1)

    def test_a_broken_restoration_does_not_hide_a_lost_record(self):
        self.setup_commit()
        self.record_commit("APP-1")
        self.git("rm", "-q", "docs/tasks/APP-1.json")
        self.commit("APP-9 cleanup")
        self.commit("APP-9 incomplete restore", "docs/tasks/APP-1.json", "{}")
        self.assertEqual(self.trace()["counts"]["open_checkpoints_removed"], 1)
        self.record_commit("APP-1")
        self.trace(status="ok")

    def test_replacing_a_checkpoint_with_a_link_removes_it(self):
        self.setup_commit()
        self.record_commit("APP-1")
        # Set the Git mode directly so the test also works where symbolic links cannot be created.
        path = "docs/tasks/APP-1.json"
        blob = self.git("hash-object", "-w", "--stdin", data=b"other.json")
        self.git("update-index", "--cacheinfo", f"120000,{blob},{path}")
        self.git("commit", "-qm", "Replace the file")
        self.assertEqual(self.kinds(), {"task": 1, "unlinked": 1, "open_checkpoints_removed": 1})

    def test_a_reason_about_something_else_does_not_cover_a_removed_record(self):
        self.setup_commit()
        self.record_commit("APP-5")
        self.record_commit("APP-50")

        def land(*messages, squash=False):
            """A branch that removes the record of APP-5, judged as a proposal, as a merge and as one squashed commit."""
            self.git("switch", "-qC", "feature", "main")
            self.git("rm", "-q", "docs/tasks/APP-5.json")
            self.git("commit", "-qm", "Clean up")
            for message in messages:
                self.commit(message)
            results = [self.trace(base="main")]
            for options in (["-m", "Merge it"], ["--squash"]):
                self.git("switch", "-qC", "landed", "main")
                self.git("merge", "-q", *(["--no-ff"] if "-m" in options else []), *options, "feature")
                if "-m" not in options:
                    self.git("commit", "-qm", "Squashed\n\n* " + "\n\n* ".join(messages))
                results.append(self.trace())
            return results

        typo, feature = "Fix typo\n\nTask: none (typo)", "Feature\n\nTask: APP-9"
        for messages in ((typo,), (typo, feature), ("Tidy\n\nTask: none (APP-50 is old)",)):
            for data in land(*messages):
                self.assertEqual((data["status"], data["counts"]["open_checkpoints_removed"]), ("unlinked", 1), messages)
                self.assertIn("APP-5,", data["problems"][0]["reason"])
        for messages in (("Drop it\n\nTask: none (app-5 abandoned)",), (typo, feature, "Drop it\n\nTask: none (app-5 abandoned)")):
            for data in land(*messages):
                self.assertEqual(data["status"], "ok", messages)
                self.assertIn("app-5 abandoned", data["exemptions"][0]["reason"])

    def test_reports_changes_to_the_check_itself(self):
        self.setup_commit()
        self.commit("APP-1 name", ".project/config.json", json.dumps(self.config(name="Other")))
        self.assertEqual(self.trace()["guard_changed"], [])
        self.commit("APP-1 relax", ".project/config.json", json.dumps(self.tracking(mode="report")))
        self.commit("APP-1 restore", ".project/config.json", json.dumps(CONFIG))
        self.commit("APP-1 checks", ".github/workflows/ci.yml", "on: push")
        self.commit("APP-1 other host", ".gitlab-ci.yml", "x")
        self.commit("APP-1 module", history.MARKER, "# changed")
        self.commit("APP-1 script", "scripts/project.py", "# changed")
        self.assertEqual(self.trace(status="ok")["guard_changed"],
                         ["scripts/project.py", history.MARKER, ".github/workflows/ci.yml", "tracking settings"])

    def test_names_the_last_change_to_the_check(self):
        self.setup_commit()
        self.commit("APP-1 relax", ".project/config.json", json.dumps(self.tracking(mode="report")))
        last = self.commit("APP-1 restore", ".project/config.json", json.dumps(CONFIG))
        self.commit("APP-1 name", ".project/config.json", json.dumps(self.config(name="Other")))
        self.assertIn(f"for a person to review: tracking settings (last in {last[:12]}, 2026-01-01).", history.render_trace(self.trace()))
        self.git("switch", "-q", "--detach", "HEAD~1")
        self.assertIn("for a person to review: tracking settings.", history.render_trace(self.trace(base="HEAD~1")))

    def test_a_missing_jira_key_is_named_where_it_matters(self):
        value = self.config(integrations={"repository_url": "https://github.com/acme/shop"})
        self.setup_commit(value)
        self.commit("APP-12: add login")
        words = "project.py link --jira-project-key KEY --apply"
        self.assertIn(words, self.trace(value, "unlinked")["message"])
        for other in (CONFIG, {**value, "tracker": "github"},
                      {**value, "map_links": [{"title": "Shop", "url": "https://acme.atlassian.net", "project_key": "OPS"}]}):
            self.assertNotIn(words, self.trace(other)["message"])
        self.commit("Login\n\nTask: APP-12")
        self.assertNotIn(words, self.trace({**value, "tracking": {"since": self.git("rev-parse", "HEAD~1")}}, "ok")["message"])

    def test_other_repositories_of_a_workspace_are_named_as_not_covered(self):
        self.setup_commit()
        self.assertEqual(self.trace()["not_covered"], history.NOT_COVERED)
        workspace = self.config(repositories=[{"name": name} for name in ("api", "web")])
        self.assertIn("The other repositories of this project are not checked here: api, web.", history.render_trace(self.trace(workspace)))
        workspace = self.config(repositories=[{"name": f"part-{number}"} for number in range(12)])
        self.assertIn("part-9 and 2 more.", self.trace(workspace)["not_covered"])

    def test_changed_check_commands_are_named(self):
        checked = {**CONFIG, "commands": [["npm", "test"], ["npm", "run", "lint"]],
                   "repositories": [{"name": "api", "commands": [["make"]]}, {"name": "web"}]}
        self.setup_commit(checked)
        for title, value, expected in (
                ("purpose", {**checked, "purpose": "Sell more"}, []),
                ("repository", {**checked, "repositories": [*checked["repositories"], {"name": "ads", "commands": []}]}, []),
                ("fewer", {**checked, "commands": [["npm", "test"]]}, ["check commands"]),
                ("component", {**checked, "repositories": [{"name": "api", "commands": []}, "odd"]}, ["check commands"])):
            with self.subTest(title):
                self.git("switch", "-qC", "proposal", "main")
                self.commit("APP-1 " + title, ".project/config.json", json.dumps(value))
                self.assertEqual(self.trace(value, "ok", base="main")["guard_changed"], expected)

    def test_subjects_are_data(self):
        self.setup_commit()
        self.git("-c", "user.name=ada@example.invalid", "commit", "-q", "--allow-empty", "--cleanup=verbatim",
                 "-m", "bad \x1b[31mred\x07 \u202etext " + "y" * 300)
        self.git("commit", "-q", "--allow-empty", "--allow-empty-message", "-m", "")
        data = self.trace(status="unlinked")
        empty, long = data["problems"]
        self.assertEqual((empty["subject"], long["author"]), ("(no message)", "ada"))
        self.assertTrue(long["subject"].startswith("bad [31mred text yyy"))
        self.assertEqual(len(long["subject"]), 120)
        self.assertNotRegex(history.render_trace(data), r"[\x00-\x09\x0b-\x1f\u202e]")

    def test_personal_git_settings_do_not_change_the_result(self):
        self.setup_commit()
        self.commit("APP-1 città", "docs/città.md", "x")
        self.commit("wip")
        for key, value in {"log.showSignature": "true", "log.showRoot": "false", "diff.relative": "true",
                           "diff.renames": "copies", "core.quotePath": "true", "i18n.logOutputEncoding": "latin1",
                           "log.date": "relative", "color.ui": "always", "log.decorate": "full"}.items():
            self.git("config", key, value)
        self.assertEqual(self.kinds(), {"task": 1, "unlinked": 1})
        self.assertEqual(history.changes(self.root, CONFIG)[1]["subject"], "APP-1 città")

    def test_long_histories_are_capped_and_counted(self):
        self.setup_commit()
        tip, stream = self.git("rev-parse", "HEAD"), []
        for number in range(120):
            text = f"wip {number}" if number % 2 else f"tidy {number}\n\nTask: none (tidy {number})"
            stream.append(f"commit refs/heads/main\ncommitter A <a@example.invalid> {1_770_000_000 + number} +0000\n"
                          f"data {len(text)}\n{text}\n" + (f"from {tip}\n" if not number else "") + "\n")
        self.git("fast-import", "--quiet", data="".join(stream).encode())
        with mock.patch.object(history.subprocess, "run", wraps=subprocess.run) as run:
            data = self.trace()
            self.assertLessEqual(run.call_count, 10)
        self.assertEqual((data["counts"]["unlinked"], len(data["problems"]), data["omitted"]), (60, 50, 10))
        self.assertEqual((data["counts"]["exempt"], len(data["exemptions"])), (60, 50))
        self.assertEqual(data["problems"][0]["subject"], "wip 119")
        self.assertEqual(history.render_trace(data).count("and 10 more"), 2)

    def test_works_detached_in_a_linked_worktree_and_with_path_as_text(self):
        self.setup_commit()
        self.commit("APP-1 one")
        linked = self.base / "linked"
        self.git("worktree", "add", "-q", "--detach", str(linked))
        self.assertEqual(history.trace(str(linked), CONFIG)["counts"]["task"], 1)
        self.assertEqual(history.trace(str(linked), CONFIG, base="HEAD~1")["counts"]["task"], 1)

    def test_shallow_clones_never_pass_silently(self):
        self.setup_commit()
        self.commit("wip")
        self.git("switch", "-qc", "feature")
        self.commit("quiet")
        self.commit("APP-1 end")
        self.git("switch", "-q", "main")
        self.git("merge", "-q", "--no-ff", "-m", "Merge feature", "feature")
        for depth in (1, 2, 3):
            with self.subTest(depth=depth):
                clone = self.base / f"depth-{depth}"
                self.git("clone", "-q", f"--depth={depth}", self.root.as_uri(), str(clone))
                for options in ({}, {"base": "HEAD^1"}, {"base": "origin/none"}):
                    self.assertIn("fetch-depth: 0", self.trace(status="unavailable", root=clone, **options)["message"])
                # A cut commit has no parent to compare with: its files are not its changes.
                self.assertTrue(history.changes(clone, CONFIG))
                self.assertIn("could not be checked", history.report(clone, CONFIG, {}, []))
        complete = self.base / "complete"
        self.git("clone", "-q", "--depth=50", self.root.as_uri(), str(complete))
        self.assertEqual(self.trace(root=complete)["counts"]["units"], 2)

    def test_shallow_commit_is_not_credited_with_every_task_record(self):
        self.setup_commit()
        self.record_commit("APP-1")
        self.commit("wip")
        clone = self.base / "shallow"
        self.git("clone", "-q", "--depth=1", self.root.as_uri(), str(clone))
        self.assertEqual([item["kind"] for item in history.changes(clone, CONFIG)], ["unlinked"])

    def test_partial_clone_distinguishes_a_missing_checkpoint_blob_from_invalid_json(self):
        setup = self.setup_commit()
        old = self.record_commit("APP-1", "Plan", summary="Plan")
        self.record_commit("APP-1", "Work", summary="Work")
        self.git("config", "uploadpack.allowFilter", "true")
        clone = self.base / "partial"
        self.git("clone", "-q", "--filter=blob:none", self.root.as_uri(), str(clone))
        before = self.git("count-objects", "-v", root=clone)
        for options in ({}, {"base": setup, "head": old}):
            data = self.trace(root=clone, status="unavailable", **options)
            self.assertIn("git fetch --refetch --no-filter", data["message"])
            self.assertEqual(data["problems"], [])
        self.assertIn("could not be checked", history.report(clone, CONFIG, {}, []))
        # A proposal that uses only the newer, checked-out record can still be checked.
        self.trace(root=clone, base=old, status="ok")
        self.assertEqual(self.git("count-objects", "-v", root=clone), before)
        self.git("fetch", "--refetch", "--no-filter", "origin", root=clone)
        self.assertEqual(self.trace(root=clone, status="ok")["counts"]["task"], 2)


class ProposalTests(HistoryFixture):
    def setUp(self):
        super().setUp()
        self.setup_commit()
        self.git("switch", "-qc", "feature")

    def test_the_whole_proposal_is_one_unit(self):
        since = self.git("rev-parse", "main")
        self.commit("first")
        tip = self.commit("second")
        data = self.trace(status="unlinked", base="main")
        self.assertEqual(data["range"], {"since": since, "head": tip, "proposal": True})
        self.assertEqual(data["counts"]["units"], 1)
        self.assertEqual((data["problems"][0]["commit"], data["problems"][0]["subject"]), (tip, "second"))
        self.commit("APP-2 third")
        self.git("switch", "-q", "main")
        self.commit("main moves on")
        self.assertEqual(self.kinds(base="main", head="feature"), {"task": 1})
        data = self.trace(status="ok", base="main", head="main")
        self.assertEqual((data["counts"]["units"], data["range"]["proposal"]), (0, True))

    def test_merge_commit_prepared_by_the_host(self):
        self.commit("first")
        tip = self.commit("second")
        self.git("switch", "-q", "main")
        self.commit("main moves on")
        self.git("switch", "-q", "--detach", "main")
        self.git("merge", "-q", "--no-ff", "-m", f"Merge {tip} into main", tip)
        merge = self.git("rev-parse", "HEAD")
        data = self.trace(status="unlinked", base="main")
        self.assertEqual((data["counts"]["units"], data["range"]["head"]), (1, merge))
        self.assertEqual((data["problems"][0]["commit"], data["problems"][0]["subject"]), (merge, "second"))
        with mock.patch.dict(os.environ, {"GITHUB_REF": "refs/pull/31/merge"}):
            self.assertEqual(self.kinds(base="main"), {"pull_request": 1})
            strict = self.tracking(accept_pull_requests=False)
            self.assertEqual(self.kinds(strict, base="main"), {"pull_request": 1})  # The base revision decides.
        with mock.patch.dict(os.environ, {"GITHUB_HEAD_REF": "feature/app-31-login"}):
            self.assertEqual(self.kinds(base="main"), {"task": 1})

    def test_branch_and_request_names_from_the_environment_or_checkout(self):
        self.commit("work")
        for name, value, kind in [("CI_MERGE_REQUEST_SOURCE_BRANCH_NAME", "APP-4-mail", "task"),
                                  ("BITBUCKET_BRANCH", "gh-9-mail", "task"), ("CI_MERGE_REQUEST_IID", "4", "pull_request"),
                                  ("BITBUCKET_PR_ID", "4", "pull_request"), ("GITHUB_REF", "refs/heads/main", "unlinked"),
                                  ("GITHUB_HEAD_REF", "local-cache", "unlinked"), ("CI_MERGE_REQUEST_IID", "", "unlinked")]:
            with self.subTest(name=name, value=value), mock.patch.dict(os.environ, {name: value}):
                self.assertEqual(self.kinds(base="main"), {kind: 1})
        self.git("branch", "-m", "feature/app-5_menu")
        self.assertEqual(self.kinds(base="main"), {"task": 1})
        self.assertEqual(self.kinds(), {"unlinked": 1})  # A branch name says nothing about landed history.
        self.assertEqual(self.kinds(base="main", head=self.git("rev-parse", "HEAD")), {"unlinked": 1})

    def test_a_task_that_only_the_branch_name_gives_is_pointed_out(self):
        note = "Only the branch name gives the task"
        self.git("branch", "-m", "app-12-login")
        self.commit("Add login")
        self.assertIn(note, self.trace(status="ok", base="main")["message"])
        with mock.patch.dict(os.environ, {"CI_MERGE_REQUEST_IID": "7"}):  # The number arrives on main as well.
            self.assertNotIn(note, self.trace(status="ok", base="main")["message"])
            self.git("switch", "-q", "main")
            self.commit("strict", ".project/config.json", json.dumps(self.tracking(accept_pull_requests=False)))
            self.git("switch", "-q", "app-12-login")
            self.assertIn(note, self.trace(status="ok", base="main")["message"])
        for message in ("Finish\n\nTask: APP-12", "Finish\n\nTask: none (small correction)"):
            self.commit(message)
            self.assertNotIn(note, self.trace(status="ok", base="main")["message"])
            self.git("reset", "-q", "--hard", "HEAD~1")

    def test_a_proposal_cannot_relax_its_own_check(self):
        relaxed = self.tracking(mode="report")
        relaxed["integrations"] = {**CONFIG["integrations"], "jira_project_key": "UTF"}
        self.commit("UTF-8 everywhere", ".project/config.json", json.dumps(relaxed))
        data = self.trace(relaxed, "unlinked", base="main")
        self.assertEqual((data["mode"], data["guard_changed"]), ("required", ["tracking settings"]))
        self.git("switch", "-q", "main")
        self.commit("broken settings", ".project/config.json", "{broken")
        self.assertEqual(self.trace(relaxed, base="main", head="feature")["mode"], "report")

    def test_strange_settings_in_the_base_do_not_crash(self):
        self.git("switch", "-q", "main")
        strange = {"provider": ["x"], "tracker": 3, "integrations": [], "map_links": {"a": 1},
                   "tracking": {"mode": 7, "explained": "x", "since": 4, "accept_pull_requests": "no"}}
        self.commit("odd", ".project/config.json", json.dumps(strange))
        self.git("switch", "-q", "feature")
        self.git("reset", "-q", "--hard", "main")
        self.commit("work")
        self.assertEqual(self.trace(base="main")["mode"], "report")

    def test_removed_record_in_a_proposal(self):
        self.git("switch", "-q", "main")
        self.record_commit("APP-1")
        self.git("switch", "-qC", "feature")
        (self.root / "docs/tasks/APP-1.json").unlink()
        self.commit("APP-2 tidy")
        data = self.trace(status="unlinked", base="main")
        self.assertEqual((data["counts"]["task"], data["counts"]["open_checkpoints_removed"]), (1, 1))

    def test_missing_or_unrelated_base(self):
        self.commit("work")
        for base in ("origin/main", "", "--all", "0" * 40):
            with self.subTest(base=base):
                self.assertIn("fetch", self.trace(status="unavailable", base=base)["message"])
        self.assertIn("nope", self.trace(status="unavailable", head="nope")["message"])
        self.git("switch", "-q", "--orphan", "island")
        self.commit("island", "island.txt")
        self.assertIn("no common history", self.trace(status="unavailable", base="main")["message"])

    def test_open_commits_are_not_called_landed(self):
        landed = history.render_trace(self.trace(status="ok"))
        self.assertIn("(landed changes)", landed)
        self.commit("open work")
        data = self.trace(status="unlinked")
        self.assertIs(data["landed"], False)
        self.assertIn("This branch is not part of main yet: check its own commits with `--base main`.", data["message"])
        self.assertIn("`Task: ID`", data["message"])
        self.assertIn("(landed changes and this branch)", history.render_trace(data))
        self.git("update-ref", "refs/remotes/origin/main", "main")
        self.assertIn("`--base origin/main`", self.trace()["message"])
        for value in (CONFIG, self.config(default_branch="trunk")):  # Merged, or nobody can tell.
            self.git("branch", "-f", "main", "HEAD" if value is CONFIG else "HEAD~1")
            data = self.trace(value, "unlinked")
            self.assertIs(data["landed"], True)
            self.assertNotIn("not part of", data["message"])


class ChangesTests(HistoryFixture):
    def test_newest_changes_with_links(self):
        self.commit("before tracking")
        self.setup_commit()
        self.commit("APP-3 search")
        self.commit("Merge pull request #8 from acme/menu\n\nNew menu")
        self.commit("Fix typo\n\nTask: none (typo)")
        items = history.changes(self.root, CONFIG)
        self.assertEqual([(item["kind"], item["id"], item["url"], item["title"]) for item in items], [
            ("exempt", None, None, "Fix typo"),
            ("pull_request", "8", "https://github.com/acme/shop/pull/8", "New menu"),
            ("task", "APP-3", "https://acme.atlassian.net/browse/APP-3", "APP-3 search"),
            ("unlinked", None, None, "Add project framework"),
            ("unlinked", None, None, "before tracking")])
        self.assertEqual(items[1]["subject"], "Merge pull request #8 from acme/menu")
        self.assertEqual(len(history.changes(self.root, CONFIG, limit=2)), 2)

    def test_addresses_come_only_from_the_configuration(self):
        def url(task=None, number=None, provider="github", **links):
            return history.Rules({"provider": provider, "integrations": links}).url(task, number)

        self.assertEqual(url("GH-4", repository_url="https://github.com/acme/shop.git"), "https://github.com/acme/shop/issues/4")
        self.assertEqual(url("APP-4", jira_project_key="APP",
                             jira_url="https://acme.atlassian.net/jira/software/projects/APP/boards/1"),
                         "https://acme.atlassian.net/browse/APP-4")
        self.assertEqual(url("APP-4", jira_project_key="APP", jira_url="https://example.org/jira/projects/APP"),
                         "https://example.org/jira/browse/APP-4")
        self.assertEqual(url(number="4", provider="gitlab", repository_url="https://gitlab.com/a/b"),
                         "https://gitlab.com/a/b/-/merge_requests/4")
        self.assertEqual(url(number="4", provider="bitbucket", repository_url="https://bitbucket.org/a/b"),
                         "https://bitbucket.org/a/b/pull-requests/4")
        for unknown in (url("GH-4"), url(number="4"),
                        url("OPS-4", jira_project_key="APP", jira_url="https://acme.atlassian.net"),
                        url("APP-4", jira_project_key="APP"), url("LOCAL-4", repository_url="https://github.com/acme/shop"),
                        url("GH-4", provider="gitlab", repository_url="https://gitlab.com/a/b")):
            self.assertIsNone(unknown)


class ReportTests(HistoryFixture):
    def overview(self, **fields):
        return {"project": "Shop", "checkout": {"branch": "main", "dirty": False}, "open_tasks": [], **fields}

    def test_empty_project(self):
        text = history.report(self.root, CONFIG, self.overview(), [])
        self.assertTrue(text.startswith("# Shop\n\nSell books\n"))
        self.assertIn("Nothing is committed yet.", text)
        self.assertIn("## In progress\n\nNothing in progress is recorded.", text)
        self.assertEqual(re.findall(r"^## .*", text, re.M), ["## In progress"])

    def test_answers_the_questions_of_a_reader(self):
        self.setup_commit()
        self.write("docs/INDEX.md", "# Index")
        self.write("docs/decisions/2026-03-01-queue.md", "intro\n\n# Use one queue\n")
        self.write("docs/decisions/2026-04-01-two words.md", "# Keep [prices](https://evil.invalid) | in cents\n")
        self.write("docs/decisions/README.md", "# How to write decisions\n")
        self.commit("APP-1 docs")
        self.git("switch", "-qc", "APP-2-mail")
        self.record_commit("APP-2", summary="Send mail", blockers=["No server"])
        self.git("switch", "-q", "main")
        tip = self.commit("wip")
        open_tasks = [{"id": "APP-1", "summary": "Write docs", "owner": "bo", "status": "review",
                       "next_action": "Ask Ada", "blockers": []}]
        documents = [
            {"id": "api", "type": "api", "title": "API", "source": "docs/api v1.md", "page_url": "", "state": "repository_only",
             "review_needed": ["src/api"]},
            {"id": "flow", "type": "flow", "title": "", "source": "repos/web/flow.md", "page_url": "", "state": "current"},
            {"id": "home", "type": "other", "title": "Home", "source": "docs/home.md", "state": "stale",
             "page_url": "https://acme.atlassian.net/wiki/1"}]
        text = history.report(self.root, CONFIG, self.overview(open_tasks=open_tasks), documents, up="../")
        self.assertEqual(re.findall(r"^## .*", text, re.M), [
            "## In progress", "## Recent changes", "## Changes without a recorded reason", "## Decisions", "## Documentation"])
        for expected in (
                f"As of commit {tip[:12]}, 2026-01-01.",
                "- **APP-1: Write docs**\n  - bo, in review\n  - Next: Ask Ada\n  - Where: this branch (main)",
                "- **APP-2: Send mail**\n  - ada, in progress\n  - Next: Write the tests\n  - Blocked by: No server\n"
                "  - Where: branch APP-2-mail, recorded 2026-02-01",
                "| 2026-01-01 | APP-1 docs | [APP-1](https://acme.atlassian.net/browse/APP-1) |",
                "| 2026-01-01 | wip | Not recorded |", "| 2026-01-01 | Add project framework |  |",
                "- 2026-01-01, Ada Rossi: wip (" + tip[:12],
                "- 2026-04-01: [Keep \\[prices\\](https://evil.invalid) \\| in cents](../docs/decisions/2026-04-01-two%20words.md)",
                "- 2026-03-01: [Use one queue](../docs/decisions/2026-03-01-queue.md)",
                "- [Documentation index](../docs/INDEX.md)",
                "- [API](../docs/api%20v1.md): review needed: src/api",
                "- flow\n", "- [Home](https://acme.atlassian.net/wiki/1): the published page is older"):
            self.assertIn(expected, text)
        self.assertLess(text.index("2026-04-01: "), text.index("2026-03-01: "))
        self.assertNotIn("How to write decisions", text)
        self.assertNotIn(str(self.base), text)
        self.assertNotIn("example.invalid", text)

    def test_data_cannot_add_markup(self):
        self.setup_commit()
        self.commit("APP-1 <script>x</script> | a_b_c [x](https://evil.invalid) `code`")
        task = {"id": "APP-1", "summary": "**bold** <img src=x>\n# title", "owner": "a|b", "status": "todo",
                "blockers": ["[y](javascript:x)"], "next_action": "# go"}
        value = self.config(name="<b>Shop</b>", purpose="# Sell\n\n## books & more")
        text = history.report(self.root, value, self.overview(open_tasks=[task]), [])
        for unsafe in ("<script", "<img", "<b>", " | a_b_c", "[x](", "[y](", "\n# title", "\n## books", "**bold**"):
            self.assertNotIn(unsafe, text)
        self.assertIn("\\# Sell ## books &amp; more", text)
        row = next(line for line in text.splitlines() if line.startswith("|") and "script" in line)
        self.assertEqual(len(re.findall(r"(?<!\\)\|", row)), 4)

    def test_newer_record_elsewhere_replaces_the_local_one(self):
        self.record_commit("APP-1", summary="Old state")
        self.git("switch", "-qc", "APP-1-work")
        self.record_commit("APP-1", summary="New state", updated="2026-03-01T10:00:00+00:00")
        self.git("switch", "-q", "main")
        local = {"id": "APP-1", "summary": "Old state", "owner": "ada", "status": "in_progress"}
        overview = self.overview(open_tasks=[local], checkout=None)
        for data in (overview, {**overview, "tasks_elsewhere": history.tasks_elsewhere(self.root)}):
            text = history.report(self.root, CONFIG, data, [])
            self.assertIn("New state", text)
            self.assertNotIn("Old state", text)

    def test_merged_and_finished_work_is_not_in_progress(self):
        self.record_commit("APP-1", summary="Old plan")
        self.git("branch", "old")
        self.record_commit("APP-1", status="done", updated="2026-02-02T10:00:00+00:00")
        self.record_commit("APP-2", summary="Password reset", status="review")
        value = self.config(default_branch="main")
        waiting = "Merged, waiting to be closed: APP-2 Password reset, recorded 2026-02-01."
        here = {"id": "APP-2", "summary": "Password reset", "owner": "ada", "status": "review",
                "updated_at": "2026-02-01T10:00:00+00:00"}
        text = history.report(self.root, value, self.overview(open_tasks=[{**here, "landed": True}]), [])
        self.assertIn("Nothing in progress is recorded.\n\n" + waiting, text)
        self.assertIn("  - Where: this branch (main), recorded 2026-02-01\n",
                      history.report(self.root, value, self.overview(open_tasks=[here]), []))
        self.git("switch", "-q", "old")
        still_open = {"id": "APP-1", "summary": "Old plan", "owner": "ada", "status": "in_progress"}
        text = history.report(self.root, value, self.overview(open_tasks=[still_open]), [])
        self.assertIn("Nothing in progress is recorded.\n\n" + waiting, text)
        self.assertNotIn("Old plan", text.split("## Recent changes")[0])

    def test_says_that_only_one_branch_is_known(self):
        self.commit("start")
        clone = self.base / "clone"
        self.git("clone", "-q", "--single-branch", self.root.as_uri(), str(clone))
        sentence = "Only the branch main is known in this copy: tasks open on other branches would not appear here."
        self.assertIn(sentence, history.report(clone, CONFIG, self.overview(), []))
        self.assertNotIn("is known in this copy", history.report(self.root, CONFIG, self.overview(), []))

    def test_says_since_when_changes_are_checked(self):
        def line():
            return re.search(r"\| .* \|\n\n(.*)\n", history.report(self.root, CONFIG, self.overview(), []))[1]

        self.commit("before tracking")
        self.assertEqual(line(), "Change tracking has not started: the project setup is not on the main branch yet.")
        start = self.setup_commit()[:7]
        self.assertEqual(line(), f"Checked since 2026-01-01 ({start}), earlier changes are not counted: no changes yet.")
        self.record_commit("APP-1")
        self.assertEqual(line(), f"Checked since 2026-01-01 ({start}), earlier changes are not counted: 1 change, it names a task, a pull request or an explanation.")
        self.commit("APP-1 more")
        self.assertEqual(line(), f"Checked since 2026-01-01 ({start}), earlier changes are not counted: 2 changes, each names a task, a pull request or an explanation.")
        (self.root / "docs/tasks/APP-1.json").unlink()
        self.commit("APP-2 tidy")
        self.assertIn("each names a task, a pull request or an explanation. Unfinished task records removed: 1, listed below.", line())
        self.commit("wip")
        self.assertIn(f"Checked since 2026-01-01 ({start}), earlier changes are not counted: 4 changes, 1 without an accepted reason, listed below.", line())
        self.commit("wip")
        self.assertIn("5 changes, 2 without an accepted reason, listed below.", line())

    def test_unmerged_work_is_not_shown_as_landed(self):
        sentence = "This copy holds work that is not part of main yet. The changes below are those already on main."
        self.git("switch", "-qc", "feature")
        self.setup_commit()
        text = history.report(self.root, CONFIG, self.overview(), [])  # No main branch is known here.
        self.assertNotIn("not part of main", text)
        self.git("branch", "main")
        self.assertNotIn("not part of main", history.report(self.root, CONFIG, self.overview(), []))
        tip = self.commit("quiet work")
        for name in ("feature", "--detach"):
            with self.subTest(name=name):
                if name == "--detach":  # As a host prepares it for the checks of a pull request.
                    self.git("switch", "-q", name, "main")
                    self.git("merge", "-q", "--no-ff", "-m", f"Merge {tip} into main", tip)
                text = history.report(self.root, CONFIG, self.overview(), [])
                self.assertIn(f"\n{sentence}\n", text)
                self.assertIn("Add project framework", text)
                self.assertIn("no changes yet.", text)
                for absent in ("quiet work", f"Merge {tip}", "Changes without a recorded reason"):
                    self.assertNotIn(absent, text)

    def test_a_setup_that_is_not_merged_yet_has_not_started_tracking(self):
        self.commit("before")
        self.git("switch", "-qc", "adopt")
        self.setup_commit()
        self.assertIn("Change tracking has not started: the project setup is not on the main branch yet.",
                      history.report(self.root, CONFIG, self.overview(), []))

    def test_names_task_records_that_could_not_be_read(self):
        damaged = {f"docs/tasks/GH-{number}.json": "invalid JSON" for number in range(50, 62)}
        text = history.report(self.root, CONFIG, self.overview(unreadable_checkpoints=damaged), [])
        self.assertNotIn("Nothing in progress is recorded", text)
        self.assertIn("## In progress\n\nTask records that could not be read: GH-50, GH-51,", text)
        self.assertIn("GH-59 and 2 more.", text)

    def test_the_title_of_a_decision_is_its_first_heading(self):
        for name, text in {
            "0001.md": "---\n# These are optional metadata elements.\nstatus: accepted\n---\n\n# Use PostgreSQL\n",
            "0002.md": "```sh\n# install the thing\n```\n\n# Real title #\n",
            "0003.md": "~~~\n```\n# still code\n~~~\nUnderlined title\n================\n",
            "0004.md": "---\n\nA rule, not front matter\n\n# After a rule\n",
            "0005.md": "No heading\n\n## Context\n",
        }.items():
            self.write("docs/decisions/" + name, text)
        text = history.report(self.root, CONFIG, self.overview(), [])
        self.assertEqual(set(re.findall(r"^- \[(.*)\]\(docs/decisions", text, re.M)),
                         {"Use PostgreSQL", "Real title", "Underlined title", "After a rule", "0005"})

    def test_links_of_a_page_published_by_ci_work_outside_the_repository(self):
        self.write("docs/INDEX.md", "# Index")
        self.write("docs/decisions/2026-03-01-one queue.md", "# Use one queue\n")
        tip = self.commit("start")
        documents = [{"id": "api", "title": "API", "source": "docs/api.md", "page_url": "", "state": "repository_only"},
                     {"id": "gone", "title": "Gone", "source": "docs/gone.md", "page_url": "", "state": "missing_source"}]

        def page(provider="github", url="https://git.example/acme/shop", up="../../"):
            value = self.config(provider=provider, integrations={"repository_url": url})
            return history.report(self.root, value, self.overview(), documents, up=up)

        self.assertIn("[Use one queue](../../docs/decisions/2026-03-01-one%20queue.md)", page())
        with mock.patch.dict(os.environ, {"CI": "true"}):
            for provider, folder in (("github", "blob"), ("gitlab", "-/blob"), ("bitbucket", "src")):
                with self.subTest(provider=provider):
                    text, address = page(provider), f"https://git.example/acme/shop/{folder}/{tip}/docs/"
                    for link in (f"[Use one queue]({address}decisions/2026-03-01-one%20queue.md)",
                                 f"[Documentation index]({address}INDEX.md)", f"[API]({address}api.md)", "- Gone: its source"):
                        self.assertIn(link, text)
            for up in ("", "../../"):
                text = page(url="", up=up)
                self.assertNotRegex(text, r"\]\((docs|\.\.)/")
                self.assertIn("Use one queue (docs/decisions/2026-03-01-one queue.md)", text)

    def test_ends_with_the_place_to_correct_it(self):
        tracker = {"type": "github", "url": "https://github.com/acme/shop/issues"}
        text = history.report(self.root, CONFIG, self.overview(tracker=tracker), [])
        self.assertTrue(text.endswith("\n\nTo report a mistake in the project or in this page, or to ask for something, open a task: https://github.com/acme/shop/issues\n"))
        self.assertNotIn("open a task", history.report(self.root, CONFIG, self.overview(tracker={"url": ""}), []))

    def test_says_what_it_could_not_read(self):
        text = history.report(self.base, CONFIG, self.overview(), [])
        self.assertIn("The history could not be read.", text)
        self.assertIn("Other branches could not be read.", text)
        workspace = self.config(repositories=[{"name": "web"}, {"name": "api"}])
        self.assertIn("The project also uses: web, api.", history.report(self.root, workspace, self.overview(), []))


if __name__ == "__main__":
    unittest.main()
