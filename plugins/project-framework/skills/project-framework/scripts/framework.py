#!/usr/bin/env python3
"""Dependency-free project generator. Dry-run by default; no remote operations."""
from __future__ import annotations

import argparse
import base64
import difflib
import hashlib
import io
from itertools import count
import json
import os
from pathlib import Path, PurePosixPath
import re
import secrets
import shlex
import shutil
import stat
import subprocess
import sys
import tempfile
import unicodedata
from urllib.parse import urlsplit

import adoption

PACKAGE = Path(__file__).resolve().parent.parent
VERSION = (PACKAGE / "VERSION").read_text(encoding="utf-8").strip()
OPENSPEC = "2.0.0"
STATE = ".project/template-state.json"
PENDING = ".project/local/framework-pending.json"
PENDING_IGNORE = ".project/local/.gitignore"
SUGGESTIONS = ".project/local/update"
CHOICES = ("name", "slug", "provider", "tracker", "profile", "kind", "workspace_url")
TOKEN = re.compile(r"@@([A-Z_]+)@@")
# Pinned files of an optional tool: only projects that ask for it receive them.
OPENSPEC_FILES = re.compile(r"\.project/(?:tooling/|dependencies\.json$)")
BRANCH = re.compile(r"(?![-/.])(?!.*(?:\.\.|//|/\.|@\{))[^\x00-\x20\x7f~^:?*\[\\]+(?<![/.])(?<!\.lock)")
PUBLIC_PROVIDERS = {"github.com": "github", "bitbucket.org": "bitbucket", "gitlab.com": "gitlab"}
PROJECT_OWNED = {
    "README.md", ".project/config.json", "openspec/config.yaml",
    "docs/INDEX.md", ".claude/settings.json", ".codex/hooks.json",
    # Stubs that every project is expected to edit: an upstream change must not block updates.
    ".env.example", ".github/workflows/ci.yml", "bitbucket-pipelines.yml", ".gitlab-ci.yml",
}


class Problem(Exception):
    def __init__(self, message, **details):
        super().__init__(message)
        self.details = details


def emit(value):
    print(json.dumps(value, ensure_ascii=False, indent=2))


def digest(data):
    return hashlib.sha256(data).hexdigest()


def json_bytes(value):
    return (json.dumps(value, ensure_ascii=False, indent=2) + "\n").encode()


def some(names, limit=8):
    """The first names for a message, and how many more there are."""
    return ", ".join(names[:limit]) + (f" and {len(names) - limit} more" if len(names) > limit else "")


def read_json(path, label):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except ValueError as error:
        raise Problem(f"{label} is not valid JSON ({error}): resolve any merge conflict in it or restore it from Git.") from None


def git(root, *argv, data=None):
    """Local Git call that never downloads objects. Output stays in bytes: it must not depend on the locale."""
    if not shutil.which("git"):
        return subprocess.CompletedProcess(argv, 127, b"", b"Git is not installed.")
    return subprocess.run(["git", "--no-optional-locks", "-C", str(root), *argv], input=data, capture_output=True,
                          env={**os.environ, "GIT_NO_LAZY_FETCH": "1"})


def text(raw):
    return raw.decode("utf-8", "surrogateescape").strip()


def git_files(root, *options):
    """Names that git ls-files lists with these options."""
    return [os.fsdecode(name) for name in git(root, "ls-files", "-z", *options).stdout.split(b"\0") if name]


def is_repository(root):
    """True at the top of a working tree. Git compares the paths: letter case and Unicode form can differ on disk."""
    found = git(root, "rev-parse", "--is-inside-work-tree", "--show-prefix")
    return found.returncode == 0 and text(found.stdout) == "true"


def unusable_git(root):
    """Why nothing can be committed here although Git data exists: bare repository, hub of worktrees, broken link."""
    layout = all((root / name).exists() for name in ("HEAD", "objects", "refs"))
    if not (layout or os.path.lexists(root / ".git")) or not shutil.which("git") or is_repository(root):
        return ""
    reason = (text(git(root, "rev-parse", "--show-toplevel").stderr).splitlines() or ["unknown reason"])[0]
    records = text(git(root, "worktree", "list", "--porcelain").stdout).split("\n\n")
    trees = [record.splitlines()[0].removeprefix("worktree ") for record in records if record and "\nbare" not in record]
    return (f"Git data exists here without a usable working tree ({reason.removeprefix('fatal: ')}). "
            + ("Use one of its worktrees: " + ", ".join(trees[:20]) if trees else "Use a normal clone or worktree of the project."))


def safe_path(root, relative):
    path = PurePosixPath(relative)
    if not relative or path.is_absolute() or ".." in path.parts or "\\" in relative:
        raise Problem(f"Path not allowed: {relative!r}")
    current = root
    for part in path.parts:
        current = current / part
        if current.is_symlink():
            raise Problem(f"Symbolic link not allowed: {current}. Replace it with a regular file or directory"
                          + (" that contains the line @AGENTS.md." if current.name == "CLAUDE.md" else "."))
    return current


def file_mode(path):
    """mkstemp creates 0600 files: keep an existing mode, otherwise honor the umask."""
    try:
        return stat.S_IMODE(path.stat().st_mode)
    except FileNotFoundError:
        umask = os.umask(0)
        os.umask(umask)
        return 0o666 & ~umask


