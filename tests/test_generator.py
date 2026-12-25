"""Generation, adoption and updates in repositories that are not tidy: odd remotes, ignore rules, names, conflicts."""
import contextlib
import importlib.util
import io
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import unicodedata
import unittest
from unittest import mock

import test_framework as base

FRAMEWORK, PACKAGE, run = base.FRAMEWORK, base.PACKAGE, base.run
sys.path.insert(0, str(PACKAGE / "scripts"))
import adoption  # noqa: E402
import framework  # noqa: E402

BEGIN, END = base.BEGIN, "<!-- project-framework:end -->\n"


class GeneratorFixture(base.ProjectFixture):
    def git(self, directory, *argv, check=True):
        options = ["-c", "user.name=Test", "-c", "user.email=test@example.invalid"]
        return subprocess.run(["git", "-C", str(directory), *options, *argv], check=check, capture_output=True, text=True)

    def repository(self, files=None, branch="main", commit=True):
        """An existing application repository, created before the standard."""
        self.project.mkdir()
        self.git(self.project, "init", "-q", "-b", branch)
        for name, content in {"app.py": "value = 1\n", **(files or {})}.items():
            path = self.project / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content, encoding="utf-8")
        if commit:
            self.git(self.project, "add", "-A", "-f")
            self.git(self.project, "commit", "-qm", "application")

    def adopt(self, *arguments, expected=0):
        return self.call("init", self.project, "--name", "Legacy", "--adopt", *arguments, expected=expected)

    def update(self, *arguments, skill=PACKAGE, expected=0):
        return self.call("update", self.project, *arguments, skill=skill, expected=expected)

    def call(self, *arguments, skill=PACKAGE, expected=0):
        result = run(skill / "scripts/framework.py", *arguments)
        self.assertEqual(result.returncode, expected, result.stdout + result.stderr)
        return json.loads(result.stdout)

    def module(self, skill=PACKAGE):
        """The generator of a skill inside this process, for what cannot be provoked from outside."""
        spec = importlib.util.spec_from_file_location("tested_generator", skill / "scripts/framework.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module

    def main(self, module, *arguments):
        output = io.StringIO()
        with mock.patch.object(sys, "argv", ["framework.py", *map(str, arguments)]), contextlib.redirect_stdout(output):
            code = module.main()
        return code, json.loads(output.getvalue())

    def config(self):
        return json.loads((self.project / ".project/config.json").read_text(encoding="utf-8"))

    def manifest(self):
        return json.loads((self.project / ".project/template-state.json").read_text(encoding="utf-8"))["files"]

    def snapshot(self):
        return {p.relative_to(self.project).as_posix(): p.read_bytes() for p in self.project.rglob("*")
                if p.is_file() and ".git" not in p.relative_to(self.project).parts}


class RepositoryDetectionTests(GeneratorFixture):
    def test_origin_forms_give_an_address_a_warning_or_a_refusal_but_never_silence(self):
        app = "https://github.com/team/app"
        cases = [
            # origin, provider, saved address, text expected in the warning (None: no warning)
            ("https://github.com/team/app.git", "github", app, None),
            ("https://someone@github.com/team/app.git", "github", app, None),
            ("ssh://git@github.com/team/app.git", "github", app, None),
            ("ssh://git@github.com:22/team/app", "github", app, None),
            ("org-123@github.com:team/app.git", "github", app, None),
            ("github.com:team/app.git", "github", app, None),
            ("https://someone@bitbucket.org/team/app.git", "bitbucket", "https://bitbucket.org/team/app", None),
            ("ssh://git@gitlab.example.com/group/sub/app.git", "gitlab", "https://gitlab.example.com/group/sub/app", None),
            ("ssh://git@gitlab.example.com:2222/group/app.git", "gitlab", "", "gitlab.example.com"),
            ("git@github.com-work:team/app.git", "github", "", "github.com-work"),
            ("git@gitlab.com-work:team/app.git", "gitlab", "", "gitlab.com-work"),
            ("git@gitlab.example.com:team/app.git", "github", "", "gitlab.example.com"),
            ("https://someone:hunter2@github.com/team/app.git", "github", "", "github.com"),
            ("/srv/git/app.git", "github", "", "was not saved"),
            ("C:\\repos\\app", "github", "", "was not saved"),
        ]
        self.repository()
        self.git(self.project, "remote", "add", "origin", "placeholder")
        for url, provider, address, warning in cases:
            with self.subTest(url=url, provider=provider):
                self.git(self.project, "remote", "set-url", "origin", url)
                found, warnings = framework.origin(self.project, provider, False)
                self.assertEqual((found, bool(warnings)), (address, warning is not None), warnings)
                self.assertIn(warning or "", " ".join(warnings))
                self.assertNotIn("hunter2", " ".join(warnings))
        for url, provider in [("https://someone@bitbucket.org/team/app.git", "github"),
                              ("ssh://git@gitlab.com/team/app.git", "github"), ("ssh://git@github.com/team/app", "gitlab")]:
            with self.subTest(url=url, provider=provider):
                self.git(self.project, "remote", "set-url", "origin", url)
                self.assertIn("--provider", self.adopt("--provider", provider, "--apply", expected=2)["message"])
                self.assertFalse((self.project / ".project").exists())
        self.git(self.project, "remote", "set-url", "origin", "ssh://git@github.com/team/app.git")
        self.assertEqual(self.adopt("--apply")["warnings"], [])
        self.assertEqual(self.config()["integrations"]["repository_url"], app)

    def test_component_on_another_provider_is_a_warning_because_its_files_are_the_same(self):
        self.repository()
        self.git(self.project, "remote", "add", "origin", "git@bitbucket.org:team/app.git")
        value = self.adopt("--kind", "component")
        self.assertEqual(value["status"], "plan")
        self.assertIn("--provider bitbucket", value["warnings"][0])

    def test_default_branch_is_detected_or_declared_as_a_guess(self):
        self.repository(branch="develop")
        self.git(self.project, "switch", "-qc", "chore/adopt")
        value = self.adopt()
        self.assertEqual((value["options"]["default_branch"], value["warnings"]), ("develop", []))
        self.git(self.project, "branch", "-m", "develop", "trunk")
        value = self.adopt()
        self.assertEqual(value["options"]["default_branch"], "chore/adopt")
        self.assertIn("--default-branch", value["warnings"][0])
        self.assertIn("trunk", value["warnings"][0])
        # Two usual names: the current choice stays, but it is not presented as certain.
        self.git(self.project, "branch", "main")
        self.git(self.project, "branch", "develop")
        value = self.adopt()
        self.assertEqual(value["options"]["default_branch"], "main")
        self.assertIn("develop", value["warnings"][0])
        # A remote that declares its default branch settles it, whatever the local branches are.
        self.git(self.project, "update-ref", "refs/remotes/origin/release/next", "HEAD")
        self.git(self.project, "symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/release/next")
        value = self.adopt()
        self.assertEqual((value["options"]["default_branch"], value["warnings"]), ("release/next", []))
        value = self.adopt("--default-branch", "trunk", "--apply")
        self.assertEqual((value["options"]["default_branch"], value["warnings"]), ("trunk", []))
        self.assertEqual(self.config()["default_branch"], "trunk")
        self.assertIn('branches: ["trunk"]', (self.project / ".github/workflows/ci.yml").read_text())
        self.assertEqual(self.call("init", self.project, "--name", "Legacy")["status"], "already_initialized")

    def test_only_branch_and_explicit_branch_of_a_new_repository(self):
        self.repository(branch="trunk")
        value = self.adopt()
        self.assertEqual((value["options"]["default_branch"], value["warnings"]), ("trunk", []))
        self.project = self.base / "new"
        for name in ("-x", "a..b", "a b", "a.lock", "/a", "a/", "a~1"):
            self.call("init", self.project, "--name", "Demo", f"--default-branch={name}", expected=2)
        self.call("init", self.project, "--name", "Demo", "--default-branch", "trunk", "--git", "--provider", "bitbucket", "--apply")
        self.assertEqual(self.git(self.project, "branch", "--show-current").stdout.strip(), "trunk")
        self.assertIn('    "trunk":\n', (self.project / "bitbucket-pipelines.yml").read_text())

    def hub(self):
        """One bare repository with a worktree per branch, a common layout for parallel agents."""
        self.repository()
        hub = self.base / "hub"
        hub.mkdir()
        self.git(self.base, "clone", "-q", "--bare", str(self.project), str(hub / ".bare"))
        (hub / ".git").write_text("gitdir: ./.bare\n")
        self.git(hub, "worktree", "add", "-q", str(hub / "main"), "main")
        return hub

    def test_git_data_without_a_working_tree_is_refused_and_never_reinitialized(self):
        hub = self.hub()
        bare = self.base / "plain.git"
        self.git(self.base, "clone", "-q", "--bare", str(self.project), str(bare))
        broken = self.base / "broken"
        broken.mkdir()
        (broken / ".git").write_text("gitdir: /nonexistent/worktree\n")
        for place in (hub, bare, broken):
            with self.subTest(place=place.name):
                before = sorted(path.relative_to(place) for path in place.rglob("*"))
                value = self.call("init", place, "--name", "Demo", "--adopt", "--git", "--apply", expected=2)
                self.assertIn("without a usable working tree", value["message"])
                self.assertEqual(sorted(path.relative_to(place) for path in place.rglob("*")), before)
        self.assertEqual(self.git(hub, "config", "core.bare").stdout.strip(), "true")
        self.assertIn(str(hub.resolve() / "main"), self.call("init", hub, "--name", "Demo", "--adopt", expected=2)["message"])
        value = self.call("init", hub / "main", "--name", "Demo", "--adopt", "--apply")
        self.assertEqual(value["status"], "created")
        self.assertFalse([text for text in value["warnings"] if "gnore" in text])  # The rules of a worktree are readable.

    def test_inspect_points_from_a_hub_to_its_worktrees(self):
        hub = self.hub()
        value = self.call("inspect", hub, expected=2)
        item, = value["checkouts"]
        self.assertIn("worktrees", item["error"])
        self.assertEqual([Path(path).resolve() for path in item["worktree_paths"]], [hub.resolve() / "main"])
        self.assertEqual(self.call("inspect", hub / "main")["status"], "inspected")

    def test_a_path_typed_in_another_case_or_unicode_form_is_the_same_repository(self):
        name = unicodedata.normalize("NFC", "CittàRepo")
        self.project = self.base / name
        self.repository(branch="develop")
        for spelling in (name.lower(), unicodedata.normalize("NFD", name)):
            other = self.base / spelling
            if not other.exists():
                continue  # This volume tells the two names apart.
            with self.subTest(spelling=spelling):
                value = self.call("init", other, "--name", "Demo", "--adopt")
                self.assertEqual((value["warnings"], value["options"]["default_branch"]), ([], "develop"))
                self.assertEqual(self.call("inspect", other)["status"], "inspected")

    def test_a_bare_number_is_a_github_issue_only_where_github_is_the_tracker(self):
        self.call("init", self.project, "--name", "Demo", "--tracker", "github", "--git", "--apply")
        self.commit()
        self.git(self.project, "branch", "gh-12-login")
        for task in ("12", "#12", "GH-12"):
            item, = self.call("inspect", self.project, "--task", task)["checkouts"]
            self.assertEqual(item["checkpoints"]["task"]["id"], "GH-12")
            self.assertEqual(item["task_branches"]["count"], 1)
        config = self.config()
        (self.project / ".project/config.json").write_text(json.dumps({**config, "tracker": "jira"}))
        item, = self.call("inspect", self.project, "--task", "12")["checkouts"]
        self.assertEqual(item["checkpoints"]["task"]["id"], "12")
        # A component has no configuration: its manifest holds the tracker.
        self.project = self.base / "component"
        self.call("init", self.project, "--name", "Demo", "--kind", "component", "--tracker", "github", "--git", "--apply")
        item, = self.call("inspect", self.project, "--task", "12")["checkouts"]
        self.assertEqual(item["checkpoints"]["task"]["id"], "GH-12")


class PipelineTests(unittest.TestCase):
    def test_a_change_without_a_reason_does_not_hide_the_result_of_the_checks(self):
        # GitLab and Bitbucket stop a job at the first command that fails.
        for provider, name, scripts in (("gitlab", ".gitlab-ci.yml", 1), ("bitbucket", "bitbucket-pipelines.yml", 2)):
            for kind, checks in (("single", ["doctor", "verify"]), ("workspace", ["doctor"])):
                with self.subTest(provider=provider, kind=kind):
                    files = framework.render({"name": "Demo", "slug": "demo", "provider": provider, "tracker": "jira",
                                              "profile": "generic", "kind": kind, "workspace_url": ""})
                    commands = [re.findall(r"- python3 scripts/project\.py (\w+)", part)
                                for part in files[name].decode().split("script:")[1:]]
                    self.assertEqual(commands, [["report", *checks, "trace"]] * scripts)


@unittest.skipIf(os.name == "nt", "The job runs in a POSIX shell")
class PipelineRunTests(GeneratorFixture):
    def run_gitlab_trace(self, **variables):
        # Execute the generated Git and trace steps in the same shell, including literal YAML blocks.
        script = (self.project / ".gitlab-ci.yml").read_text().split("  script:\n")[1].split("  artifacts:")[0]
        steps = re.split(r"^    - ", script, flags=re.M)[1:]
        job = "set -e\n" + "\n".join(step.removeprefix("|\n") for step in steps
                                    if not step.startswith("python3 ") or "project.py trace" in step)
        env = {k: v for k, v in os.environ.items() if not k.startswith(("CI_", "GITHUB_", "BITBUCKET_"))}
        return subprocess.run(["sh", "-c", job], cwd=self.project, capture_output=True, text=True,
                              env={**env, "PYTHONDONTWRITEBYTECODE": "1", "GIT_ALLOW_PROTOCOL": "file", **variables})

    def test_detached_request_uses_current_target_rules_and_requires_a_fresh_target(self):
        self.create(provider="gitlab")
        self.commit("Setup")
        base = self.git(self.project, "rev-parse", "HEAD").stdout.strip()
        self.git(self.project, "switch", "-qc", "release/next")
        config = self.config()
        config["tracking"]["accept_pull_requests"] = False
        (self.project / ".project/config.json").write_text(json.dumps(config))
        self.commit("Require a task on this branch")
        self.git(self.project, "switch", "-q", "--detach", base)
        self.git(self.project, "commit", "-q", "--allow-empty", "-m", "Unexplained change")
        origin = self.base / "origin.git"
        self.git(self.base, "clone", "-q", "--bare", str(self.project), str(origin))
        self.git(self.project, "remote", "add", "origin", str(origin))
        event = {"CI_MERGE_REQUEST_EVENT_TYPE": "detached", "CI_PIPELINE_SOURCE": "merge_request_event",
                 "CI_MERGE_REQUEST_IID": "5", "CI_MERGE_REQUEST_DIFF_BASE_SHA": base,
                 "CI_MERGE_REQUEST_TARGET_BRANCH_NAME": "release/next", "CI_MERGE_REQUEST_PROJECT_ID": "7",
                 "CI_PROJECT_ID": "7", "CI_COMMIT_SHA": self.git(self.project, "rev-parse", "HEAD").stdout.strip()}
        # A fork request can run in the target project. The fork's own pipeline cannot trust its origin.
        for overrides, expected in (({}, 1), ({"CI_PROJECT_ID": "8"}, 2), ({"CI_PROJECT_ID": ""}, 2),
                                    ({"CI_MERGE_REQUEST_TARGET_BRANCH_NAME": ""}, 2)):
            with self.subTest(overrides=overrides):
                result = self.run_gitlab_trace(**{**event, "CI_MERGE_REQUEST_SOURCE_PROJECT_ID": "8", **overrides})
                self.assertEqual(result.returncode, expected, result.stdout + result.stderr)
        # The previous successful fetch left a tracking ref. Never use it after the branch disappears.
        self.git(origin, "branch", "-D", "release/next")
        result = self.run_gitlab_trace(**event)
        self.assertEqual(result.returncode, 2, result.stdout + result.stderr)

    def test_gitlab_judges_only_the_request_also_on_a_temporary_merge(self):
        self.call("init", self.project, "--name", "Demo", "--provider", "gitlab", "--default-branch", "main", "--git", "--apply")
        config = self.project / ".project/config.json"
        config.write_text(config.read_text().replace('"accept_pull_requests": true', '"accept_pull_requests": false'))

        def commit(message, *options):
            self.git(self.project, "add", "-A")
            self.git(self.project, "commit", "-q", "--allow-empty", "-m", message, *options)
            return self.git(self.project, "rev-parse", "HEAD").stdout.strip()

        base = commit("Setup\n\nTask: none (setup)")
        self.git(self.project, "remote", "add", "origin", str(self.project))
        for reason, expected in (("Task: none (mine)", 0), ("No reason", 1)):
            self.git(self.project, "switch", "-q", "-C", "feature", base)
            head = commit(f"Mine\n\n{reason}")
            self.git(self.project, "switch", "-q", "-C", "main", base)
            commit("Landed by someone else without a reason")
            self.git(self.project, "switch", "-q", "--detach", "main")
            self.git(self.project, "merge", "-q", "--no-ff", "-m", "Merge into main", "feature")
            merged = self.git(self.project, "rev-parse", "HEAD").stdout.strip()
            for event, tip in (("detached", head), ("merged_result", merged), ("merge_train", merged)):
                with self.subTest(event=event, reason=reason):
                    self.git(self.project, "checkout", "-q", tip)
                    result = self.run_gitlab_trace(CI_COMMIT_SHA=tip, CI_PIPELINE_SOURCE="merge_request_event",
                                                   CI_MERGE_REQUEST_DIFF_BASE_SHA=base, CI_MERGE_REQUEST_EVENT_TYPE=event,
                                                   CI_PROJECT_ID="7", CI_MERGE_REQUEST_PROJECT_ID="7",
                                                   CI_MERGE_REQUEST_TARGET_BRANCH_NAME="main" if event == "detached" else "unavailable")
                    self.assertEqual(result.returncode, expected, result.stdout + result.stderr)
                    self.assertNotIn("someone else", result.stdout)
        self.git(self.project, "checkout", "-q", "main")
        result = self.run_gitlab_trace(CI_PIPELINE_SOURCE="push")
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertIn("someone else", result.stdout)


class AdoptionInventoryTests(GeneratorFixture):
    def test_files_that_git_would_ignore_are_named_with_their_rule(self):
        self.repository({".gitignore": "node_modules/\n.claude/\nCLAUDE.md\n.env*\n"})
        plan = self.adopt()["warnings"]
        self.assertEqual(self.adopt("--apply")["warnings"], plan)  # Same answer before and after writing.
        text = "\n".join(plan)
        self.assertIn(".gitignore:2 (.claude/): .claude/agents/reviewer.md, .claude/settings.json", text)
        self.assertIn(".gitignore:3 (CLAUDE.md): CLAUDE.md", text)
        self.assertNotIn(".env.example", text)  # The added section includes it again.
        self.assertEqual(len(plan), 2)
        self.git(self.project, "add", "-A")
        self.git(self.project, "commit", "-qm", "adoption")
        clone = self.base / "clone"
        self.git(self.base, "clone", "-q", str(self.project), str(clone))
        self.assertFalse((clone / "CLAUDE.md").exists())
        # The clone where the files are missing says so, and can write them again.
        value = self.call("update", clone)
        self.assertEqual(value["missing_managed_files"], [".claude/agents/reviewer.md", ".claude/settings.json", "CLAUDE.md"])
        self.assertEqual(self.call("update", clone, "--restore", "CLAUDE.md", "--apply")["files"], ["CLAUDE.md"])
        self.assertEqual((clone / "CLAUDE.md").read_text(), "@AGENTS.md\n")
        # Once tracked, the rule no longer matters.
        self.git(self.project, "add", "-f", "CLAUDE.md", ".claude")
        self.assertEqual(self.update()["warnings"], [])

    def test_a_new_repository_is_checked_against_personal_ignore_rules(self):
        home = self.base / "home"
        (home / ".config/git").mkdir(parents=True)
        (home / ".config/git/ignore").write_text(".claude/\n")
        environment = {**os.environ, "HOME": str(home), "XDG_CONFIG_HOME": str(home / ".config"), "PYTHONDONTWRITEBYTECODE": "1"}
        environment.pop("GIT_CONFIG_GLOBAL", None)
        for arguments, expected in ((["--git"], 1), ([], 0)):  # Without --git there is no repository to judge.
            result = subprocess.run([sys.executable, str(FRAMEWORK), "init", str(self.project), "--name", "Demo", *arguments],
                                    capture_output=True, text=True, env=environment)
            warnings = [text for text in json.loads(result.stdout)["warnings"] if ".claude/settings.json" in text]
            self.assertEqual(len(warnings), expected, result.stdout)

    def test_adoption_leaves_the_output_rules_to_the_project(self):
        for existing in ("custom/\n", None):
            with self.subTest(existing=existing):
                self.project = self.base / ("with" if existing else "without")
                files = {"build/webpack.base.js": "x\n", "dist/app.js": "x\n", "certs/ca.pem": "x\n"}
                self.repository({**files, ".gitignore": existing} if existing else files)
                warning, = self.adopt("--kind", "workspace", "--apply")["warnings"]
                self.assertIn("certs/ca.pem", warning)
                rules = (self.project / ".gitignore").read_text().splitlines()
                for rule in ("dist/", "build/", "coverage/", "node_modules/", ".venv/"):
                    self.assertNotIn(rule, rules)
                for rule in (".project/local/", ".env", "*.key", "repos/"):
                    self.assertIn(rule, rules)
                self.git(self.project, "add", "-A")
                self.git(self.project, "commit", "-qm", "adoption")
                (self.project / "build/webpack.prod.js").write_text("y\n")
                self.assertIn("build/webpack.prod.js", self.git(self.project, "status", "--porcelain").stdout)
                self.assertEqual(self.update()["files"], [])  # The update does not bring the rules back.

    def test_update_keeps_output_rules_that_an_earlier_adoption_added(self):
        self.repository({".gitignore": "custom/\n"})
        self.adopt("--apply")
        full = (PACKAGE / "assets/project/common/.gitignore").read_bytes()
        path, manifest = self.project / ".gitignore", self.project / ".project/template-state.json"
        path.write_bytes(adoption.replace_block(b"custom/\n", full, ".gitignore", append=True))
        state = json.loads(manifest.read_text())
        state["files"][".gitignore"] = adoption.metadata(path.read_bytes(), "block", ".gitignore")
        manifest.write_text(json.dumps(state))
        self.assertEqual(self.update()["files"], [])
        newer = self.newer_skill()
        template = newer / "assets/project/common/.gitignore"
        template.write_text(template.read_text() + "*.p12\n")
        self.update("--apply", skill=newer)
        rules = path.read_text().splitlines()
        self.assertIn("node_modules/", rules)
        self.assertIn("*.p12", rules)

    def test_names_that_differ_only_by_case(self):
        variants = adoption.case_variants(["README.md", "AGENTS.md", "docs/INDEX.md", "docs/GUIDE.md", "scripts/a.py"],
                                          ["readme.md", "AGENTS.md", "agents.md", "docs", "docs/index.md", "Scripts", "Scripts/a.py"])
        self.assertEqual(variants, {"README.md": "readme.md", "docs/INDEX.md": "docs/index.md", "scripts": "Scripts"})
        self.repository({"readme.md": "# App\n", "docs/index.md": "# Home\n"})
        value = self.adopt("--apply")
        names = [path.relative_to(self.project).as_posix() for path in self.project.rglob("*.md")]
        self.assertEqual([name for name in names if name.lower() in ("readme.md", "docs/index.md")].count("readme.md"), 1)
        self.assertNotIn("README.md", names)
        self.assertNotIn("docs/INDEX.md", names)
        self.assertEqual((self.project / "docs/index.md").read_text(), "# Home\n")
        self.assertTrue((self.project / "readme.md").read_text().startswith("# App\n"))
        self.assertIn(BEGIN, (self.project / "readme.md").read_text())
        self.assertTrue(any("git mv docs/index.md docs/INDEX.md" in note for note in value["adoption"]["notes"]))
        value = self.update()
        self.assertEqual((value["files"], value["missing_managed_files"]), ([], []))

    def test_instructions_with_another_case_stop_adoption_before_writes(self):
        self.repository({"agents.md": "Regole\n", "Docs/note.md": "x\n"})
        before = self.snapshot()
        value = self.adopt("--apply", expected=2)
        self.assertEqual((value["status"], value["files"]), ("conflict", ["Docs", "agents.md"]))
        self.assertIn("git mv agents.md AGENTS.md", value["obstacles"]["agents.md"])
        self.assertEqual(self.snapshot(), before)

    def test_existing_documentation_is_listed_in_the_generated_index(self):
        self.repository({
            "README.md": "# App\n", "docs/api.md": "---\ntitle: ignored\n---\n\n```sh\n# not a title\n```\n\n## API | [v2](x) <b>\n",
            "docs/guida uso.md": "Guida all'uso\n=============\n", "packages/web/README.md": "no heading\n",
            "packages/web/AGENTS.md": "# Rules\n", "notes/front.md": "---\ntitle: \"From matter\"\n---\ntext\n",
            "vendor/lib/README.md": "# Vendor\n", "node_modules/x/README.md": "# Module\n", ".github/ISSUE.md": "# Template\n",
        })
        value = self.adopt("--apply")
        index = (self.project / "docs/INDEX.md").read_text()
        rows = [line for line in index.splitlines() if line.startswith("| [") and ("api" in line or ".md](" in line and "../" in line or "guida" in line)]
        self.assertEqual(rows, [
            "| [docs/api.md](api.md) | API \\| v2 &lt;b> |",
            "| [docs/guida uso.md](guida%20uso.md) | Guida all'uso |",
            "| [notes/front.md](../notes/front.md) | From matter |",
            "| [packages/web/README.md](../packages/web/README.md) |  |"])
        self.assertNotIn("existing documents -->", index)
        self.assertEqual(value["adoption"]["nested_instructions"], ["packages/web/AGENTS.md"])
        self.assertEqual(self.update()["files"], [])

    def test_document_table_is_capped_and_an_existing_index_is_preserved(self):
        self.repository({f"docs/note-{number:02}.md": f"# Note {number}\n" for number in range(45)})
        self.adopt("--apply")
        index = (self.project / "docs/INDEX.md").read_text()
        self.assertEqual(sum("](note-" in line for line in index.splitlines()), 40)
        self.assertIn("5 more Markdown files are not listed here.", index)
        self.project = self.base / "indexed"
        self.repository({"docs/INDEX.md": "# Ours\n", "docs/a.md": "# A\n"})
        self.adopt("--apply")
        self.assertEqual((self.project / "docs/INDEX.md").read_text(), "# Ours\n")
        self.project = self.base / "new"
        self.create()
        self.assertNotIn("existing documents", (self.project / "docs/INDEX.md").read_text().lower())

    def test_the_table_replaces_the_marker_line(self):
        self.repository({"docs/a.md": "# A\n"})
        listed = adoption.list_documents(b"Top\n\n<!-- existing documents -->\n\nEnd\n", self.project, ["docs/a.md"])
        self.assertEqual(listed.decode(), "Top\n\nFound during setup, not checked against the code yet.\n\n"
                                           "| Existing document | First heading |\n| --- | --- |\n| [docs/a.md](a.md) | A |\n\nEnd\n")
        self.assertEqual(adoption.list_documents(b"Top\n\n<!-- existing documents -->\n\nEnd\n", self.project, []), b"Top\n\nEnd\n")
        self.assertEqual(adoption.shown(os.fsdecode(b"caf\xe9.md")), "caf\N{REPLACEMENT CHARACTER}.md")

    def test_inventory_sees_past_a_huge_directory_and_says_when_it_stops(self):
        files = {"services/api/go.mod": "module x\n", "services/api/AGENTS.md": "x\n", "web/package.json": "{}\n"}
        self.repository({**files, **{f"data/{number:04}/x.txt": "x" for number in range(1100)}})
        value = self.adopt()["adoption"]
        self.assertEqual(value["manifests_found"], ["services/api/go.mod", "web/package.json"])
        self.assertEqual((value["nested_instructions"], value["inventory_truncated"]), (["services/api/AGENTS.md"], False))
        self.assertIn("nested_instructions", self.adopt("--kind", "component")["adoption"])
        shutil.rmtree(self.project / ".git")  # Without Git the walk is bounded, nearest directories first.
        value = self.adopt()["adoption"]
        self.assertEqual(value["manifests_found"], ["web/package.json"])
        self.assertTrue(value["inventory_truncated"])

    def test_adopted_readme_gets_directions_for_people(self):
        self.repository({"README.md": "# App\n\nSetup.\n"})
        self.adopt("--apply")
        text = (self.project / "README.md").read_text()
        self.assertTrue(text.startswith("# App\n\nSetup.\n"))
        section = text.split(BEGIN)[1]
        for expected in ("project.py report", "docs/INDEX.md", "AGENTS.md", "tracker"):
            self.assertIn(expected, section)
        self.assertNotIn("docs/decisions/", section)
        self.assertEqual(sum(line.startswith("- ") for line in section.splitlines()), 4)

    def test_a_readme_in_another_format_does_not_get_a_competitor(self):
        for name in ("README.rst", "readme.txt", "README"):
            with self.subTest(name=name):
                self.project = self.base / name.replace(".", "-")
                self.repository({name: "App\n===\n"})
                for arguments in ([], ["--apply"]):
                    value = self.adopt(*arguments)
                    warning, = value["warnings"]
                    for expected in (name, "project.py report", "docs/INDEX.md", "AGENTS.md"):
                        self.assertIn(expected, warning)
                    self.assertNotIn("README.md", value["files"])
                self.git(self.project, "add", "-A")
                self.git(self.project, "commit", "-qm", "adoption")
                # The next update does not bring the second README either, and does not call it missing.
                value = self.update("--apply")
                self.assertEqual((value["files"], value["missing_managed_files"], value["warnings"]), ([], [], []))
                self.assertFalse((self.project / "README.md").exists())
                self.assertEqual((self.project / name).read_text(), "App\n===\n")
        self.project = self.base / "both"
        self.repository({"README.rst": "App\n", "README.md": "# App\n"})
        self.adopt("--apply")
        self.assertIn(BEGIN, (self.project / "README.md").read_text())

    def test_new_readme_shows_its_gaps_to_readers_and_to_doctor(self):
        for options, gaps, linked in ((["--tracker", "jira"], 3, False), (["--tracker", "github"], 2, True),
                                      (["--provider", "gitlab", "--tracker", "jira"], 3, False)):
            with self.subTest(options=options):
                self.project = self.base / f"gaps-{'-'.join(options).replace('--', '')}"
                self.call("init", self.project, "--name", "Shop", "--default-branch", "main", *options, "--git", "--apply")
                warnings = json.loads(run(self.project / "scripts/project.py", "doctor").stdout)["warnings"]
                self.assertTrue(any(f"README.md ({gaps})" in warning for warning in warnings), warnings)
                self.assertFalse([warning for warning in warnings if "Broken links" in warning], warnings)
                text = (self.project / "README.md").read_text()
                self.assertEqual((text.count("_Not written yet"), "[Issues](../../issues)" in text), (gaps, linked))

    def test_documents_found_at_adoption_are_marked_as_unchecked(self):
        note = "Found during setup, not checked against the code yet."
        for files, expected in (({"docs/api.md": "# API\n"}, True), ({}, False)):
            self.project = self.base / f"documents-{expected}"
            self.repository(files)
            self.adopt("--apply")
            index = (self.project / "docs/INDEX.md").read_text()
            self.assertEqual(note + "\n\n| Existing document |" in index, expected)
            self.assertEqual(note in index, expected)

    def test_work_already_in_the_checkout_is_named_before_the_setup_commit(self):
        self.repository({"b.py": "value = 2\n"})
        self.assertEqual(self.adopt()["warnings"], [])
        (self.project / "app.py").write_text("value = 3\n")
        (self.project / "drafts").mkdir()
        (self.project / "drafts/new idea.py").write_text("x\n")
        plan = self.adopt()["warnings"]
        self.assertEqual(plan, ["This checkout already has 1 edited and 1 untracked file: app.py, drafts/new idea.py. "
                                "Keep them out of the setup commit: tracking starts there and does not check it."])
        self.assertEqual(self.adopt("--apply")["warnings"], plan)  # The files just written are not listed.
        self.git(self.project, "stash", "push", "-qu", "app.py", "drafts")
        # Nothing but the setup is waiting for its commit: the generated files are not someone's work.
        self.assertEqual(self.update()["warnings"], [])
        self.git(self.project, "add", "-A")
        self.git(self.project, "commit", "-qm", "setup")
        self.assertEqual(self.update()["warnings"], [])
        self.git(self.project, "mv", "app.py", "main.py")
        for number in range(8):
            (self.project / f"new-{number}.txt").write_text("x\n")
        (self.project / "AGENTS.md").write_text("Rules\n" + (self.project / "AGENTS.md").read_text())
        for arguments in ([], ["--apply"]):
            warning, = self.update(*arguments)["warnings"]
            self.assertIn("has 3 edited and 8 untracked files: AGENTS.md, app.py, main.py, new-0.txt", warning)
            self.assertTrue(warning.endswith("new-4.txt and 3 more. Keep them out of the update commit."), warning)
        # A project from 1.x starts tracking with this update.
        self.git(self.project, "reset", "-q", "--hard")
        self.git(self.project, "clean", "-qfd")
        self.git(self.project, "rm", "-q", "scripts/project_history.py")
        path = self.project / ".project/template-state.json"
        state = json.loads(path.read_text())
        del state["files"]["scripts/project_history.py"]
        path.write_text(json.dumps(state))
        self.git(self.project, "commit", "-qam", "as in 1.3")
        (self.project / "new.txt").write_text("x\n")
        self.assertIn("1 untracked file: new.txt. Keep it out of the update commit: tracking starts there and does not check it.",
                      self.update()["warnings"][0])

    def test_uncommitted_edits_in_a_file_that_the_setup_changes_are_to_be_committed_first(self):
        self.repository({"AGENTS.md": "Rules\n", "readme.md": "# App\n", "docs/INDEX.md": "# Ours\n"})
        for name in ("AGENTS.md", "readme.md", "docs/INDEX.md", "app.py"):
            with (self.project / name).open("a") as stream:
                stream.write("more\n")
        (self.project / "CLAUDE.md").write_text("Notes\n")  # Never committed: the same problem.
        mixed, separate = self.adopt()["warnings"]
        self.assertEqual(mixed, "AGENTS.md, readme.md, CLAUDE.md: changes that are not committed yet would be mixed with "
                                "those of the setup. Commit them first.")
        self.assertIn("has 2 edited files: app.py, docs/INDEX.md. Keep them out of the setup commit", separate)
        self.git(self.project, "add", "-A")
        self.git(self.project, "commit", "-qm", "own work")
        self.assertEqual(self.adopt("--apply")["warnings"], [])
        self.git(self.project, "add", "-A")
        self.git(self.project, "commit", "-qm", "setup")
        (self.project / "AGENTS.md").write_text("Added\n" + (self.project / "AGENTS.md").read_text())
        newer = self.newer_skill()
        base.add_rule(newer / "assets/project/common/AGENTS.md.tmpl", "- New rule.\n")
        warnings = self.update(skill=newer)["warnings"]
        self.assertIn("AGENTS.md: changes that are not committed yet would be mixed with those of the update.", warnings[0])
        self.assertNotIn("Keep it out", " ".join(warnings))

    def test_a_conflict_resolved_by_hand_belongs_to_the_update_commit(self):
        self.repository({"AGENTS.md": "Rules\n"})
        self.adopt("--apply")
        path = self.project / "AGENTS.md"
        original = path.read_text()
        path.write_text(original.replace("## Shared workflow\n", "## Shared workflow\n\nOur rule.\n"))
        self.git(self.project, "add", "-A")
        self.git(self.project, "commit", "-qm", "setup")
        newer = self.newer_skill()
        base.add_rule(newer / "assets/project/common/AGENTS.md.tmpl", "- New rule.\n")
        self.assertIn("AGENTS.md", json.dumps(self.update(skill=newer, expected=2)))
        fresh = self.base / "fresh"
        self.assertEqual(run(newer / "scripts/framework.py", "init", fresh, "--name", "X", "--git", "--apply").returncode, 0)
        section = (fresh / "AGENTS.md").read_text().split(BEGIN)[1]
        path.write_text(original.split(BEGIN)[0] + "Our rule.\n" + BEGIN + section)
        self.assertNotIn("Keep it out", " ".join(self.update(skill=newer)["warnings"]))
        path.write_text(original + "One more line.\n")  # Not a resolution: the section is the old one.
        self.assertIn("AGENTS.md", " ".join(self.update(skill=newer)["warnings"]))

    def test_untracked_files_hidden_by_the_added_rules_are_named(self):
        self.repository({".gitignore": "vendor/\n"})
        for name in ("docs/pitch.key", "deploy/.env.staging.sample", "vendor/lib/test.pem", "plan.txt"):
            (self.project / name).parent.mkdir(parents=True, exist_ok=True)
            (self.project / name).write_text("x\n")
        nested = self.project / "repos/app"  # Hidden on purpose: it is not a file that this repository could commit.
        nested.mkdir(parents=True)
        self.git(nested, "init", "-q")
        (nested / "a.txt").write_text("x\n")
        self.git(nested, "add", "-A")
        self.git(nested, "commit", "-qm", "app")
        plan = self.adopt("--kind", "workspace")["warnings"]
        self.assertEqual(self.adopt("--kind", "workspace", "--apply")["warnings"], plan)
        hidden, = [text for text in plan if "hide untracked files" in text]
        self.assertIn(": deploy/.env.staging.sample, docs/pitch.key. ", hidden)
        self.assertIn("no secret", hidden)
        shown = self.git(self.project, "status", "--porcelain", "-uall").stdout
        self.assertIn("plan.txt", shown)
        self.assertNotIn("pitch.key", shown)

    def test_a_utf16_file_is_refused_instead_of_getting_a_section_in_another_encoding(self):
        self.repository()
        readme = self.project / "README.md"
        for encoding in ("utf-16-le", "utf-16-be"):
            readme.write_bytes("\ufeff# Progetto\r\n".encode(encoding))
            before = self.snapshot()
            message = self.adopt("--apply", expected=2)["message"]
            self.assertIn("README.md is saved as UTF-16", message)
            self.assertEqual(self.snapshot(), before)

    def test_new_projects_require_a_reason_and_adopted_ones_only_report(self):
        self.create()
        self.assertEqual(self.config()["tracking"], {"mode": "required", "accept_pull_requests": True, "since": "", "explained": []})
        self.assertFalse((self.project / "openspec").exists())
        self.assertEqual({path.name for path in (self.project / "docs").iterdir()}, {"INDEX.md", "GUIDE.md"})
        self.project = self.base / "legacy"
        self.repository({"openspec/config.yaml": "schema: custom\n"})
        self.adopt("--apply")
        self.assertEqual(self.config()["tracking"]["mode"], "report")
        self.assertEqual((self.project / "openspec/config.yaml").read_text(), "schema: custom\n")
        review = json.loads((self.project / ".project/adoption.json").read_text())["review"]
        self.assertTrue(any("OpenSpec" in line and "update DIRECTORY --openspec" in line for line in review))
        self.assertTrue(any("approve its hook in /hooks" in line for line in review))


class OpenSpecTests(GeneratorFixture):
    FILES = [".project/dependencies.json", ".project/tooling/openspec-config.yaml", ".project/tooling/package-lock.json",
             ".project/tooling/package.json"]

    def present(self):
        return [name for name in self.FILES if (self.project / name).is_file()]

    def project_command(self, *arguments, expected=0):
        result = run(self.project / "scripts/project.py", *arguments)
        self.assertEqual(result.returncode, expected, result.stdout + result.stderr)
        return json.loads(result.stdout)

    def test_a_default_project_has_no_trace_of_the_optional_tool(self):
        self.create()
        self.assertEqual((self.present(), (self.project / ".project/tooling").exists()), ([], False))
        self.assertNotIn("OpenSpec", " ".join(self.project_command("doctor")["warnings"]))
        inventory = json.dumps(self.project_command("preflight", "--session", "a")["tools"]).lower()
        for word in ("openspec", "node", "npm"):
            self.assertNotIn(word, inventory)
        self.assertEqual(self.project_command("openspec", expected=2)["message"],
                         "OpenSpec is not set up here. Run framework.py update <directory> --openspec from the skill.")
        # A project that runs its own OpenSpec is not told to use a command that cannot work here.
        (self.project / "openspec/changes").mkdir(parents=True)
        value = self.project_command("doctor")
        self.assertTrue(value["openspec_in_use"])
        self.assertNotIn("OpenSpec", " ".join(value["warnings"]))

    def test_the_option_works_at_setup_and_is_remembered(self):
        self.create(openspec=True)
        self.assertEqual(self.present(), self.FILES)
        self.assertEqual(self.project_command("openspec")["status"], "plan")
        self.assertIn("node", self.project_command("preflight", "--session", "a")["tools"])
        self.assertEqual(self.call("init", self.project, "--name", "Progetto demo", "--openspec")["missing_managed_files"], [])
        value = self.update("--apply")
        self.assertEqual((value["files"], value["missing_managed_files"], self.present()), ([], [], self.FILES))

    def test_the_option_works_later_and_the_files_then_follow_the_standard(self):
        self.create()
        self.assertIn("update DIRECTORY --openspec",
                      self.call("init", self.project, "--name", "Progetto demo", "--openspec", expected=2)["message"])
        self.assertEqual(self.update()["files"], [])
        self.assertEqual(self.update("--openspec")["files"], self.FILES)
        self.assertEqual(self.present(), [])
        self.update("--openspec", "--apply")
        self.assertEqual(self.project_command("openspec")["status"], "plan")
        newer = self.newer_skill()
        template = newer / "assets/project/common/.project/tooling/openspec-config.yaml"
        template.write_text(template.read_text() + "# later release\n")
        self.assertEqual(self.update("--apply", skill=newer)["files"], [".project/tooling/openspec-config.yaml"])
        # One lost file is named, and the option writes it again.
        (self.project / ".project/tooling/package.json").unlink()
        self.assertEqual(self.update(skill=newer)["missing_managed_files"], [".project/tooling/package.json"])
        self.assertIn("--openspec", self.project_command("openspec", expected=2)["message"])
        self.assertEqual(self.update("--openspec", "--apply", skill=newer)["files"], [".project/tooling/package.json"])
        # Deleting all of them is how a project leaves the tool.
        for name in self.FILES:
            (self.project / name).unlink()
        value = self.update("--apply", skill=newer)
        self.assertEqual((value["files"], value["missing_managed_files"]), ([], []))
        self.assertEqual(self.call("init", self.project, "--name", "Progetto demo", skill=newer)["missing_managed_files"], [])
        self.assertEqual(self.update("--openspec", "--apply", skill=newer)["files"], self.FILES)

    def test_a_project_from_1x_keeps_its_files_without_a_conflict(self):
        self.create(openspec=True)
        path = self.project / ".project/template-state.json"
        state = json.loads(path.read_text())
        # Until 1.3 the configuration was written directly, and nobody chose the tool.
        config = self.project / "openspec/config.yaml"
        config.parent.mkdir()
        (self.project / ".project/tooling/openspec-config.yaml").replace(config)
        state["files"]["openspec/config.yaml"] = {**state["files"].pop(".project/tooling/openspec-config.yaml"), "ownership": "project"}
        codex = self.project / ".codex/config.toml"
        codex.write_text("[features]\nhooks = true\n")
        state["files"][".codex/config.toml"] = adoption.metadata(codex.read_bytes(), "project", ".codex/config.toml")
        state["template_version"] = "1.3.0"
        path.write_text(json.dumps(state))
        before = config.read_bytes()
        value = self.update("--apply")
        self.assertEqual((value["status"], value["files"]), ("updated", [".project/tooling/openspec-config.yaml"]))
        self.assertEqual((self.present(), config.read_bytes()), (self.FILES, before))
        self.assertEqual(codex.read_text(), "[features]\nhooks = true\n")  # No longer distributed, never removed.

    def test_a_component_refuses_the_option(self):
        for arguments in (["init", self.project, "--name", "Demo", "--kind", "component"], ["update", self.project]):
            self.assertIn("in the workspace", self.call(*arguments, "--openspec", expected=2)["message"])
            self.call("init", self.project, "--name", "Demo", "--kind", "component", "--apply")


class PlanSafetyTests(GeneratorFixture):
    def test_paths_that_cannot_be_written_stop_the_plan(self):
        self.repository({"docs": "a file named docs\n"})
        (self.project / "CLAUDE.md").mkdir()
        before = self.snapshot()
        for arguments in ([], ["--apply"]):
            value = self.adopt(*arguments, expected=2)
            self.assertEqual((value["status"], value["writes"]), ("conflict", 0))
            self.assertEqual(value["files"], ["CLAUDE.md", "docs"])
            self.assertIn("needs a directory", value["obstacles"]["docs"])
            self.assertTrue(value["next"])
        self.assertEqual(self.snapshot(), before)

    @unittest.skipIf(os.name == "nt" or not getattr(os, "geteuid", lambda: 1)(), "needs POSIX permissions and a normal user")
    def test_a_directory_without_write_permission_stops_the_plan(self):
        self.repository({"scripts/run.sh": "true\n"})
        before = self.snapshot()
        (self.project / "scripts").chmod(0o555)
        try:
            value = self.adopt("--apply", expected=2)
        finally:
            (self.project / "scripts").chmod(0o755)
        self.assertIn("No permission", " ".join(value["obstacles"].values()))
        self.assertEqual(self.snapshot(), before)

    def test_paths_that_git_records_differently_from_the_disk_stop_the_plan(self):
        wiki = self.project = self.base / "wiki"
        self.repository({"home.md": "# Home\n"})
        source = self.project = self.base / "source"
        self.repository({"AGENTS.md": "Rules\n", ".claude/settings.json": "{}\n", ".github/workflows/ci.yml": "name: team ci\n",
                         "docs/INDEX.md": "Ours\n"})
        self.git(source, "switch", "-qc", "link")
        target = self.base / "target"
        target.write_bytes(b"AGENTS.md")
        link = self.git(source, "hash-object", "-w", "--no-filters", str(target)).stdout.strip()
        self.git(source, "update-index", "--add", "--cacheinfo", f"120000,{link},CLAUDE.md")
        self.git(source, "commit", "-qm", "link")
        self.git(source, "reset", "-q", "--hard")
        self.git(source, "switch", "-qc", "submodule", "main")
        self.git(source, "rm", "-rq", "docs")
        self.git(source, "-c", "protocol.file.allow=always", "submodule", "--quiet", "add", str(wiki), "docs")
        self.git(source, "commit", "-qm", "submodule")
        cases = {
            "link": (["-c", "core.symlinks=false"], {"CLAUDE.md": "git rm --cached CLAUDE.md"}),
            "main": (["--sparse"], dict.fromkeys([".claude/settings.json", ".github/workflows/ci.yml", "docs/INDEX.md"],
                                                 "git sparse-checkout disable")),
            "submodule": ([], {"docs": "submodule"}),
        }
        for branch, (options, expected) in cases.items():
            with self.subTest(branch):
                self.project = self.base / branch
                self.git(self.base, "clone", "-q", *options, "-b", branch, str(source), str(self.project))
                before = self.snapshot()
                for arguments in ([], ["--apply"]):
                    value = self.adopt(*arguments, expected=2)
                    self.assertEqual((value["status"], value["files"]), ("conflict", sorted(expected)))
                    for path, reason in expected.items():
                        self.assertIn(reason, value["obstacles"][path])
                self.assertEqual(self.snapshot(), before)
        # Following the advice makes it a file for everyone. Where links work, replacing one on disk is enough.
        self.project = self.base / "link"
        self.git(self.project, "config", "core.symlinks", "true")
        self.assertEqual(self.adopt()["status"], "plan")
        self.git(self.project, "config", "core.symlinks", "false")
        self.git(self.project, "rm", "-q", "--cached", "CLAUDE.md")
        (self.project / "CLAUDE.md").unlink()
        self.adopt("--apply")
        self.git(self.project, "add", "-A")
        self.assertTrue(self.git(self.project, "ls-files", "-s", "CLAUDE.md").stdout.startswith("100644"))

    def test_update_does_not_call_deleted_what_a_sparse_checkout_leaves_out(self):
        self.create()
        self.commit()
        source, name = self.project, ".project/WORKFLOW.md"
        self.project = self.base / "sparse"
        self.git(self.base, "clone", "-q", str(source), str(self.project))
        self.git(self.project, "sparse-checkout", "set", "--no-cone", "/*", "!/" + name)
        self.assertFalse((self.project / name).exists())
        newer = self.newer_skill()
        template = newer / "assets/project/common" / name
        template.write_text(template.read_text() + "New.\n")
        for arguments in ([], ["--restore", name]):
            value = self.update("--apply", *arguments, skill=newer, expected=2)
            self.assertEqual(value["files"], [name])
            self.assertIn("sparse", value["diffs"][name])
            self.assertNotIn("deleted", value["diffs"][name])
        self.assertEqual(self.git(self.project, "status", "--porcelain").stdout, "")

    def test_an_edit_saved_while_the_plan_is_prepared_is_never_overwritten(self):
        self.repository({"AGENTS.md": "Rules\n"})
        path = self.project / "AGENTS.md"

        def interfering(module):
            look = module.unsaved_work

            def edit(*arguments):
                with path.open("a") as stream:
                    stream.write("Saved meanwhile\n")
                return look(*arguments)
            return mock.patch.object(module, "unsaved_work", side_effect=edit)

        newer = self.newer_skill()
        base.add_rule(newer / "assets/project/common/AGENTS.md.tmpl", "- New rule.\n")
        setup = ["init", self.project, "--name", "Legacy", "--adopt", "--apply"]
        for skill, arguments in ((PACKAGE, setup), (newer, ["update", self.project, "--apply"])):
            module = self.module(skill)
            before = self.snapshot()
            with interfering(module), self.assertRaisesRegex(module.Problem, "AGENTS.md.*Nothing was written"):
                self.main(module, *arguments)
            after = self.snapshot()
            self.assertEqual(after.pop("AGENTS.md"), before.pop("AGENTS.md") + b"Saved meanwhile\n")
            self.assertEqual(after, before)
            self.assertEqual(self.main(module, *arguments)[0], 0)  # Nothing is left that would block the next run.
            self.assertIn("Saved meanwhile", path.read_text())

    def test_an_edit_saved_while_other_planned_files_are_written_survives(self):
        self.repository({"AGENTS.md": "Rules\n"})
        path = self.project / "AGENTS.md"
        module = self.module()
        replace = os.replace

        def save_edit(source, destination):
            replace(source, destination)
            if Path(destination) == self.project.resolve() / ".claude/settings.json":
                path.write_bytes(b"New rules\n")

        with mock.patch.object(module.os, "replace", side_effect=save_edit):
            code, result = self.main(module, "init", self.project, "--name", "Legacy", "--adopt", "--apply")
        self.assertEqual((code, result["status"]), (2, "interrupted"))
        self.assertEqual(path.read_bytes(), b"New rules\n")
        self.assertIn("AGENTS.md", self.call("recover", self.project, "--apply", expected=2)["files"])

    def killed(self, writes, *arguments):
        """Run the generator and end the process, without any cleanup, at the given replacement of a file."""
        script = ("import os, runpy, sys\n"
                  "replace, left = os.replace, [int(sys.argv.pop(1))]\n"
                  "def stop(*paths):\n"
                  "    left[0] -= 1\n"
                  "    replace(*paths) if left[0] else os._exit(9)\n"
                  "os.replace = stop\n"
                  "sys.path.insert(0, os.path.dirname(sys.argv[1]))\n"
                  "runpy.run_path(sys.argv.pop(1), run_name='__main__')\n")
        result = subprocess.run([sys.executable, "-c", script, str(writes), str(FRAMEWORK), *map(str, arguments)],
                                capture_output=True, text=True, env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"})
        self.assertEqual(result.returncode, 9, result.stdout + result.stderr)

    def test_a_killed_run_offers_git_no_journal_and_recovery_removes_its_leftovers(self):
        for kind in ("single", "component"):
            with self.subTest(kind=kind):
                self.project = self.base / kind
                self.repository({".framework-notes": "mine\n", "AGENTS.md": "Rules\n"})
                self.killed(5, "init", self.project, "--name", "Legacy", "--kind", kind, "--adopt", "--apply")
                self.assertTrue((self.project / ".project/local/framework-pending.json").is_file())
                status = self.git(self.project, "status", "--porcelain", "-uall").stdout
                self.assertNotIn(".project/local", status)
                self.assertIn(".framework-", status)
                self.call("recover", self.project)
                self.assertEqual(self.git(self.project, "status", "--porcelain", "-uall").stdout, status)
                self.call("recover", self.project, "--apply")
                self.assertEqual([path.name for path in self.project.rglob(".framework-*")], [".framework-notes"])
                self.assertFalse((self.project / ".project/local").exists())

    def test_the_journal_of_a_component_with_earlier_suggestions_stays_out_of_git(self):
        self.repository()
        self.call("init", self.project, "--name", "Demo", "--kind", "component", "--adopt", "--apply")
        self.commit()
        ignore = self.project / ".project/local/update/.gitignore"
        ignore.parent.mkdir(parents=True)
        ignore.write_text("*\n")
        url = "https://github.com/team/workspace"
        self.killed(3, "update", self.project, "--workspace-url", url, "--apply")
        self.assertNotIn(".project/local", self.git(self.project, "status", "--porcelain", "-uall").stdout)
        self.call("recover", self.project, "--apply")
        self.assertEqual([path.name for path in (self.project / ".project/local").iterdir()], ["update"])

    def test_recovery_keeps_unrelated_temporary_files_and_an_edited_ignore_file(self):
        self.repository({".framework-notes.tmp": "notes\n"})
        self.killed(5, "init", self.project, "--name", "Legacy", "--adopt", "--apply")
        ignore = self.project / framework.PENDING_IGNORE
        ignore.write_bytes(b"*\n# Keep this rule\n")
        self.call("recover", self.project, "--apply")
        self.assertEqual(sorted(self.project.rglob(".framework-*.tmp")), [self.project / ".framework-notes.tmp"])
        self.assertEqual(ignore.read_bytes(), b"*\n# Keep this rule\n")

    def test_an_existing_ignore_file_must_keep_the_journal_out_of_git(self):
        self.repository({framework.PENDING_IGNORE: "logs/\n"})
        before = self.snapshot()
        for options in ([], ["--apply"]):
            problem = self.adopt(*options, expected=2)
            self.assertIn(framework.PENDING, problem["message"])
            self.assertEqual(self.snapshot(), before)
        ignore = self.project / framework.PENDING_IGNORE
        ignore.write_bytes(b"logs/\nframework-pending.json\n")
        self.adopt("--apply")
        self.assertEqual(ignore.read_bytes(), b"logs/\nframework-pending.json\n")

    def test_the_keyboard_interruption_is_reported_like_any_other(self):
        module = self.module()
        arguments = ["init", self.project, "--name", "Demo", "--apply"]
        with mock.patch.object(module, "render", side_effect=KeyboardInterrupt), \
                self.assertRaisesRegex(module.Problem, "keyboard"):
            self.main(module, *arguments)
        write = module.write_atomic

        def interrupt(path, data, **options):
            if path.name == "project.py":
                raise KeyboardInterrupt
            return write(path, data, **options)

        with mock.patch.object(module, "write_atomic", side_effect=interrupt):
            code, value = self.main(module, *arguments)
        self.assertEqual((code, value["status"]), (2, "interrupted"))
        self.assertIn("keyboard", value["message"])
        self.assertIn("scripts/project.py", value["not_written"])
        self.assertIn("recover", value["next"])

    def test_update_and_recover_check_the_same_obstacles(self):
        self.create()
        shutil.rmtree(self.project / "docs")
        (self.project / "docs").write_text("x")
        newer = self.newer_skill()
        (newer / "assets/project/common/docs/NEW.md").write_text("new\n")
        value = self.update("--apply", skill=newer, expected=2)
        self.assertEqual(value["files"], ["docs"])
        self.assertFalse((self.project / ".project/local/framework-pending.json").exists())

    def test_interrupted_apply_says_what_was_written_and_how_to_finish(self):
        module = self.module()
        write = module.write_atomic

        def fail(path, data, **options):
            if path.name == "project.py":
                raise OSError("disk full")
            return write(path, data, **options)

        with mock.patch.object(module, "write_atomic", side_effect=fail):
            code, value = self.main(module, "init", self.project, "--name", "Demo", "--git", "--apply")
            self.assertEqual((code, value["status"]), (2, "interrupted"))
            self.assertIn("disk full", value["message"])
            self.assertIn("AGENTS.md", value["written"])
            self.assertIn("scripts/project.py", value["not_written"])
            self.assertIn("recover", value["next"])
            self.assertEqual(self.main(module, "recover", self.project, "--apply")[1]["status"], "interrupted")
        # A path blocked afterwards is reported before recovery writes anything.
        shutil.rmtree(self.project / "scripts")
        (self.project / "scripts").write_text("x")
        self.assertEqual(self.call("recover", self.project, "--apply", expected=2)["files"], ["scripts"])
        (self.project / "scripts").unlink()
        self.assertEqual(self.call("recover", self.project, "--apply")["status"], "recovered")
        self.assertTrue((self.project / ".git").is_dir())

    def test_output_is_utf8_even_when_the_terminal_is_not(self):
        for encoding in ("cp1252", "ascii"):
            with self.subTest(encoding=encoding):
                target = self.base / encoding
                result = subprocess.run([sys.executable, str(FRAMEWORK), "init", str(target), "--name", "Проект — Città",
                                         "--slug", "proekt", "--apply"], capture_output=True,
                                        env={**os.environ, "PYTHONIOENCODING": encoding, "PYTHONDONTWRITEBYTECODE": "1"})
                self.assertEqual(result.returncode, 0, result.stdout)
                value = json.loads(result.stdout.decode("utf-8"))
                self.assertEqual((value["status"], value["options"]["name"]), ("created", "Проект — Città"))

    def test_git_output_does_not_depend_on_the_locale(self):
        self.project = self.base / "Città"
        self.repository(branch="novità")
        result = subprocess.run([sys.executable, str(FRAMEWORK), "init", str(self.project), "--name", "Demo", "--adopt", "--apply"],
                                capture_output=True, env={**os.environ, "LC_ALL": "C", "PYTHONUTF8": "0",
                                                          "PYTHONCOERCECLOCALE": "0", "PYTHONDONTWRITEBYTECODE": "1"})
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(json.loads(result.stdout)["options"]["default_branch"], "novità")
        self.assertEqual(self.config()["default_branch"], "novità")

    def test_slug_is_readable_and_a_repeated_run_keeps_the_saved_one(self):
        value = self.call("init", self.project, "--name", "Città Però", "--apply")
        self.assertEqual((value["options"]["slug"], value["warnings"]), ("citta-pero", []))
        manifest = self.project / ".project/template-state.json"
        state = json.loads(manifest.read_text())
        state["answers"]["slug"] = "citt-per"  # As derived by earlier versions.
        manifest.write_text(json.dumps(state))
        self.assertEqual(self.call("init", self.project, "--name", "Città Però")["status"], "already_initialized")
        self.assertIn("--slug", self.call("init", self.base / "ø", "--name", "Smørrebrød")["warnings"][0])
        self.assertIn("--slug", self.call("init", self.base / "jp", "--name", "プロジェクト", expected=2)["message"])

    def test_refusals_name_the_cause_and_the_next_step(self):
        self.create()
        message = self.call("init", self.project, "--name", "Progetto demo", "--tracker", "github", expected=2)["message"]
        self.assertIn("tracker is 'jira', requested 'github'", message)
        self.project = self.base / "commented"
        self.repository({".claude/settings.json": "{\n  // team rules\n}\n"})
        self.assertIn(".claude/settings.json", self.adopt(expected=2)["message"])
        self.project = self.base / "linked"
        self.repository({"AGENTS.md": "Rules\n"})
        (self.project / "CLAUDE.md").symlink_to("AGENTS.md")
        self.assertIn("@AGENTS.md", self.adopt(expected=2)["message"])
        self.project = self.base / "reserved"
        self.repository({"docs/GUIDE.md": "Our guide\n"})
        self.assertIn("move or rename", self.adopt(expected=2)["next"])


class UpdateTests(GeneratorFixture):
    def test_removed_section_blocks_nothing_until_the_standard_changes_it(self):
        self.repository({"AGENTS.md": "Rules\n"})
        self.adopt("--apply")
        path = self.project / "AGENTS.md"
        path.write_text("Rules\n")
        value = self.update("--apply")
        self.assertEqual(value["status"], "updated")
        self.assertIn("AGENTS.md was removed", value["warnings"][-1])
        newer = self.newer_skill()
        base.add_rule(newer / "assets/project/common/AGENTS.md.tmpl", "- New rule.\n")
        value = self.update(skill=newer, expected=2)
        self.assertEqual(value["files"], ["AGENTS.md"])
        self.assertIn("--keep", value["diffs"]["AGENTS.md"])
        restored = self.update("--restore", "AGENTS.md", skill=newer)
        self.assertEqual(restored["files"], ["AGENTS.md"])
        self.assertEqual(self.update("--keep", "AGENTS.md", "--apply", skill=newer)["kept_project_versions"], ["AGENTS.md"])
        self.assertEqual(path.read_text(), "Rules\n")
        self.assertEqual(self.manifest()["AGENTS.md"]["ownership"], "project")
        base.add_rule(newer / "assets/project/common/AGENTS.md.tmpl", "- Another rule.\n")
        self.assertEqual(self.update(skill=newer)["files"], [])

    def test_removed_section_and_deleted_file_can_be_restored(self):
        self.repository({"AGENTS.md": "Rules\n", "README.md": "# App\n"})
        self.adopt("--apply")
        (self.project / "AGENTS.md").write_text("Rules\n")
        (self.project / "README.md").unlink()
        self.assertEqual(self.update()["missing_managed_files"], ["README.md"])
        self.update("--restore", "AGENTS.md", "--restore", "README.md", "--apply")
        text = (self.project / "AGENTS.md").read_text()
        self.assertTrue(text.startswith("Rules\n"))
        self.assertEqual((text.count(BEGIN), text.count(END)), (1, 1))
        self.assertIn(BEGIN, (self.project / "README.md").read_text())
        value = self.update()
        self.assertEqual((value["files"], value["missing_managed_files"]), ([], []))
        self.update("--restore", "AGENTS.md", expected=2)

    def test_damaged_markers_are_a_hard_stop_that_shows_the_expected_lines(self):
        self.repository({"AGENTS.md": "Rules\n"})
        self.adopt("--apply")
        path = self.project / "AGENTS.md"
        path.write_text(path.read_text().replace(END, ""))
        for arguments in ([], ["--keep", "AGENTS.md"]):
            message = self.update(*arguments, expected=2)["diffs"]["AGENTS.md"]
            self.assertIn(BEGIN.strip(), message)
            self.assertIn(END.strip(), message)
            self.assertIn("--keep does not apply", message)

    def test_missing_files_are_listed_and_restored_through_the_normal_plan(self):
        self.create()
        self.commit()
        for name in ("scripts/project.py", ".claude/settings.json"):
            (self.project / name).unlink()
        missing = [".claude/settings.json", "scripts/project.py"]
        value = self.call("init", self.project, "--name", "Progetto demo")
        self.assertEqual((value["status"], value["missing_managed_files"]), ("already_initialized", missing))
        self.assertIn("--restore", value["next"])
        value = self.update("--apply")
        self.assertEqual((value["files"], value["missing_managed_files"]), ([], missing))
        value = self.update("--restore", "scripts/project.py")
        self.assertEqual((value["status"], value["files"]), ("plan", ["scripts/project.py"]))
        self.assertFalse((self.project / "scripts/project.py").exists())
        value = self.update("--restore", "scripts/project.py", "--restore", ".claude/settings.json", "--apply")
        self.assertEqual((value["files"], value["missing_managed_files"]), (missing, []))
        self.assertEqual(self.git(self.project, "status", "--porcelain").stdout, "")
        for name in ("AGENTS.md", "../x", "unknown"):
            self.update("--restore", name, expected=2)

    def edited(self, name, old, new):
        path = self.project / name
        value = path.read_text(encoding="utf-8")
        self.assertIn(old, value)
        path.write_text(value.replace(old, new, 1), encoding="utf-8")

    def test_conflict_uses_the_version_recovered_from_history(self):
        self.create()
        self.commit()
        name = "scripts/project.py"
        first = (self.project / name).read_text(encoding="utf-8").splitlines()[1]
        self.edited(name, first + "\n", first + "\n# local note\n")
        self.commit("local change")
        newer = self.newer_skill()
        template = newer / "assets/project/common" / name
        template.write_text(template.read_text(encoding="utf-8") + "\n# upstream note\n", encoding="utf-8")
        before = self.snapshot()
        value = self.update(skill=newer, expected=2)
        self.assertEqual(value["merges"], {name: {"base_found": True, "clean": True}})
        changed = [line for line in value["diffs"][name].splitlines() if line[:1] in "+-" and line[:3] not in ("+++", "---")]
        self.assertEqual(changed, ["+# local note"])  # The project's own change, not hundreds of upstream lines.
        self.assertEqual(self.snapshot(), before)  # A preview writes nothing at all.
        value = self.update("--apply", skill=newer, expected=2)
        saved = value["merges"][name]
        merged = (self.project / saved["merged"]).read_text(encoding="utf-8")
        self.assertIn("# local note", merged)
        self.assertTrue(merged.endswith("# upstream note\n"))
        self.assertEqual((self.project / saved["incoming"]).read_bytes(), template.read_bytes())
        self.assertNotIn(b"note", (self.project / saved["base"]).read_bytes()[:400])
        after = self.snapshot()
        self.assertEqual({path for path in after if after[path] != before.get(path)},
                         {".project/local/update/.gitignore", saved["base"], saved["incoming"], saved["merged"]})
        self.assertEqual(self.git(self.project, "status", "--porcelain").stdout, "")
        (self.project / name).write_text(merged, encoding="utf-8")
        value = self.update("--keep", name, "--apply", skill=newer)
        self.assertEqual(value["kept_project_versions"], [name])
        # The file resolved for this update belongs to its commit: it is not reported as unrelated work.
        self.assertNotIn("This checkout already has", " ".join(value["warnings"]))
        self.git(self.project, "checkout", "-q", ".")
        shutil.copyfile(template, self.project / name)  # The other way out: take the new version.
        value = self.update(skill=newer)
        self.assertEqual((value["status"], "This checkout already has" in " ".join(value["warnings"])), ("plan", False))
        shutil.copyfile(self.project / saved["merged"], self.project / name)
        self.update("--keep", name, "--apply", skill=newer)
        self.assertEqual(self.update(skill=newer)["files"], [])

    def test_conflicting_section_is_merged_in_place_with_its_line_endings(self):
        self.repository({"AGENTS.md": "Rules\n"})
        self.adopt("--apply")
        self.git(self.project, "add", "-A")
        self.git(self.project, "commit", "-qm", "adoption")
        path = self.project / "AGENTS.md"
        path.write_bytes(path.read_bytes().replace(BEGIN.encode(), BEGIN.encode() + b"Local line\n").replace(b"\n", b"\r\n"))
        newer = self.newer_skill()
        base.add_rule(newer / "assets/project/common/AGENTS.md.tmpl", "- New rule.\n")
        value = self.update("--apply", skill=newer, expected=2)["merges"]["AGENTS.md"]
        self.assertEqual((value["base_found"], value["clean"]), (True, True))
        merged = (self.project / value["merged"]).read_bytes()
        self.assertTrue(merged.startswith(b"Rules\r\n"))
        self.assertIn(b"Local line\r\n", merged)
        self.assertIn(b"- New rule.\r\n", merged)
        self.assertNotIn(b"\n", merged.replace(b"\r\n", b""))

    def test_overlapping_changes_are_marked_and_an_unknown_base_gives_the_complete_diff(self):
        self.create()
        self.commit()
        name = ".project/REVIEW.md"
        path = self.project / name
        original = path.read_text()
        path.write_text(original + "local ending\n")
        newer = self.newer_skill()
        template = newer / "assets/project/common" / name
        template.write_text(original + "".join(f"upstream {number}\n" for number in range(300)))
        value = self.update("--apply", skill=newer, expected=2)["merges"][name]
        self.assertEqual((value["base_found"], value["clean"]), (True, False))
        self.assertIn("||||||| base", (self.project / value["merged"]).read_text())
        shutil.rmtree(self.project / ".git")
        value = self.update(skill=newer, expected=2)
        self.assertEqual(value["merges"], {name: {"base_found": False, "clean": None}})
        self.assertIn("-local ending", value["diffs"][name])
        self.assertIn("+upstream 299", value["diffs"][name])
        self.assertNotIn("omitted", value["diffs"][name])

    def test_a_merge_that_someone_started_to_resolve_is_kept_beside_the_new_one(self):
        self.create()
        self.commit()
        self.edited("AGENTS.md", BEGIN, BEGIN + "Local line\n")
        newer = self.newer_skill()
        template = newer / "assets/project/common/AGENTS.md.tmpl"
        base.add_rule(template, "- New rule.\n")

        def suggest():
            return self.update("--apply", skill=newer, expected=2)["merges"]["AGENTS.md"]

        first = suggest()
        merged = self.project / first["merged"]
        suggestion = merged.read_bytes()
        self.assertEqual(suggest(), first)  # Without edits nothing piles up.
        self.assertEqual(len(list(merged.parent.glob("AGENTS.md.*"))), 3)
        for number in (1, 2):
            merged.write_text(f"Resolved by a person {number}\n")
            value = suggest()
            self.assertEqual(value["earlier"], f"{first['merged']}.{number}")
            self.assertEqual((self.project / value["earlier"]).read_text(), f"Resolved by a person {number}\n")
            self.assertEqual(merged.read_bytes(), suggestion)

    def test_component_suggestions_never_reach_its_repository(self):
        self.project = self.base / "component"
        self.call("init", self.project, "--name", "Demo", "--kind", "component", "--git", "--apply")
        self.commit()
        self.edited("AGENTS.md", BEGIN, BEGIN + "Local line\n")
        newer = self.newer_skill()
        base.add_rule(newer / "assets/project/component/AGENTS.md.tmpl", "- New rule.\n")
        self.assertIn("merged", self.update("--apply", skill=newer, expected=2)["merges"]["AGENTS.md"])
        self.assertEqual(self.git(self.project, "status", "--porcelain").stdout, " M AGENTS.md\n")

    def test_whole_file_instructions_become_a_section_without_losing_project_rules(self):
        older, newer = self.newer_skill(), self.base / "with-section"
        shutil.copytree(PACKAGE, newer, ignore=shutil.ignore_patterns("__pycache__"))
        body = "# Project instructions\n\n- Shared rule.\n"
        (older / "assets/project/common/AGENTS.md.tmpl").write_text(body)
        layout = "# Repository instructions\n\n## Commands and conventions\n\n" + BEGIN + body + END
        template = newer / "assets/project/common/AGENTS.md.tmpl"
        template.write_text(layout)
        for edited in (False, True):
            with self.subTest(edited=edited):
                self.project = self.base / f"project-{edited}"
                self.call("init", self.project, "--name", "Demo", "--git", "--apply", skill=older)
                self.commit()
                path = self.project / "AGENTS.md"
                if edited:
                    path.write_text(path.read_text() + "- Use pnpm.\n")
                    value = self.update(skill=newer, expected=2)
                    self.assertEqual(value["files"], ["AGENTS.md"])
                    # Moving the project's rule outside the new section settles it.
                    path.write_text(layout.replace(BEGIN, "- Use pnpm.\n\n" + BEGIN))
                self.update("--apply", skill=newer)
                self.assertEqual(self.manifest()["AGENTS.md"]["ownership"], "block")
                path.write_text(path.read_text() + "\n- Added later.\n")
                base.add_rule(template, "- Next release.\n")
                self.assertEqual(self.update("--apply", skill=newer)["files"], ["AGENTS.md"])
                text = path.read_text()
                self.assertIn("- Next release.\n" + END, text)
                self.assertTrue(text.endswith("- Added later.\n"))
                self.assertEqual("- Use pnpm." in text, edited)
                template.write_text(layout)

    def test_old_topic_stubs_are_reported_only_while_nobody_wrote_them(self):
        older = self.newer_skill()
        documents = older / "assets/project/common/docs"
        for name in ("PRODUCT", "SECURITY", "UI"):
            (documents / f"{name}.md").write_text(f"# {name}\n\nStatus: to define.\n")
        framework = older / "scripts/framework.py"
        framework.write_text(framework.read_text(encoding="utf-8").replace(
            '"docs/INDEX.md", ', '"docs/INDEX.md", "docs/PRODUCT.md", "docs/SECURITY.md", "docs/UI.md", '), encoding="utf-8")
        self.repository({"docs/UI.md": "# Our interface\n"})  # Preserved by adoption: never a stub of ours.
        self.adopt_with(older)
        (self.project / "docs/SECURITY.md").write_text("# Security\n\nReal content.\n")
        before = self.snapshot()
        value = self.update("--apply")
        self.assertEqual(value["unfilled_stubs"], ["docs/PRODUCT.md"])
        self.assertEqual({name: data for name, data in self.snapshot().items() if name.startswith("docs/")},
                         {name: data for name, data in before.items() if name.startswith("docs/")})
        path = self.project / "docs/PRODUCT.md"
        path.write_bytes(path.read_bytes().replace(b"\n", b"\r\n"))
        self.assertEqual(self.update()["unfilled_stubs"], ["docs/PRODUCT.md"])
        (self.project / ".project/adoption.json").write_text("damaged")
        self.assertEqual(self.update()["unfilled_stubs"], [])

    def test_the_language_warning_points_to_a_section_that_exists(self):
        self.create()
        self.commit()
        newer = self.newer_skill()
        base.add_rule(newer / "assets/project/common/AGENTS.md.tmpl", "- New rule.\n")
        name, heading = re.search(r"(references/[\w-]+\.md)#([\w-]+)", self.update(skill=newer)["warnings"][0]).groups()
        self.assertIn("## " + heading.capitalize() + "\n", (PACKAGE / name).read_text(encoding="utf-8"))

    def adopt_with(self, skill):
        self.call("init", self.project, "--name", "Legacy", "--adopt", "--apply", skill=skill)

    def test_new_settings_are_reported_without_editing_the_configuration(self):
        self.create()
        path = self.project / ".project/config.json"
        self.assertEqual(self.update()["new_settings"], {})
        config = self.config()
        del config["tracking"]
        path.write_text(json.dumps(config))
        before = path.read_bytes()
        self.assertEqual(self.update("--apply")["new_settings"],
                         {"tracking": {"mode": "report", "accept_pull_requests": True, "since": "", "explained": []}})
        self.assertEqual(path.read_bytes(), before)
        path.write_text("{ broken")
        self.assertTrue(any("config.json is not valid JSON" in warning for warning in self.update()["warnings"]))


if __name__ == "__main__":
    unittest.main()