def write_atomic(path, data, *, run_id=None, before=None):
    path.parent.mkdir(parents=True, exist_ok=True)
    mode = file_mode(path)
    prefix = f".framework-{run_id}-" if run_id else ".framework-"
    fd, temporary = tempfile.mkstemp(prefix=prefix, suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(data)
        os.chmod(temporary, mode)
        if run_id:
            # The user may have saved this file while we were writing earlier entries.
            current = digest(path.read_bytes()) if path.is_file() else None
            if path.is_symlink() or current != before:
                raise Problem(f"Changed while applying the plan: {path}. The new content was kept.")
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def contents(root, names):
    """Digest of each file as it is now, None where there is none."""
    paths = {name: safe_path(root, name) for name in names}
    return {name: digest(path.read_bytes()) if path.is_file() else None for name, path in paths.items()}


def unlike_index(root, names):
    """Reasons why a file written on this disk would not become that file of the repository, by path."""
    planned = {path for name in names for path in (name, *map(str, PurePosixPath(name).parents))}
    links_as_files = text(git(root, "config", "--bool", "core.symlinks").stdout) == "false"
    found = {}
    for record in git_files(root, "-s", "-t"):
        details, _, name = record.partition("\t")
        tag, mode = details.split()[:2]
        if name not in planned:
            continue
        if mode == "160000":
            found[name] = "This is a submodule: files of the standard cannot be stored in another repository."
        elif tag == "S" and not os.path.lexists(root / name):
            found[name] = ("The project has this file, but this sparse checkout leaves it out: "
                           "run git sparse-checkout disable first.")
        elif mode == "120000" and links_as_files:
            found[name] = ("Git records a symbolic link here, and this checkout shows it as a file that holds only a path: "
                           f"run git rm --cached {name}, then delete the file or write its own content into it.")
    return found


def obstacles(root, names, variants=()):
    """Reasons why planned files cannot be written, by path. Checked before anything is saved."""
    found = {}
    for name in names:
        path = safe_path(root, name)
        parent = next(ancestor for ancestor in path.parents if ancestor.exists())
        renamed = next((part for part in [name, *map(str, PurePosixPath(name).parents)] if part in variants), None)
        if renamed:
            found[variants[renamed]] = (f"Only the letter case differs from {renamed}, which is needed with that exact name: "
                                        f"rename it with git mv {variants[renamed]} {renamed}.")
        elif not parent.is_dir():
            found[parent.relative_to(root).as_posix() if root in parent.parents else str(parent)] = (
                "This is a file, but the standard needs a directory with this name.")
        elif path.exists() and not path.is_file():
            found[name] = "This is a directory, but the standard needs a file with this name."
        elif not os.access(parent, os.W_OK):
            found[str(parent)] = "No permission to write in this directory."
    return found


def pending_plan(root):
    """Validate the complete journal before resuming any writes."""
    journal = json.loads(safe_path(root, PENDING).read_text(encoding="utf-8"))
    if (not isinstance(journal, dict) or journal.get("schema_version") != 1
            or journal.get("action") not in {"init", "update"} or not isinstance(journal.get("files"), dict)):
        raise Problem("Unrecognized recovery journal.")
    if "run_id" in journal and not re.fullmatch(r"[a-f0-9]{32}", journal["run_id"]):
        raise Problem("Invalid recovery run ID.")
    writes, conflicts = {}, []
    for name, entry in journal["files"].items():
        if name == PENDING or not isinstance(entry, dict):
            raise Problem("Invalid recovery journal.")
        path = safe_path(root, name)
        data = base64.b64decode(entry["content"], validate=True)
        if digest(data) != entry["after"]:
            raise Problem("Corrupt content in recovery journal: " + name)
        if path.exists() and not path.is_file():
            conflicts.append(name)
            continue
        current = digest(path.read_bytes()) if path.is_file() else None
        if current == entry["after"]:
            continue
        if current != entry["before"]:
            conflicts.append(name)
        else:
            writes[name] = data
    if STATE not in journal["files"]:
        raise Problem("Recovery journal is missing its manifest.")
    return journal, writes, conflicts


def interruption(root, error):
    """What an operation that failed after saving its journal has already done, and how to finish it."""
    journal, writes, conflicts = pending_plan(root)
    waiting = {*writes, *conflicts}
    return {"status": "interrupted", "message": f"Stopped after the plan was saved: {error}",
            "written": sorted(name for name in journal["files"] if name not in waiting), "not_written": sorted(waiting),
            "next": "Remove the cause, then finish the saved plan with: " + shlex.join(
                ["python3", str(Path(__file__).resolve()), "recover", str(root), "--apply"])}


def finish_pending(root):
    journal, writes, conflicts = pending_plan(root)
    if conflicts:
        raise Problem("Recovery blocked: files changed after planning: " + ", ".join(conflicts))
    run_id = journal.get("run_id") or secrets.token_hex(16)
    # The manifest is always the final project file, including after a partial application.
    for name in [n for n in writes if n != STATE] + ([STATE] if STATE in writes else []):
        write_atomic(safe_path(root, name), writes[name], run_id=run_id, before=journal["files"][name]["before"])
    if journal.get("git_init") and not is_repository(root):
        if reason := unusable_git(root):
            raise Problem(reason)
        result = git(root, "init", "-b", journal.get("branch", "main"))
        if result.returncode:
            raise Problem("Files created, but git init failed: " + text(result.stderr))
    safe_path(root, PENDING).unlink()
    if journal.get("created_ignore"):
        ignore = safe_path(root, PENDING_IGNORE)
        if ignore.is_file() and ignore.read_bytes() == b"*\n":
            ignore.unlink()
    try:
        safe_path(root, PENDING).parent.rmdir()
    except OSError:
        pass  # Other local state stays.


def apply_files(root, seen, writes, state, action, git_init=False, branch="main"):
    """Persist the plan first. A retry can finish it without guessing the original state.

    seen holds the digests from before the plan was made: a file saved since then is not in the plan."""
    pending, ignore = safe_path(root, PENDING), safe_path(root, PENDING_IGNORE)
    if pending.exists():
        raise Problem("Incomplete operation: run framework.py recover DIRECTORY before continuing.")
    entries = {name: {"before": seen.get(name), "after": digest(data), "content": base64.b64encode(data).decode("ascii")}
               for name, data in {**writes, STATE: json_bytes(state)}.items()}
    if changed := [name for name, now in contents(root, entries).items() if now != entries[name]["before"]]:
        raise Problem(f"Changed while the plan was being prepared: {some(changed)}. Nothing was written: run the command again.")
    journal = {"schema_version": 1, "action": action, "version": VERSION, "git_init": git_init, "branch": branch,
               "files": entries, "created_ignore": not ignore.exists(), "run_id": secrets.token_hex(16)}
    if journal["created_ignore"]:
        # The project's own rule for this folder may be part of the plan, and a component has none.
        write_atomic(ignore, b"*\n")
    write_atomic(pending, json_bytes(journal))
    os.chmod(pending, 0o600)
    finish_pending(root)


def recover(args, root):
    if not safe_path(root, PENDING).is_file():
        raise Problem("No incomplete operation to recover.")
    journal, writes, conflicts = pending_plan(root)
    blocked = obstacles(root, writes)
    if conflicts or blocked:
        emit({"status": "conflict", "files": sorted({*conflicts, *blocked}), "obstacles": blocked, "writes": 0,
              "message": "Files changed after interruption or cannot be written: nothing written. "
                         "Compare against the plan before retrying."})
        return 2
    if args.apply:
        # Older journals cannot distinguish their temporary files from the user's files.
        if run_id := journal.get("run_id"):
            for folder in {safe_path(root, name).parent for name in journal["files"]}:
                for leftover in folder.glob(f".framework-{run_id}-*.tmp"):
                    if not leftover.is_symlink() and leftover.is_file():
                        leftover.unlink()
        finish_pending(root)
    emit({"status": "recovered" if args.apply else "plan", "action": journal["action"],
          "version": journal["version"], "files": sorted(writes), "git_init": journal.get("git_init", False),
          "remote_operations": [], "next": "Resume project configuration and verification."})
    return 0


def validate_answers(answers):
    if not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", answers["slug"]):
        raise Problem(f"Slug {answers['slug']!r} is not usable: pass --slug with lowercase letters, digits and single hyphens.")
    if not answers["name"].strip() or any(ord(c) < 32 for c in answers["name"]):
        raise Problem("Name must be nonempty and on one line.")
    if answers["provider"] not in PUBLIC_PROVIDERS.values():
        raise Problem("Unsupported provider.")
    if answers["tracker"] not in {"jira", "github"}:
        raise Problem("Unsupported tracker.")
    if answers["provider"] != "github" and answers["tracker"] == "github":
        raise Problem("The GitHub Issues adapter requires a GitHub repository.")
    if answers["profile"] not in {"generic", "web"}:
        raise Problem("Unsupported profile.")
    if answers["kind"] not in {"single", "workspace", "component"}:
        raise Problem("Unsupported kind: use single, workspace or component.")
    link = urlsplit(answers["workspace_url"])
    if answers["workspace_url"] and answers["kind"] != "component":
        raise Problem("--workspace-url requires --kind component.")
    if answers["workspace_url"] and (link.scheme != "https" or not link.hostname or link.username
                                     or link.password or link.query or link.fragment):
        raise Problem("--workspace-url: use the workspace HTTPS URL without credentials, queries or fragments.")


def render(answers, tracking="report", root=None, documents=(), openspec=False):
    """All files for these answers. documents are the project's own ones, listed in a generated index."""
    validate_answers(answers)
    values = {"NAME": answers["name"], "SLUG": answers["slug"], "VERSION": VERSION,
              "OPENSPEC": OPENSPEC,
              # The workspace repository may be connected later: update --workspace-url fills it in.
              "WORKSPACE": answers["workspace_url"] or "URL not linked yet: ask the project maintainer"}
    # GitHub resolves these two links from the README; the other hosts were not checked.
    github = answers["provider"] == "github"
    values["REPORT"] = ("The report on the page of the [latest workflow run](../../actions)" if github
                        else "The report in the latest CI run on the Git host")
    values["CONTACT"] = ("[Issues](../../issues)" if github and answers["tracker"] == "github"
                         else "<!-- to fill --> _Not written yet: link to the tracker and the person to ask_")
    files = {}
    component = answers["kind"] == "component"
    # A component repository only carries its own short instructions: the method lives in the workspace.
    for layer in ["component"] if component else ["common", answers["provider"]]:
        directory = PACKAGE / "assets" / "project" / layer
        for source in sorted(directory.rglob("*")):
            if "__pycache__" in source.parts or source.suffix in {".pyc", ".pyo"} or source.name == ".DS_Store":
                continue
            if not source.is_file():
                continue
            if source.is_symlink():
                raise Problem(f"Symbolic-link asset not allowed: {source}")
            # Instruction files are stored as *.tmpl: under their real names the clients
            # would load them as live rules of this package while it is read or maintained.
            relative = source.relative_to(directory).as_posix().removesuffix(".tmpl")
            if relative.startswith(".github/ISSUE_TEMPLATE/") and answers["tracker"] != "github":
                continue
            raw = source.read_text(encoding="utf-8")
            unknown = set(TOKEN.findall(raw)) - values.keys()
            if unknown:
                raise Problem(f"Unknown tokens in {relative}: {sorted(unknown)}")
            files[relative] = TOKEN.sub(lambda m: values[m.group(1)], raw).encode()
    if component:
        if openspec:
            raise Problem("--openspec is not valid for a component repository: use it in the workspace.")
        if answers.get("root_override"):
            files["AGENTS.override.md"] = files["AGENTS.md"]
        return files
    config = {
        "schema_version": 2, "name": answers["name"], "slug": answers["slug"], "kind": answers["kind"],
        "profile": answers["profile"], "provider": answers["provider"],
        "tracker": answers["tracker"], "default_branch": answers.get("default_branch", "main"),
        "purpose": "", "content_language": "", "commands": [], "command_timeout_seconds": 600,
        "repositories": [], "documents": [],
        "automation": {"tracker": "guided", "documentation": "guided"},
        "tracking": {"mode": tracking, "accept_pull_requests": True, "since": "", "explained": []},
        "integrations": {"repository_url": "", "jira_url": "", "jira_project_key": "",
                         "confluence_url": "", "confluence_space_key": "", "hub_url": "", "map_url": ""},
    }
    files[".project/config.json"] = json_bytes(config)
    files[".project/dependencies.json"] = json_bytes({
        "openspec": {"package": "@fission-ai/openspec", "version": OPENSPEC,
                     "minimum_node": "22.12.0", "profile": "core",
                     "skills": ["openspec-apply-change", "openspec-archive-change", "openspec-explore",
                                "openspec-propose", "openspec-sync-specs", "openspec-update-change"],
                     "tools": ["codex", "claude"]},
    })
    if not openspec:
        files = {name: data for name, data in files.items() if not OPENSPEC_FILES.match(name)}
    if answers["profile"] == "web":
        files["docs/INDEX.md"] += (
            "\n## Areas to map\n\n<!-- to fill -->\n"
            "Identify frontend, backend, API contracts, UI and infrastructure in the actual repository. "
            "Describe dependencies and commands by area before splitting work between agents.\n"
        ).encode()
    distributed = {name.casefold() for name in files}
    files["docs/INDEX.md"] = adoption.list_documents(
        files["docs/INDEX.md"], root, [name for name in documents if name.casefold() not in distributed])
    if answers.get("root_override"):
        files["AGENTS.override.md"] = files["AGENTS.md"]
    if answers["kind"] == "workspace":
        # Application repositories are cloned into repos/ and keep their own history and pipelines:
        # the workspace pipeline can only check the structure.
        files[".gitignore"] += b"repos/\n"
        for name, line in ((".github/workflows/ci.yml", b"      - run: python3 scripts/project.py verify\n"),
                           ("bitbucket-pipelines.yml", b"            - python3 scripts/project.py verify\n"),
                           (".gitlab-ci.yml", b"    - python3 scripts/project.py verify\n")):
            if name in files:
                files[name] = files[name].replace(line, b"")
    branch = json.dumps(answers.get("default_branch", "main")).encode()
    if ".github/workflows/ci.yml" in files:
        files[".github/workflows/ci.yml"] = files[".github/workflows/ci.yml"].replace(b"branches: [main]", b"branches: [" + branch + b"]")
    if "bitbucket-pipelines.yml" in files:
        files["bitbucket-pipelines.yml"] = files["bitbucket-pipelines.yml"].replace(b"    main:\n", b"    " + branch + b":\n")
    return files


def suggested_names(answers):
    """Names to propose when the user wants new remote resources; nothing is created here."""
    slug = answers["slug"]
    words = slug.split("-")
    key = ("".join(word[0] for word in words) if len(words) > 1 else slug[:4]).upper()[:10]
    if not key[0].isalpha():
        key = ("P" + key)[:10]
    if len(key) < 2:
        key += "X"
    workspace = answers["kind"] == "workspace"
    return {"repository": slug + "-workspace" if workspace else slug, "jira_project_key": key,
            "confluence_space_key": key, "hub_page_title": answers["name"] + " — Hub"}


def origin_address(remote):
    """Host of an origin and, when no detail has to be guessed or dropped, its path on that host."""
    scp = None if "://" in remote else re.fullmatch(r"(?:[^@/:\\]+@)?([^/:\\]{2,}):([^\\]+)", remote)
    try:
        parts = urlsplit(f"ssh://{scp[1]}/{scp[2]}" if scp else remote)
        host, port = parts.hostname or "", parts.port
    except ValueError:
        return "", ""
    path = "/".join(filter(None, parts.path.split("/"))).removesuffix(".git")
    plain = (port in {"https": (None, 443), "ssh": (None, 22)}.get(parts.scheme, ()) and parts.password is None
             and not parts.query and not parts.fragment
             and re.fullmatch(r"[\w./-]+", path) and ".." not in path.split("/"))
    return host, path if plain else ""


def origin(root, provider, component):
    """HTTPS address of this repository, never with credentials, and what the user has to confirm."""
    remote = text(git(root, "config", "--get", "remote.origin.url").stdout)
    host, path = origin_address(remote)
    known = PUBLIC_PROVIDERS.get(host)
    if known and known != provider:
        message = f"Origin is on {host}, but the selected provider is {provider}: pass --provider {known}."
        if not component:
            raise Problem(message)
        return "", [message + " Only the recorded option changes: the files of a component are the same."]
    # An SSH alias such as github.com-work is not a host name that a browser could open.
    domain = re.fullmatch(r"(?:[a-z0-9-]+\.)+(?:[a-z]{2,}|xn--[a-z0-9-]+)", host)
    if path and (known or provider == "gitlab" and domain):
        return f"https://{host}/{path}", []
    if not remote or component:
        return "", []
    return "", [f"Origin{' on ' + host if host else ''} was not saved as the project address, because it is not a plain "
                f"{provider} address (public host, default port, no password). Check --provider, then save the address "
                "with python3 scripts/project.py link --repository-url URL."]


def detect_branch(root):
    """Default branch and, when Git holds no clear evidence, a warning that names the alternatives."""
    head = text(git(root, "symbolic-ref", "--quiet", "refs/remotes/origin/HEAD").stdout)
    if head:
        return head.removeprefix("refs/remotes/origin/"), []
    refs = text(git(root, "for-each-ref", "--format=%(refname)", "refs/heads", "refs/remotes/origin").stdout).splitlines()
    branches = sorted({ref.removeprefix("refs/heads/").removeprefix("refs/remotes/origin/") for ref in refs})
    candidates = [name for name in ("main", "master", "develop") if name in branches] or branches
    if len(candidates) == 1:
        return candidates[0], []
    current = text(git(root, "branch", "--show-current").stdout)
    if not candidates:
        return current or "main", []  # No commits yet: the branch being created is the only one.
    choice = candidates[0] if candidates[0] in ("main", "master") else current or candidates[0]
    return choice, [f"Default branch guessed as {choice}: origin/HEAD is not set and these branches exist: "
                    + ", ".join(candidates[:10]) + ". Pass --default-branch NAME if changes land on another one."]


def enclosing_repository(root):
    """Top level of an ancestor checkout that contains the destination, if any."""
    probe = root
    while not probe.exists():
        probe = probe.parent
    found = git(probe, "rev-parse", "--show-toplevel")
    top = os.fsdecode(found.stdout).strip()
    if found.returncode or not top or is_repository(root):
        return None
    # A workspace ignores repos/: a repository created there is meant to be a separate one.
    return None if git(top, "check-ignore", "-q", str(root)).returncode == 0 else top


def ignored_files(root, names, writes, repository):
    """Files that the ignore rules would keep out of every clone, judged with the ignore files as planned."""
    with tempfile.TemporaryDirectory() as folder:
        tree = Path(folder)
        for directory in {parent for name in names for parent in PurePosixPath(name).parents}:
            name = (directory / ".gitignore").as_posix()
            data = writes[name] if name in writes else (root / name).read_bytes() if (root / name).is_file() else None
            if data is not None:
                write_atomic(tree / name, data)
        location = ["--git-dir", os.fsdecode(git(root, "rev-parse", "--absolute-git-dir").stdout).strip(),
                    "--work-tree", "."] if repository else []
        if not repository:
            git(tree, "init", "-q")
        found = git(tree, *location, "check-ignore", "-v", "-z", "--stdin", data=b"\0".join(map(os.fsencode, names)))
    if found.returncode not in (0, 1):
        return ["Ignore rules could not be checked: confirm with git status that every generated file can be committed."]
    fields, rules = found.stdout.split(b"\0"), {}
    for source, line, pattern, name in zip(*[iter(fields)] * 4):
        if not pattern.startswith(b"!"):
            rules.setdefault(f"{text(source)}:{text(line)} ({text(pattern)})", []).append(text(name))
    return [f"Ignored because of {rule}: {some(paths)}. These files will be missing from every other clone: "
            "change that rule, or add them with git add -f." for rule, paths in rules.items()]


def hidden_by_new_rules(root, body, untracked):
    """Files that match the rules added to the project's .gitignore: they, or new files like them, would go unnoticed."""
    path = root / ".gitignore"
    present = path.read_bytes().splitlines() if path.is_file() else []
    rules = [os.fsdecode(line) for line in body.splitlines() if line.strip() and line not in present and line[:1] != b"#"]
    if not rules:
        return []
    patterns = [argument for rule in rules for argument in ("-x", rule)]
    tracked = git_files(root, "-c", "-i", *patterns)
    # Other repositories below this one end with a slash: they were never its files.
    hidden = [name for name in git_files(root, "-o", "-i", *patterns) if name in untracked and not name.endswith("/")]
    warnings = []
    if tracked:
        warnings.append(f"The rules added to .gitignore also match tracked files ({some(tracked, 5)}). Git keeps tracking "
                        "them, but new files like them will not appear in git status.")
    if hidden:
        warnings.append(f"The rules added to .gitignore hide untracked files from git status and git add: {some(hidden, 5)}. "
                        "If others need one and it holds no secret, commit it with git add -f.")
    return warnings


def occupied(root):
    """Version-control metadata alone, as in a fresh clone, is not project content."""
    return root.exists() and any(child.name not in {".git", ".DS_Store"} for child in root.iterdir())


def version_tuple(text):
    match = re.fullmatch(r"(\d+)\.(\d+)\.(\d+)", str(text))
    if not match:
        raise Problem(f"Unrecognized standard version: {text!r}")
    return tuple(map(int, match.groups()))


def unified(before, after, name, sides):
    """Complete diff: a shortened one could hide the only line that the project changed."""
    return "\n".join(difflib.unified_diff(before.decode("utf-8", "replace").splitlines(),
                                          after.decode("utf-8", "replace").splitlines(),
                                          *(f"{side}/{name}" for side in sides), lineterm=""))


def unsaved_work(root, action, files, generated=(), decided=()):
    """Work that is not committed yet and that a commit of everything would hide among the files of the standard.

    Not listed: generated files that nobody edited, and files whose conflict is being resolved for this update."""
    if not is_repository(root):
        return []
    edited, untracked, tracker = [], [], "scripts/project_history.py"
    for item in git(root, "status", "--porcelain", "-z", "-uall", "--no-renames").stdout.split(b"\0")[:-1]:
        name = os.fsdecode(item[3:])
        path = root / name
        if name != STATE and name not in decided and not (
                name in generated and path.is_file()
                and adoption.metadata(path.read_bytes(), "", name)["sha256"] == generated[name]["sha256"]):
            (untracked if item[:2] == b"??" else edited).append(name)
    warnings, mixed = [], [name for name in edited + untracked if name in files]
    if mixed:
        warnings.append(f"{some(mixed)}: changes that are not committed yet would be mixed with those of the {action}. "
                        "Commit them first.")
    edited, untracked = ([name for name in group if name not in files] for group in (edited, untracked))
    names = edited + untracked
    if names:
        counts = " and ".join(f"{len(group)} {kind}" for group, kind in ((edited, "edited"), (untracked, "untracked")) if group)
        warnings.append(
            f"This checkout already has {counts} file{'s' if len(untracked or edited) > 1 else ''}: {some(names)}. "
            f"Keep {'them' if len(names) > 1 else 'it'} out of the {action} commit"
            # Tracking starts at the commit that adds the history script.
            + (": tracking starts there and does not check it." if tracker in files and not (root / tracker).exists() else "."))
    return warnings


def git_cautions(root):
    """An update can only be reviewed and undone against a state saved in Git."""
    if not shutil.which("git"):
        return []
    if not is_repository(root):
        return [unusable_git(root) or "This directory is not a Git repository root: the update cannot be "
                                      "compared or undone with Git."]
    if git(root, "rev-parse", "--verify", "-q", "HEAD").returncode:
        return ["The repository has no commits: propose an initial commit before applying, "
                "otherwise there is no saved state to restore."]
    return []


def load_state(root):
    path = safe_path(root, STATE)
    if not path.is_file():
        raise Problem("Standard not initialized: missing .project/template-state.json.")
    state = read_json(path, STATE)
    if state.get("schema_version") != 1:
        raise Problem("Unsupported manifest version.")
    validate_answers(state["answers"])
    for relative in state["files"]:
        safe_path(root, relative)
    return state


def spelled(root, names, tracked=None):
    """Existing files and directories whose name differs from the planned one only by letter case."""
    return adoption.case_variants(names, adoption.existing_paths(root, names, tracked)) if root.is_dir() else {}


def missing_files(root, state, names):
    """Distributed files that are no longer here. Losing one by accident and deleting it on purpose look the same."""
    variants = spelled(root, names)
    return sorted(name for name in names if name in state["files"]
                  and not (root / variants.get(name, name)).is_file())


def uses_openspec(root, state):
    """The recorded files are the choice: a project that deletes all of them stops receiving them."""
    return any(OPENSPEC_FILES.match(name) and (root / name).is_file() for name in state["files"])


def suggested_slug(name):
    """ASCII slug for a name, and whether letters without an ASCII form were dropped."""
    plain = "".join(c for c in unicodedata.normalize("NFKD", name) if not unicodedata.combining(c))
    return (re.sub(r"[^a-z0-9]+", "-", plain.lower()).strip("-"),
            any(c.isalnum() and not c.isascii() for c in plain))


def init(args, root):
    saved = load_state(root) if safe_path(root, STATE).exists() else None
    slug, shortened = suggested_slug(args.name)
    # Without --slug a repeated run means the same project, whatever rule derived its slug at the time.
    slug = args.slug or (saved["answers"]["slug"] if saved else slug)
    answers = {"name": args.name, "slug": slug, "provider": args.provider, "tracker": args.tracker,
               "profile": args.profile, "kind": args.kind, "workspace_url": (args.workspace_url or "").rstrip("/")}
    validate_answers(answers)
    if saved:
        # Only what the user chose identifies the project: the branch and the override file are
        # observed from the checkout and may legitimately differ between two runs.
        different = [f"{key} is {saved['answers'].get(key)!r}, requested {answers[key]!r}"
                     for key in CHOICES if saved["answers"].get(key) != answers[key]]
        if different:
            raise Problem("Project already initialized with different options; it will not be reconfigured: "
                          + "; ".join(different) + ".")
        openspec = uses_openspec(root, saved)
        if args.openspec and not openspec:
            raise Problem("Project already initialized without OpenSpec: use framework.py update DIRECTORY --openspec.")
        missing = missing_files(root, saved, render(saved["answers"], openspec=openspec))
        emit({"status": "already_initialized", "path": str(root),
              "version": saved["template_version"], "missing_managed_files": missing,
              "next": ("Restore the missing files from Git, or preview framework.py update with --restore PATH for each one."
                       if missing else "To resume work on this computer, read AGENTS.md." if answers["kind"] == "component"
                       else "To resume work on this computer, run python3 scripts/project.py doctor in the project. "
                            "Use update only to change the standard version.")})
        return 0
    if reason := unusable_git(root):
        raise Problem(reason + " Nothing was written.")
    if occupied(root) and not args.adopt:
        raise Problem("Directory is not empty. Read existing files, then use --adopt to add the standard.")
    if safe_path(root, "AGENTS.override.md").exists():
        answers["root_override"] = True
    component, repository, warnings = answers["kind"] == "component", is_repository(root), []
    if shortened and not args.slug:
        warnings.append(f"Slug {slug!r} leaves out letters of the name that have no ASCII form: pass --slug to choose another.")
    address, branch = "", "main"
    if repository:
        address, notes = origin(root, args.provider, component)
        branch, guesses = detect_branch(root)
        warnings += notes + (guesses if not component and not args.default_branch else [])
    branch = args.default_branch or branch
    if not BRANCH.fullmatch(branch):
        raise Problem(f"Default branch {branch!r} is not a valid Git branch name.")
    if branch != "main":
        answers["default_branch"] = branch
    listed, found, tracked = [], {}, None
    if args.adopt:
        if repository:
            tracked, untracked = git_files(root), set(git_files(root, "-o", "--exclude-standard"))
        listed, truncated = adoption.project_files(root, {*tracked, *untracked} if repository else None)
        found = adoption.inventory(root, listed, truncated)
    files = render(answers, "report" if args.adopt else "required", root, listed, args.openspec)
    variants = spelled(root, files, tracked)
    if "README.md" in variants:
        # People open the README under any spelling: the section goes into the one the project has.
        files = {variants["README.md"] if name == "README.md" else name: data for name, data in files.items()}
    elif "README.md" in files and (readme := adoption.other_readme(root)):
        del files["README.md"]
        warnings.append(f"README.md was not added because a Git host could show it instead of {readme}: say in {readme} that "
                        "python3 scripts/project.py report shows what is in progress, what changed and why, docs/INDEX.md lists "
                        "documentation and decisions, AGENTS.md has the rules for coding agents, and mistakes go to the tracker.")
    if ".project/config.json" in files:
        project_config = json.loads(files[".project/config.json"])
        project_config["integrations"]["repository_url"] = address
        files[".project/config.json"] = json_bytes(project_config)
    report, seen = None, contents(root, files)
    if args.adopt:
        writes, entries, report = adoption.prepare(root, files, safe_path, PROJECT_OWNED, variants, found)
        warnings += unsaved_work(root, "setup", writes)
        conflicts = report["blocking_collisions"]
        if component:
            # No review file is written in an application repository: report only what was touched.
            report = {key: report[key] for key in ("merged", "preserved", "blocking_collisions", *found, "notes")}
        if safe_path(root, ".project/adoption.json").exists():
            conflicts.append(".project/adoption.json")
    else:
        writes = files
        entries = {name: adoption.metadata(data, adoption.ownership(name, data, PROJECT_OWNED), name)
                   for name, data in files.items()}
        conflicts = [name for name in files if safe_path(root, name).exists()]
    blocked = {**obstacles(root, [*writes, STATE], variants), **unlike_index(root, [*entries, STATE])}
    if conflicts or blocked:
        emit({"status": "conflict", "files": sorted({*conflicts, *blocked}), "obstacles": blocked, "writes": 0,
              "warnings": warnings,
              "message": "No files written: listed paths already contain content "
                         "different from the standard's reserved content.",
              "next": "On the adoption branch, move or rename each listed path (and its references), "
                      "or follow the reason given for it, then preview again."})
        return 2
    if report and not component:
        writes[".project/adoption.json"] = json_bytes(report)
        entries[".project/adoption.json"] = adoption.metadata(writes[".project/adoption.json"], "project", ".project/adoption.json")
    state = {"schema_version": 1, "template_version": VERSION, "answers": answers, "files": entries}
    outer = None if repository else enclosing_repository(root)
    if outer:
        warnings.append(f"Destination is inside repository {outer}. The standard expects the root of the "
                        "repository: CI and hooks are not discovered in a subdirectory. "
                        "No nested repository is created.")
    git_init = bool(args.git and not repository and not outer)
    if repository or git_init:
        warnings += ignored_files(root, [*entries, STATE], writes, repository)
    if repository and ".gitignore" in writes and args.adopt:
        warnings += hidden_by_new_rules(root, adoption.block_content(writes[".gitignore"], ".gitignore"), untracked)
    if args.apply:
        apply_files(root, seen, writes, state, "init", git_init, branch)
    options = {key: answers[key] for key in CHOICES}
    options["default_branch"] = branch
    emit({"status": "created" if args.apply else "plan", "path": str(root),
          "version": VERSION, "options": options, "files": sorted([*writes, STATE]), "git_init": git_init,
          "warnings": warnings, "adoption": report, "remote_operations": [],
          "suggested_names": None if component else suggested_names(answers),
          "next": {"component": "In AGENTS.md, outside the managed section, write the verification command for this "
                                "repository and its conventions; register the same command in the workspace with "
                                "project.py repo. AGENTS.md, CLAUDE.md and .project/ files are added: "
                                "exclude them from release archives.",
                   "workspace": "Register repositories with project.py repo, clone them with repos --apply, then configure "
                                "integrations, the hub page and checks."}.get(
              answers["kind"], "Complete .project/config.json and the review listed in .project/adoption.json."
              if report else "Complete .project/config.json, then integrations and checks.")})
    return 0


def recorded_bases(root, disputed):
    """Versions that the project received, recovered from its own Git history by their recorded hash."""
    history = git(root, "log", "--all", "--full-history", "--max-count=2000", "--format=", "--raw",
                  "--no-abbrev", "--no-renames", "--", *disputed)
    objects = dict.fromkeys(re.findall(rb"^:\d+ \d+ [0-9a-f]+ ([0-9a-f]+) ", history.stdout, re.M))
    stream = io.BytesIO(git(root, "cat-file", "--batch", data=b"".join(name + b"\n" for name in objects)).stdout)
    bases = {}
    while header := stream.readline():
        if header.endswith(b" missing\n"):
            continue
        data = stream.read(int(header.split()[-1]) + 1)[:-1].replace(b"\r\n", b"\n")
        for name, item in disputed.items():
            try:
                content = adoption.block_content(data, name) if item["section"] else data
            except ValueError:
                continue
            if digest(content) == item["base_hash"]:
                bases[name] = content
    return bases


def three_way(base, project, incoming):
    """Text merge of both changes and whether it is free of conflicts; None when Git cannot merge the content."""
    with tempfile.TemporaryDirectory() as folder:
        for side, data in (("project", project), ("base", base), ("skill", incoming)):
            (Path(folder) / side).write_bytes(data)
        merged = git(folder, "merge-file", "-p", "--diff3", "-L", "project", "-L", "base", "-L", "skill",
                     "project", "base", "skill")
    return (merged.stdout, merged.returncode == 0) if 0 <= merged.returncode < 128 and (merged.stdout or not project) else (None, None)


def suggest_merges(root, disputed, save):
    """Diffs of the disputed files and, on --apply, versions to merge from in a folder that Git ignores."""
    bases, diffs, merges = recorded_bases(root, disputed) if disputed else {}, {}, {}
    if save and disputed:
        # Component repositories have no rule for this folder: it ignores itself.
        write_atomic(safe_path(root, SUGGESTIONS + "/.gitignore"), b"*\n")
    for name, item in disputed.items():
        base, project, incoming = bases.get(name), item["project"], item["incoming"]
        merged, clean = three_way(base, project, incoming) if base is not None else (None, None)
        diffs[name] = (unified(project, incoming, name, ("project", "skill")) if base is None
                       else unified(base, project, name, ("base", "project")))
        merges[name] = {"base_found": base is not None, "clean": clean}
        if save:
            if merged is not None and item["section"]:
                merged = adoption.replace_block(item["original"], merged, name)
            elif merged is not None and b"\r\n" in item["original"]:
                merged = merged.replace(b"\n", b"\r\n")
            for side, data in (("base", base), ("incoming", incoming), ("merged", merged)):
                if data is None:
                    continue
                merges[name][side] = f"{SUGGESTIONS}/{name}.{side}"
                path = safe_path(root, merges[name][side])
                if side == "merged" and path.is_file() and path.read_bytes() != data:
                    # Someone may have started to resolve it, and Git could not bring it back.
                    number = next(number for number in count(1) if not os.path.lexists(f"{path}.{number}"))
                    os.replace(path, f"{path}.{number}")
                    merges[name]["earlier"] = f"{merges[name][side]}.{number}"
                write_atomic(path, data)
    return diffs, merges


def update(args, root):
    state = load_state(root)
    original_version = state["template_version"]
    if version_tuple(original_version) > version_tuple(VERSION):
        raise Problem(f"The project uses standard {original_version}, newer than this skill ({VERSION}). "
                      "Update the skill: no file will be downgraded.")
    if args.workspace_url:
        if state["answers"]["kind"] != "component":
            raise Problem("--workspace-url is only valid for a component repository.")
        state["answers"]["workspace_url"] = args.workspace_url.rstrip("/")
        validate_answers(state["answers"])
    incoming = render(state["answers"], openspec=args.openspec or uses_openspec(root, state))
    readme = spelled(root, incoming).get("README.md")
    if adoption.other_readme(root):
        incoming.pop("README.md", None)  # A second README could hide the one that the project has.
    elif readme:
        incoming = {readme if name == "README.md" else name: data for name, data in incoming.items()}
        if "README.md" in state["files"]:
            state["files"][readme] = state["files"].pop("README.md")
    # GitLab manifests predating the official adapter were produced by a local fork.
    # Its recorded hashes identify that fork's templates, so differences need review.
    fork_baseline = state["answers"]["provider"] == "gitlab" and version_tuple(original_version) < (1, 2, 0)
    seen = contents(root, [*incoming, STATE])
    keep, restore = set(args.keep), set(args.restore)
    unknown = sorted((keep | restore) - incoming.keys())
    if unknown:
        raise Problem(f"--keep or --restore names files not managed by the standard: {unknown}")
    missing = missing_files(root, state, incoming)
    if args.openspec:
        restore |= {name for name in missing if OPENSPEC_FILES.match(name)}
    removed = [name for name, entry in state["files"].items()
               if entry.get("ownership") == "block" and name in incoming and name not in missing
               and not adoption.has_markers((root / name).read_bytes(), name)]
    if present := sorted(restore - {*missing, *removed}):
        raise Problem(f"--restore applies only to missing files and removed sections; these are not: {present}")
    # A conflict needs three different versions: the recorded upstream base, the project and the skill.
    # --keep leaves the project version in place and records the skill version as the new base.
    changes, conflicts, disputed, adopted, kept = {}, {}, {}, {}, []
    # Git on Windows often checks text files out with CRLF. Managed content is compared with LF
    # endings, and a file that had CRLF gets them back when it is rewritten.
    windows = set()

    def dispute(name, project, new, base_hash, section, original):
        disputed[name] = {"project": project, "incoming": new, "section": section, "original": original,
                          "base_hash": None if fork_baseline else base_hash}

    for name, data in incoming.items():
        prior = state["files"].get(name)
        ownership = adoption.ownership(name, data, PROJECT_OWNED)
        path = safe_path(root, name)
        original = path.read_bytes() if path.is_file() else None
        current = None if original is None else original.replace(b"\r\n", b"\n")
        section = prior is not None and prior.get("ownership") == "block"
        if name in restore:
            whole = not section or (current is None and ownership == "block")
            changes[name] = data if whole else adoption.replace_block(
                original or b"", adoption.managed_body(name, data), name, append=True)
            adopted[name] = adoption.metadata(changes[name], ownership if whole else "block", name)
            continue
        if section:
            new_body = adoption.managed_body(name, data).rstrip(b"\n") + b"\n"
            base = prior["block_sha256"]
            if current is None or name in removed:
                # Deleted by the project: only a different upstream section is worth a decision.
                if digest(new_body) == base:
                    continue
                if name in keep:
                    adopted[name] = {"sha256": digest(current or b""), "ownership": "project"}
                    kept.append(name)
                else:
                    conflicts[name] = ("The project removed this managed section and the standard changed it. "
                                       "Use --keep to leave it out from now on, or --restore to bring it back.")
                continue
            try:
                current_body = adoption.block_content(current, name)
            except ValueError as error:
                first, last = (marker.decode().strip() for marker in adoption.markers(name))
                conflicts[name] = (f"{error}. Keep exactly one line {first} before the section and one line {last} after it; "
                                   "--keep does not apply here.")
                continue
            new_body = adoption.managed_body(name, data, current_body).rstrip(b"\n") + b"\n"
            new_hash = digest(new_body)
            if current_body == new_body:
                adopted[name] = adoption.metadata(current, "block", name)
            elif new_hash == base:
                pass  # Upstream unchanged: a local edit inside the section is not a conflict.
            elif digest(current_body) == base and not fork_baseline:
                # Preserve every byte outside the managed section, even with mixed line endings.
                changes[name] = adoption.replace_block(original, new_body, name)
                adopted[name] = adoption.metadata(changes[name], "block", name)
            elif name in keep:
                adopted[name] = {**adoption.metadata(current, "block", name), "block_sha256": new_hash}
                kept.append(name)
            else:
                dispute(name, current_body, new_body, base, True, original)
            continue
        if prior and (name in PROJECT_OWNED or prior.get("ownership") == "project"):
            continue
        if name in PROJECT_OWNED and prior is None:
            if current is not None and name in {".claude/settings.json", ".codex/hooks.json"}:
                merged = adoption.merge_hooks(original, data, name)
                if merged != original:
                    changes[name] = merged
                adopted[name] = adoption.metadata(merged, "project", name)
            elif current is None:
                changes[name] = data
                adopted[name] = adoption.metadata(data, "project", name)
            else:
                adopted[name] = adoption.metadata(current, "project", name)
            continue
        old_hash = prior["sha256"] if prior else None
        new_hash = digest(data)
        if original is not None and b"\r\n" in original:
            windows.add(name)
        # A release can turn a whole file into a managed section. An edited project file that already
        # carries the markers follows only its section from now on.
        if ownership == "block" and current is not None and adoption.has_markers(current, name):
            body = adoption.block_content(data, name)
            if adoption.block_content(current, name) == body or name in keep:
                adopted[name] = {**adoption.metadata(current, "block", name), "block_sha256": digest(body)}
                kept += [name] if name in keep else []
                continue
        if current is not None and digest(current) == new_hash:
            adopted[name] = adoption.metadata(data, ownership, name)
        elif (current is None and prior is None) or (current is not None and digest(current) == old_hash and not fork_baseline):
            changes[name] = data
            adopted[name] = adoption.metadata(data, ownership, name)
        elif new_hash != old_hash:
            if name in keep:
                adopted[name] = {"sha256": new_hash, "ownership": "template"}
                kept.append(name)
            elif current is None:
                conflicts[name] = ("The project deleted this file and the standard changed it. Use --keep to leave it out, "
                                   "or --restore to bring it back.")
            else:
                dispute(name, current, data, old_hash, False, original)
        # An unchanged upstream template never resurrects a user-deleted file.
    conflicts.update(obstacles(root, changes, spelled(root, changes)))
    conflicts.update(unlike_index(root, [*changes, *conflicts]))
    # A conflict settled by taking the new version whole belongs to this update as well.
    generated = {**state["files"], **{name: item for name, item in adopted.items() if item["ownership"] == "template"}}
    # Sections that someone brought to the new version by hand are part of it too.
    settled = {name for name, item in adopted.items() if name not in changes
               and item.get("block_sha256") != state["files"].get(name, {}).get("block_sha256")}
    caution = unsaved_work(root, "update", changes, generated, {*keep, *restore, *conflicts, *disputed, *settled})
    caution += update_warnings(root, bool(changes or conflicts or disputed))
    caution += [f"The managed section of {name} was removed: its instructions no longer apply and are not updated. "
                f"Bring it back with --restore {name}." for name in removed if name not in {*restore, *conflicts, *kept}]
    if conflicts or disputed:
        diffs, merges = suggest_merges(root, disputed, args.apply)
        emit({"status": "conflict", "files": sorted({**conflicts, **diffs}), "diffs": {**conflicts, **diffs},
              "merges": merges, "writes": 0, "warnings": caution,
              "message": "No project files written. Each diff names its two sides: base is the version the project received, "
                         "project is the current content and skill is the new version.",
              "next": ("Edit each project file on a branch, starting from its .merged version where one is listed, and review "
                       "the result: a merge without conflicts is not proof that it works. " if args.apply else
                       "Run the same command with --apply to save the base, incoming and merged versions of each file under "
                       f"{SUGGESTIONS}/, which Git ignores; project files stay unchanged while a conflict remains. ")
                      + "Then retry with --keep PATH for each file whose project version is final."})
        return 2
    unused = sorted(keep - set(kept))
    if unused:
        raise Problem(f"--keep applies only to conflicting files; these are not: {unused}")
    changes = {name: data.replace(b"\n", b"\r\n") if name in windows else data for name, data in changes.items()}
    if is_repository(root):
        caution += ignored_files(root, [*(name for name in incoming if (root / name).is_file() or name in changes), STATE],
                                 changes, True)
    settings = {}
    if ".project/config.json" in incoming and (root / ".project/config.json").is_file():
        try:
            config = read_json(root / ".project/config.json", ".project/config.json")
            settings = {key: value for key, value in json.loads(incoming[".project/config.json"]).items() if key not in config}
        except Problem as error:
            caution.append(str(error))
    stubs = unfilled_stubs(root, state, incoming)
    if args.apply:
        state["files"].update(adopted)
        state["template_version"] = VERSION
        apply_files(root, seen, changes, state, "update")
    emit({"status": "updated" if args.apply else "plan", "path": str(root),
          "from_version": original_version,
          "to_version": VERSION, "files": sorted(changes), "kept_project_versions": sorted(kept),
          "missing_managed_files": sorted(set(missing) - restore), "unfilled_stubs": stubs, "new_settings": settings,
          "warnings": caution,
          "preserved_project_files": sorted(name for name in PROJECT_OWNED if name in incoming),
          "remote_operations": []})
    return 0


def unfilled_stubs(root, state, incoming):
    """Topic documents that earlier versions added and nobody has written: fill or delete them."""
    files, own = state["files"], set()
    if ".project/adoption.json" in files:
        try:
            own = set(json.loads((root / ".project/adoption.json").read_text(encoding="utf-8"))["preserved"])
        except (OSError, ValueError, KeyError, TypeError):
            return []  # Without this record a document of the project could be mistaken for a stub.
    return sorted(name for name, entry in files.items()
                  if name.startswith("docs/") and name not in incoming and name not in own and (root / name).is_file()
                  and digest((root / name).read_bytes().replace(b"\r\n", b"\n")) == entry["sha256"])


def update_warnings(root, changing_templates):
    if not changing_templates:
        return git_cautions(root)
    return git_cautions(root) + [
        "Managed instructions and templates are supplied in English; an update may replace their previous language. "
        "Project-owned documents and content_language are preserved. Review references/update.md#language before applying."
    ]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    probe = sub.add_parser("inspect", help="Compare local checkouts, templates and checkpoints without fetching.")
    probe.add_argument("destination", type=Path)
    probe.add_argument("--target", help="Local ref to compare, e.g. origin/develop. Defaults to the tracked upstream.")
    probe.add_argument("--task", help="Highlight worktrees and checkpoint paths for this exact task ID.")
    create = sub.add_parser("init", help="Plan or create a project.")
    create.add_argument("destination", type=Path)
    create.add_argument("--name", required=True)
    create.add_argument("--slug")
    create.add_argument("--provider", choices=sorted(PUBLIC_PROVIDERS.values()), default="github")
    create.add_argument("--tracker", choices=["jira", "github"], default="jira")
    create.add_argument("--profile", choices=["generic", "web"], default="generic")
    create.add_argument("--kind", choices=["single", "workspace", "component"], default="single",
                        help="single: one repository; workspace: a project with multiple repositories; "
                             "component: an application repository belonging to a workspace.")
    create.add_argument("--workspace-url", help="Workspace URL for --kind component; it can be added later with update.")
    create.add_argument("--default-branch", metavar="NAME",
                        help="Branch that changes land on. Detected from Git when omitted.")
    create.add_argument("--adopt", action="store_true")
    create.add_argument("--git", action="store_true", help="Initialize Git without commits or remotes.")
    revise = sub.add_parser("update", help="Update managed files, preserving project changes.")
    revise.add_argument("destination", type=Path)
    revise.add_argument("--workspace-url", help="Link a component repository to the now-known workspace.")
    revise.add_argument("--keep", action="append", default=[], metavar="PATH",
                        help="Resolve a conflict by keeping the project version; repeatable.")
    revise.add_argument("--restore", action="append", default=[], metavar="PATH",
                        help="Write a missing managed file or a removed section again; repeatable.")
    resume = sub.add_parser("recover", help="Resume an interrupted init/update from its saved local plan.")
    resume.add_argument("destination", type=Path)
    for command in [create, revise]:
        command.add_argument("--openspec", action="store_true",
                             help="Add the pinned files that project.py openspec needs. Later updates keep them.")
    for command in [create, revise, resume]:
        command.add_argument("--apply", action="store_true", help="Write the planned files.")
    args = parser.parse_args()
    if args.destination.is_symlink():
        raise Problem("Destination cannot be a symbolic link.")
    root = args.destination.expanduser().resolve()
    if args.action == "inspect":
        import inspection
        report = inspection.inspect(root, VERSION, args.target, args.task)
        emit(report)
        return 0 if report["status"] == "inspected" else 2
    if root == PACKAGE or PACKAGE in root.parents:
        raise Problem("Generate the project outside the skill directory.")
    if root.exists() and not root.is_dir():
        raise Problem("Destination must be a directory.")
    if args.action != "recover" and safe_path(root, PENDING).exists():
        raise Problem("Incomplete operation: run framework.py recover DIRECTORY, then add --apply.")
    if (args.action != "recover" and safe_path(root, PENDING_IGNORE).exists() and is_repository(root)
            and git(root, "check-ignore", "-q", PENDING).returncode):
        raise Problem(f"Git would include the recovery journal {PENDING}. Add framework-pending.json to "
                      f"{PENDING_IGNORE} before continuing.")
    try:
        return globals()[args.action](args, root)
    except (Problem, OSError, KeyboardInterrupt) as caught:
        error = Problem("Interrupted from the keyboard.") if isinstance(caught, KeyboardInterrupt) else caught
        if not safe_path(root, PENDING).is_file():
            raise error from None
        try:
            report = interruption(root, error)
        except (Problem, OSError, ValueError, KeyError, TypeError):
            raise error from None  # An unreadable journal cannot say what was written.
        emit(report)
        return 2


if __name__ == "__main__":
    # A redirected stream on Windows uses a legacy code page: the output is UTF-8 JSON everywhere.
    sys.stdout.reconfigure(encoding="utf-8", errors="backslashreplace")
    try:
        sys.exit(main())
    except (Problem, OSError, ValueError, KeyError, TypeError) as error:
        emit({"status": "error", "message": str(error)})
        sys.exit(2)
