#!/usr/bin/env python3
"""Project state, repositories, documents, checks, checkpoints and change tracking (Python >=3.10)."""
from __future__ import annotations

import argparse
import errno
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import shlex
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import time
from urllib.parse import unquote, urlsplit

try:
    import fcntl
except ImportError:  # Windows: the same lock is taken on the first byte of the file.
    fcntl = None
    import msvcrt

ROOT = Path(__file__).resolve().parent.parent
CONFIG = ".project/config.json"
REPORT = ".project/local/verification.json"
LOGS = ".project/local/logs"
DEPENDENCIES = ".project/dependencies.json"
OPENSPEC_CONFIG = "openspec/config.yaml"
SKIP = {".git", "node_modules", ".venv", "venv", "__pycache__", ".pytest_cache", "dist", "build", "coverage"}
# Claude Code keeps parallel worktrees here: they are other checkouts, never sources of this one.
WORKTREES = ".claude/worktrees/"
LOCAL = (".project/local/", "docs/tasks/", WORKTREES)
CHANGES = ("--untracked-files=normal", "--ignore-submodules=none")
OWN_FILES = ("--", ".", ":(exclude,top)" + WORKTREES.rstrip("/"))
NAME = re.compile(r"[a-z0-9][a-z0-9-]{0,59}")
DOCUMENT_TYPES = ("api", "flow", "infrastructure", "other")
AUTOMATION = ("guided", "automatic", "manual")
# Nothing left to publish: compare with the source, trust the page, or keep the file in the repository only.
COMPLETE = {"current", "page_authoritative", "repository_only"}
TASK = r"[A-Za-z0-9][A-Za-z0-9_-]{0,79}"
STATUSES = ("todo", "in_progress", "blocked", "review", "done")
TRACKING = {"mode": "report", "accept_pull_requests": True, "since": "", "explained": []}
TO_FILL = "<!-- to fill -->"
COMMANDS = 'for example [["npm", "test"]]'
PIPELINES = {"github": ".github/workflows/ci.yml", "bitbucket": "bitbucket-pipelines.yml", "gitlab": ".gitlab-ci.yml"}
WORDS = 200
# What project_history.tasks_elsewhere returns when there is nothing to read.
NOTHING_ELSEWHERE = {"tasks": [], "omitted": 0, "finished_elsewhere": [], "landed_here": [], "refs_checked": 0, "refs_total": 0,
                     "fetched_at": None, "partial_view": None, "fetch_command": None, "unreadable": 0, "error": None}


def emit(value):
    print(json.dumps(value, ensure_ascii=False, indent=2))


def stamp():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def flat(text, width=160):
    """Recorded text is data: one bounded line, without control, invisible or direction-changing characters."""
    text = " ".join("".join(c if c.isprintable() else " " for c in str(text or "")).split())
    return text if len(text) <= width else text[:width - 1].rstrip() + "…"


def quoted(text, width=160):
    return '"' + flat(text, width).replace('"', "'") + '"'


def listed(items, limit=10):
    items = list(items)
    return ", ".join(items[:limit]) + (f" and {len(items) - limit} more" if len(items) > limit else "")


def counted(number, noun):
    return f"{number} {noun}{'' if number == 1 else 's' if noun[-1] != 'h' else 'es'}"


def path_for(relative):
    path = Path(relative)
    # Test the text as given: on Windows str(path) always contains backslashes.
    if path.is_absolute() or ".." in path.parts or "\\" in str(relative):
        raise ValueError("Path not allowed (use / as separator): " + str(relative))
    current = ROOT
    for part in path.parts:
        current /= part
        if current.is_symlink():
            raise ValueError("Symbolic link not allowed: " + current.relative_to(ROOT).as_posix())
    return current


def read_json(relative):
    """Every JSON file of the standard holds one object. Name the damaged file without echoing its content."""
    path = path_for(relative)
    advice = ("Delete it and run verify again." if relative.startswith(".project/local/")
              else "Resolve merge conflicts or restore it from Git.")
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as error:
        raise ValueError(f"{relative}: invalid JSON at line {error.lineno}. {advice}") from None
    except UnicodeDecodeError:
        raise ValueError(f"{relative}: not UTF-8 text. {advice}") from None
    if not isinstance(value, dict):
        raise ValueError(f"{relative}: expected a JSON object. {advice}")
    return value


def save_json(relative, data):
    save_text(relative, json.dumps(data, ensure_ascii=False, indent=2) + "\n")


def save_text(relative, text):
    path = path_for(relative)
    path.parent.mkdir(parents=True, exist_ok=True)
    # mkstemp creates 0600 files: keep an existing mode, otherwise honor the umask.
    try:
        mode = stat.S_IMODE(path.stat().st_mode)
    except FileNotFoundError:
        umask = os.umask(0)
        os.umask(umask)
        mode = 0o666 & ~umask
    fd, temporary = tempfile.mkstemp(prefix=".project-", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as stream:
            stream.write(text)
        os.chmod(temporary, mode)
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


@contextmanager
def local_lock(name, wait=False):
    """Process lock held through the operating system, which releases it even after a killed process."""
    path = path_for(f".project/local/locks/{name}.lock")
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a") as stream:
        deadline = time.monotonic() + 30
        while True:
            try:
                if fcntl:
                    fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
                else:
                    stream.seek(0)
                    msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
                break
            except OSError as error:
                if error.errno not in {errno.EACCES, errno.EAGAIN, errno.EDEADLK}:
                    raise  # Unsupported locking or I/O errors must not become an endless retry.
                if not wait or time.monotonic() >= deadline:
                    raise ValueError("Another operation holds the local lock; wait and retry.") from None
                time.sleep(0.1)
        try:
            yield
        finally:
            if fcntl:
                fcntl.flock(stream, fcntl.LOCK_UN)
            else:
                stream.seek(0)
                msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)


def validate_https(value):
    # Same rule as preflight.clean_url: a link saved here must never break the session checks.
    try:
        parsed = urlsplit(value)
        valid = (parsed.scheme == "https" and parsed.hostname and not parsed.username and not parsed.password
                 and not parsed.query and not parsed.fragment and parsed.port in (None, 443))
    except ValueError:
        valid = False  # The parser's own message would repeat part of the address.
    if not valid:
        raise ValueError("Use an HTTPS URL without credentials, queries, fragments or custom ports.")
    return value.rstrip("/")


def one_line(text, limit):
    if not text.strip() or len(text) > limit or any(ord(c) < 32 for c in text):
        raise ValueError(f"Use one line of text, at most {limit} characters.")
    return text.strip()


def check_commands(commands):
    if not isinstance(commands, list):
        raise ValueError("commands must be a list of argument arrays.")
    for command in commands:
        if not isinstance(command, list) or not command or any(not isinstance(x, str) or not x for x in command):
            raise ValueError("Each command must be an array of nonempty strings; no implicit shell.")


def tracking(value):
    """Settings of trace with their defaults. Missing keys stay missing in the file: saving a link must not add them."""
    settings = value.get("tracking", {})
    if not isinstance(settings, dict) or set(settings) - set(TRACKING):
        raise ValueError("tracking accepts only: " + ", ".join(TRACKING) + ".")
    settings = {**TRACKING, **settings}
    if settings["mode"] not in ("required", "report") or not isinstance(settings["accept_pull_requests"], bool):
        raise ValueError("tracking: mode is required or report; accept_pull_requests is true or false.")
    commit = r"[0-9a-fA-F]{7,64}"
    if not isinstance(settings["since"], str) or (settings["since"] and not re.fullmatch(commit, settings["since"])):
        raise ValueError("tracking.since must be empty or a commit SHA.")
    explained = settings["explained"]
    if not isinstance(explained, list) or any(
            not isinstance(item, dict) or set(item) != {"commit", "reason"}
            or not isinstance(item["commit"], str) or not re.fullmatch(commit, item["commit"])
            or not isinstance(item["reason"], str) or not item["reason"].strip() for item in explained):
        raise ValueError("tracking.explained must list objects with a commit SHA and a nonempty reason.")
    return settings


def canonical_task(value, text):
    """Compare only recognized tracker IDs across old and new filename spellings."""
    if value["tracker"] == "github" and re.fullmatch(r"#?\d+", text):
        return "GH-" + text.lstrip("#")
    key, _, number = text.upper().rpartition("-")
    linked = [link.get("project_key") for link in value.get("map_links", [])]
    return text.upper() if key and number.isdecimal() and key in ("GH", value["integrations"]["jira_project_key"], *linked) else text


def task_id(value, text):
    """Keep the filename of an existing task. Use the tracker's spelling for a new one."""
    text = canonical_task(value, text)
    existing = sorted(path.stem for path in path_for("docs/tasks").glob("*.json")
                      if re.fullmatch(TASK, path.stem) and canonical_task(value, path.stem) == text)
    if len(existing) > 1:
        raise ValueError(f"Multiple checkpoints for {text}. Reconcile these files in docs/tasks before saving: "
                         + ", ".join(name + ".json" for name in existing))
    if existing:
        return existing[0]
    if not re.fullmatch(TASK, text):
        raise ValueError("Invalid task ID: use APP-123, or GH-12 for GitHub issue 12.")
    return text


def config():
    value = read_json(CONFIG)
    if value.get("schema_version") != 2:
        raise ValueError("Unsupported configuration schema.")
    if value.get("provider") not in PIPELINES or value.get("tracker") not in {"jira", "github"}:
        raise ValueError("Invalid provider/tracker.")
    if value["provider"] != "github" and value["tracker"] == "github":
        raise ValueError("The GitHub Issues adapter requires a GitHub repository.")
    if value.get("kind") not in {"single", "workspace"}:
        raise ValueError("kind must be single or workspace.")
    language = value.setdefault("content_language", "")
    if not isinstance(language, str) or (language and one_line(language, 80) != language):
        raise ValueError("content_language must be empty or a confirmed language on one line (max 80 characters).")
    check_commands(value.get("commands"))
    timeout = value.setdefault("command_timeout_seconds", 600)
    if not isinstance(timeout, int) or not 1 <= timeout <= 7200:
        raise ValueError("Command timeout: integer from 1 to 7200 seconds.")
    names = set()
    for entry in value.setdefault("repositories", []):
        if not isinstance(entry, dict) or not NAME.fullmatch(str(entry.get("name", ""))) or entry["name"] in names:
            raise ValueError("Repository name missing, invalid or duplicated.")
        names.add(entry["name"])
        if entry.get("provider", value["provider"]) not in PIPELINES:
            raise ValueError(f"Unknown provider for repository {entry['name']}.")
        if entry.get("url"):
            validate_https(entry["url"])
        check_commands(entry.setdefault("commands", []))
    if names and value["kind"] != "workspace":
        raise ValueError("repositories is only supported in a workspace.")
    identifiers = set()
    for entry in value.setdefault("documents", []):
        if (not isinstance(entry, dict) or not NAME.fullmatch(str(entry.get("id", ""))) or entry["id"] in identifiers
                or entry.get("type") not in DOCUMENT_TYPES or not isinstance(entry.get("source") or "", str)):
            raise ValueError("Document has an invalid id, type or source.")
        covers = entry.get("covers", {})
        if not isinstance(covers, dict) or any(not re.fullmatch(r"([0-9a-f]{40,64})?", str(oid)) for oid in covers.values()):
            raise ValueError(f"Document {entry['id']}: covers must map paths to Git object IDs. Use doc --covers and --reviewed.")
        identifiers.add(entry["id"])
    navigation = value.get("map_links", [])
    if not isinstance(navigation, list):
        raise ValueError("map_links must be a list of named HTTPS links.")
    for link in navigation:
        if not isinstance(link, dict) or not isinstance(link.get("title"), str) or not isinstance(link.get("url"), str):
            raise ValueError("Each map link needs a title and an HTTPS URL.")
        one_line(link["title"], 160)
        if set(link) - {"title", "url", "project_key"}:
            raise ValueError("Unknown map link field.")
        if any(c.isspace() or c in "<>" for c in link["url"]):
            raise ValueError("Encode spaces and angle brackets in map link URLs.")
        validate_https(link["url"])
        if "project_key" in link and (not isinstance(link["project_key"], str)
                                      or not re.fullmatch(r"[A-Z][A-Z0-9_]{1,19}", link["project_key"])):
            raise ValueError("Invalid Jira project key in map_links.")
    tracking(value)
    if any(not isinstance(value.setdefault(key, {}), dict) for key in ("automation", "integrations")):
        raise ValueError("automation and integrations must be JSON objects.")
    automation = value["automation"]
    for key in ("tracker", "documentation"):
        if automation.setdefault(key, "guided") not in AUTOMATION:
            raise ValueError("automation: use guided, automatic or manual.")
    for key in ("repository_url", "jira_url", "jira_project_key", "confluence_url", "confluence_space_key", "hub_url", "map_url"):
        if not isinstance(value["integrations"].setdefault(key, ""), str):
            raise ValueError(f"integrations.{key} must be text.")
    return value


def git(*arguments, root=None):
    if not shutil.which("git"):
        return None
    result = subprocess.run(["git", "-C", str(root or ROOT), *arguments], capture_output=True)
    return result.stdout if result.returncode == 0 else None


def excluded(value):
    """Paths that never count as sources of the project root."""
    return LOCAL + ("repos/",) if value["kind"] == "workspace" else LOCAL


def source_names(root):
    """Tracked files always count. SKIP only hides local outputs that Git does not track."""
    def split(raw):
        return {p.decode("utf-8", "surrogateescape") for p in raw.split(b"\0") if p}

    def local_output(name):
        return any(part in SKIP for part in Path(name).parts)

    tracked = git("ls-files", "-z", "--cached", root=root)
    if tracked is not None:
        others = git("ls-files", "-z", "--others", "--exclude-standard", root=root) or b""
        return split(tracked) | {name for name in split(others) if not local_output(name)}
    # Without Git, .gitignore cannot be honored: every file outside SKIP is treated as a source.
    found = set()
    for directory, children, files in os.walk(root):
        links = [c for c in children if (Path(directory) / c).is_symlink()]
        children[:] = [c for c in children if c not in SKIP]
        found.update((Path(directory) / name).relative_to(root).as_posix() for name in [*files, *links])
    return {name for name in found if not local_output(name)}


def source_digests(root, skip=LOCAL, strict=False):
    """strict refuses an uninitialized submodule: checks must not run against half a checkout."""
    digests = {}
    # Git lists a submodule as one gitlink, not the files in its checkout.
    stages = git("ls-files", "--stage", "-z", root=root) or b""
    submodules = set()
    for record in stages.split(b"\0"):
        if not record:
            continue
        metadata, name = record.split(b"\t", 1)
        mode, _oid, _stage = metadata.split()
        if mode == b"160000":
            submodules.add(name.decode("utf-8", "surrogateescape"))
    for name in sorted(source_names(root)):
        parts = Path(name).parts
        if name.startswith(skip):
            continue
        if Path(name).is_absolute() or ".." in parts:
            raise ValueError("Invalid path in Git index.")
        path = root / name
        if path.is_symlink():
            content = b"symlink:" + os.fsencode(os.readlink(path))
        elif name in submodules:
            head = git("rev-parse", "HEAD", root=path) if (path / ".git").exists() else None
            if head:
                content = b"submodule:" + head.strip() + b":" + fingerprint(path, skip=(), strict=strict).encode()
            elif strict:
                raise ValueError(f"Uninitialized submodule: {path}. Restore it before verification.")
            else:
                # Recording work in progress must stay possible; no proof made with the submodule matches this.
                content = b"submodule:uninitialized"
        elif path.is_file():
            mode = b"executable:" if path.stat().st_mode & 0o111 else b"file:"
            content = mode + path.read_bytes()
        else:
            content = b"missing"
        digests[name] = hashlib.sha256(content).digest()
    return digests


def fingerprint(root=None, skip=LOCAL, strict=False, digests=None):
    result = hashlib.sha256()
    for name, digest in (source_digests(root or ROOT, skip, strict) if digests is None else digests).items():
        result.update(os.fsencode(name) + b"\0" + digest)
    return result.hexdigest()


def revision(root=None, skip=LOCAL, digests=None):
    root = root or ROOT
    head = git("rev-parse", "HEAD", root=root)
    branch = git("branch", "--show-current", root=root)
    status = git("status", "--porcelain", *CHANGES, *OWN_FILES, root=root)
    return {"git_head": head.decode().strip() if head else None,
            "git_branch": branch.decode().strip() if branch and branch.strip() else None,
            "working_tree_dirty": bool(status.strip()) if status is not None else None,
            "source_fingerprint": fingerprint(root, skip, digests=digests)}


def registered(value):
    return {entry["name"]: entry for entry in value["repositories"]}


def repository_identity(path):
    top = git("rev-parse", "--show-toplevel", root=path)
    common = git("rev-parse", "--git-common-dir", root=path)
    # Compare the folders, not their names: macOS and Windows accept other letter cases and Unicode forms of a path.
    if not top or not common or not os.path.samefile(os.fsdecode(top).strip(), path):
        raise ValueError(f"Not a Git repository root: {path}.")
    directory = (path / os.fsdecode(common).strip()).stat()
    return directory.st_dev, directory.st_ino


def remote_key(url):
    """Compare the declared host and complete namespace across HTTPS and SSH transports."""
    if "://" not in url:
        scp = re.fullmatch(r"(?:[^@/:]+@)?([^/:]+):(.+)", url)
        if not scp:
            return None
        url = f"ssh://{scp[1]}/{scp[2]}"
    try:
        parts = urlsplit(url)
        ports = {"https": 443, "ssh": 22}
        if (parts.scheme not in ports or not parts.hostname or parts.query or parts.fragment
                or parts.port not in (None, ports[parts.scheme])):
            return None
    except ValueError:
        return None
    path = parts.path.strip("/").removesuffix(".git")
    if any(segment in ("", ".", "..") for segment in path.split("/")):
        return None
    return parts.hostname, path


def git_setting(path, key):
    """Read one declared value, before Git expands local url.*.insteadOf transport aliases."""
    values = git("config", "--null", "--get-all", key, root=path)
    if values is None:
        return None
    return os.fsdecode(values[:-1]) if values.count(b"\0") == 1 else ""


def branch_remote(path, branch):
    remote = git_setting(path, f"branch.{branch}.remote") if branch else None
    return "origin" if remote in (None, ".") else remote  # "." means that the branch tracks a local one.


def remote_mismatch(entry, path, branch):
    if not entry.get("url"):
        return None  # Local-only project: worktree identity still applies.
    url = git_setting(path, f"remote.{branch_remote(path, branch)}.url")
    expected = remote_key(entry["url"])
    return not expected or remote_key(url or "") != expected


def main_clone(name):
    """The clone of a component in the main checkout: repos/ is ignored, so a linked worktree starts without it."""
    common = git("rev-parse", "--git-common-dir")
    main = (ROOT / os.fsdecode(common).strip()).resolve().parent if common else ROOT
    clone = main / "repos" / name
    return clone if main != ROOT and (clone / ".git").exists() else None


def reuse_clone(clone, name):
    return ("This is a linked worktree and the main checkout has the clone. Add a worktree of it here: "
            f"git -C {shlex.quote(str(clone))} worktree add --detach {shlex.quote(str(ROOT / 'repos' / name))}")


def checkouts(value, selectors):
    """Resolve NAME or NAME=PATH: repos/NAME by default, or a worktree of that repository."""
    known, result = registered(value), {}
    for selector in selectors:
        name, _, override = selector.partition("=")
        if name not in known:
            raise ValueError(f"Unregistered repository: {name}. Use project.py repo to register it.")
        if name in result:
            raise ValueError(f"Duplicate repository selector: choose one checkout for {name}.")
        if override:
            path = Path(override).expanduser()
            path = (path if path.is_absolute() else Path.cwd() / path).resolve()
        else:
            path = path_for("repos/" + name)
        clone = path_for("repos/" + name)
        reference = clone if (clone / ".git").exists() else main_clone(name)
        if not (path / ".git").exists():
            raise ValueError(f"Repository {name} missing at {path}: " + (
                reuse_clone(reference, name) if reference and not override else "run project.py repos --apply."))
        if not reference:
            raise ValueError(f"Repository {name} has no clone in repos/ to compare {path} with: run project.py repos --apply.")
        if repository_identity(path) != repository_identity(reference):
            raise ValueError(f"Path {path} is not a worktree of repository {name}.")
        branch = os.fsdecode(git("branch", "--show-current", root=path) or b"").strip()
        if remote_mismatch(known[name], path, branch):
            remote = branch_remote(path, branch)
            # A branch can name a full URL as its remote, credentials included.
            remote = f"remote {remote}" if re.fullmatch(r"[\w./-]+", remote) else "the remote of this branch"
            raise ValueError(f"Repository {name}: missing or mismatched Git remote. Expected {remote} to be "
                             f"{'/'.join(remote_key(known[name]['url']) or ['a valid registered URL'])}. "
                             f"Compare git -C {shlex.quote(str(path))} remote -v with the workspace registry.")
        result[name] = path
    return result


def repository_state(entry):
    path = path_for("repos/" + entry["name"])
    state = {"name": entry["name"], "role": entry.get("role", ""), "url": entry.get("url", ""),
             "path": "repos/" + entry["name"], "cloned": (path / ".git").exists(),
             "default_branch": entry.get("default_branch", "main"), "remote_mismatch": None,
             "commands_configured": bool(entry.get("commands"))}
    if state["cloned"]:
        branch, head, dirty = (git(*argv, root=path) for argv in (
            ("branch", "--show-current"), ("rev-parse", "--short", "HEAD"),
            ("status", "--porcelain", *CHANGES, *OWN_FILES)))
        state.update(branch=(branch or b"").decode().strip() or None, head=(head or b"").decode().strip() or None,
                     dirty=bool(dirty.strip()) if dirty is not None else None)
        state["remote_mismatch"] = remote_mismatch(entry, path, state["branch"])
    elif clone := main_clone(entry["name"]):
        state["main_checkout_clone"] = str(clone)
    return state


def covered(value, path):
    """Repository and path inside it: component sources live in repositories of their own."""
    parts = PurePosixPath(path).parts
    if value["kind"] == "workspace" and parts[:1] == ("repos",) and len(parts) > 1:
        return ROOT / "repos" / parts[1], "/".join(parts[2:])
    return ROOT, "/".join(parts)


def object_at_head(value, path):
    """Git object ID of a file or folder: "" when HEAD does not have it, None when that cannot be known here."""
    root, inner = covered(value, path)
    if root != ROOT and not (root / ".git").exists():
        return None
    # Content IDs survive a squash or rebase of the same change; commit IDs do not.
    found = git("rev-parse", "--verify", "--quiet", "HEAD:" + inner, root=root)
    if found:
        return found.decode().strip()
    return "" if git("rev-parse", "--verify", "--quiet", "HEAD", root=root) else None


def document_states(value):
    states = []
    for entry in value["documents"]:
        if not entry.get("source"):
            # The page itself is the authoritative text (product, business, decisions): nothing to compare.
            state = "page_authoritative" if entry.get("page_url") else "never_published"
        else:
            source = path_for(entry["source"])
            current = hashlib.sha256(source.read_bytes()).hexdigest() if source.is_file() else None
            if current is None:
                state = "missing_source"
            elif not entry.get("page_url") and not value["integrations"].get("confluence_url"):
                state = "repository_only"  # No page exists or can exist: the file is the document.
            elif not entry.get("published_sha256"):
                state = "never_published"
            else:
                state = "current" if entry["published_sha256"] == current else "stale"
        review = [path for path, seen in entry.get("covers", {}).items()
                  if (now := object_at_head(value, path)) is not None and (not now or now != seen)]
        states.append({"id": entry["id"], "type": entry["type"], "title": entry.get("title", ""),
                       "source": entry.get("source") or "", "page_url": entry.get("page_url", ""), "state": state,
                       "review_needed": review})
    return states


def review_command(value, entry, path):
    """How to see what changed in a covered path since the last review of the document."""
    root, inner = covered(value, path)
    seen = entry["covers"][path]
    if not object_at_head(value, path):
        return f"{path} is not in the current commit"
    if not seen:
        return f"{path} was never reviewed"
    if git("cat-file", "-e", seen, root=root) is None:
        return f"{path} changed, earlier version not in this clone"
    component = f" -C {shlex.quote('repos/' + root.name)}" if root != ROOT else ""
    return f"`git{component} diff {seen} {shlex.quote('HEAD:' + inner)}`"


def texts(value):
    """A list in a task record. Someone who edits the file by hand may write one text instead."""
    return [text for text in ([value] if isinstance(value, str) else value if isinstance(value, list) else [])
            if isinstance(text, str) and text.strip()]


def checkpoints():
    """Tasks recorded in this checkout. A damaged file is named and never hides the others."""
    items, damaged = [], {}
    for path in sorted(path_for("docs/tasks").glob("*.json")):
        relative = "docs/tasks/" + path.name
        try:
            item = read_json(relative)
            if any(not isinstance(item.get(key), str) for key in ("id", "summary", "owner", "status")):
                raise ValueError(relative + ": id, summary, owner or status missing. Restore it from Git or save the checkpoint again.")
            recorded = item.get("revision") if isinstance(item.get("revision"), dict) else {}
            if any(recorded.get(key) is not None and not isinstance(recorded[key], str) for key in ("git_head", "git_branch")):
                raise ValueError(relative + ": invalid Git revision. Restore it from Git or save the checkpoint again.")
        except (ValueError, OSError) as error:
            damaged[relative] = str(error) if isinstance(error, ValueError) else relative + ": cannot be read."
            continue
        items.append({**{key: item.get(key) for key in ("id", "summary", "owner", "status", "next_action",
                                                        "repositories", "updated_at")},
                      **{key: texts(item.get(key)) for key in ("blockers", "rejected")},
                      "branch": recorded.get("git_branch"), "commit": (recorded.get("git_head") or "")[:12] or None})
    return items, damaged


def open_tasks():
    items, damaged = checkpoints()
    return sorted((item for item in items if item["status"] != "done"),
                  key=lambda item: str(item["updated_at"]), reverse=True), damaged


def history():
    """Imported on use: doctor has to run, and to name the file, when it is missing."""
    try:
        import project_history
    except ImportError:
        raise ValueError("scripts/project_history.py is missing: restore it from Git or run framework.py update.") from None
    return project_history


def tasks_elsewhere(value, **options):
    try:
        return history().tasks_elsewhere(ROOT, default_branch=value.get("default_branch"),
                                         canonical=lambda task: canonical_task(value, task), **options)
    except ValueError as error:  # A damaged runtime must not hide the tasks of this checkout.
        return {**NOTHING_ELSEWHERE, "error": str(error)}


def open_work(value, checkout, *, max_refs=None):
    """Open tasks of this checkout and what other branches say. Work recorded there as done or merged is not open here."""
    here, damaged = open_tasks()
    other = tasks_elsewhere(value, max_refs=max_refs) if checkout else None
    if other:
        settled = {task["id"] for task in other["finished_elsewhere"] + [task for task in other["tasks"] if task.get("landed")]}
        newer = {task["id"]: {"newer_on": task["branch"]} for task in other["tasks"]}
        here = [{**task, "landed": True} if task["id"] in other["landed_here"] else {**task, **newer.get(task["id"], {})}
                for task in here if task["id"] not in settled]
    return here, damaged, other


def finished_line(tasks, limit=3):
    """An old branch keeps the record of work that was finished elsewhere: nobody should do it again."""
    names = [f"{flat(task['id'], 80)} is recorded as done on {flat(task['branch'], 80)} since {flat(task['updated_at'])[:10]}"
             for task in tasks]
    return f"{listed(names, limit)}: check before continuing {'it' if len(tasks) == 1 else 'them'}."


def unpublished(root):
    try:
        return history().unpublished(root) if (root / ".git").exists() else None
    except ValueError:
        return None


def prose(text):
    """Markdown without code: examples are neither links nor sections to fill."""
    lines, fence, indented, in_list = [], "", False, False
    for line in text.splitlines():
        mark = re.match(r"[\s>]*(?:(?:[-*+]|\d+[.)])\s+)*(`{3,}|~{3,})(.*)", line)
        if fence:
            if mark and mark[1].startswith(fence) and not mark[2].strip():
                fence = ""
            line = ""
        elif mark and "`" not in mark[2]:
            fence, line = mark[1], ""
        elif line.strip() and re.match(r" {4}|\t", line):
            indented = indented or not in_list and not (lines and lines[-1].strip())
            line = "" if indented else line
        elif line.strip():
            indented, in_list = False, bool(re.match(r" {0,3}(?:[-*+]|\d+[.)])\s", line)) or in_list and line[0] == " "
        lines.append(line)
    # A code span ends within its paragraph; an unmatched backtick is plain text.
    return "\n\n".join(re.sub(r"(?<!`)(`+)(?!`)(.+?)(?<!`)\1(?!`)", " ", block, flags=re.S)
                       for block in re.split(r"\n\s*\n", "\n".join(lines)))


def documentation_warnings(value):
    """Links that lead nowhere and sections nobody wrote yet, in the Markdown people read first."""
    broken, unfilled = [], []
    for name in sorted(source_names(ROOT)):
        path = ROOT / name
        if (not name.lower().endswith(".md") or path.is_symlink() or not path.is_file()
                or name not in ("README.md", "AGENTS.md", "CONTRIBUTING.md") and not name.startswith("docs/")):
            continue
        text = prose(path.read_text(encoding="utf-8", errors="replace"))
        if TO_FILL in text and name not in ("AGENTS.md", "CONTRIBUTING.md"):
            unfilled.append(f"{name} ({text.count(TO_FILL)})")
        text = re.sub(r"<!--.*?-->", " ", text, flags=re.S)
        for link in re.findall(r"(?<!\\)\]\(\s*(<[^<>\n]*>|[^\s()<>]+(?:\([^\s()<>]*\)[^\s()<>]*)*)"
                               r"(?:\s+(?:\"[^\"]*\"|'[^']*'|\([^()]*\)))?\s*\)", text):
            # Heading anchors are left out: each renderer builds them with its own rules.
            target = re.split(r"[?#]", link.strip("<>"))[0]
            if not target or target.startswith("/") or re.match(r"[A-Za-z][A-Za-z0-9+.-]*:", target):
                continue
            wanted = Path(os.path.normpath(path.parent / unquote(target)))
            # ../../issues and similar leave the repository on purpose: the Git host resolves them.
            if not wanted.is_relative_to(ROOT) or os.path.lexists(wanted):
                continue
            component = covered(value, wanted.relative_to(ROOT).as_posix())[0]
            if component == ROOT or (component / ".git").exists():  # A component that is not cloned proves nothing.
                broken.append(f"{name} -> {flat(target, 120)}")
    warnings = []
    if broken:
        warnings.append("Broken links in documentation: " + listed(dict.fromkeys(broken)) + ".")
    if unfilled:
        warnings.append(f"Sections still to fill (marked {TO_FILL}): " + listed(unfilled) + ". Write what is known or delete the section.")
    return warnings


def pipelines(value):
    """{path: text without comments} of the files that can run the checks. A project may call them from a workflow of its own."""
    standard = path_for(PIPELINES[value["provider"]])
    files = sorted(standard.parent.glob("*.y*ml")) if value["provider"] == "github" else [standard]
    return {path.relative_to(ROOT).as_posix(): "\n".join(
        line for line in path.read_text(encoding="utf-8", errors="replace").splitlines()
        if line.strip() and not line.lstrip().startswith("#"))
        for path in files if path.is_file()}


def pipeline_warnings(value):
    """A check that CI never runs protects nobody, whatever the settings say."""
    name, gitlab = PIPELINES[value["provider"]], value["provider"] == "gitlab"
    branch, origin = str(value.get("default_branch") or ""), "refs/remotes/origin/"
    head = os.fsdecode(git("symbolic-ref", "--quiet", origin + "HEAD") or b"").strip().removeprefix(origin)
    # Changes may land on main while the host opens on develop, and a copy of one branch cannot tell.
    if (branch and head not in ("", branch) and git("rev-parse", "--verify", "--quiet", origin + branch) is None
            and b"/heads/*:" in (git("config", "--get-all", "remote.origin.fetch") or b"")):
        return [f"The main branch of the remote is {quoted(head, 80)}, but default_branch in {CONFIG} is {quoted(branch, 80)}: "
                "correct it there" + ("." if gitlab else f" and in {name}, otherwise CI does not check what lands on the main branch.")]
    contents = pipelines(value)
    if name not in contents:
        name = next((path for path, content in contents.items() if "project.py" in content), None)
        if not name:
            return []  # Already listed as a missing file.
    text = "\n".join(contents.values())
    if "project.py" not in text:
        return [f"CI never calls scripts/project.py: add the doctor, verify and trace commands to {name}."]
    if tracking(value)["mode"] == "required" and not re.search(r"project\.py[\"']?\s+trace\b", text):
        return ["Tracking is required but CI never runs project.py trace: changes without a recorded reason would land unnoticed. "
                f"Add it to {name}."]
    # GitLab asks the server for the name. A file that lists no branches, or all of them, does not need it, and on
    # Bitbucket `default:` runs for every branch without an entry of its own: it counts when its block has the checks or an alias.
    default = r"^([ \t]*)default:(?:.*\n(?:\1[ \t-].*\n)*?\1[ \t-])?.*(?:project\.py|\s\*\w)"
    if branch and not gitlab and all(branch not in content and re.search(r"^\s*branches:(?!\W*\*)", content, re.M)
                                     and not re.search(default, content, re.M)
                                     for content in contents.values() if "project.py" in content):
        return [f"CI lists the branches to check, but not {quoted(branch, 80)}, the main one: correct the branch in {name}."]
    return []


def openspec_state():
    """OpenSpec is optional: it is in use once its skills or its own files exist."""
    settings = read_json(DEPENDENCIES)["openspec"] if path_for(DEPENDENCIES).is_file() else {}
    expected = settings.get("skills", ["openspec-propose"])
    missing = {client: [skill for skill in expected if not (ROOT / directory / skill / "SKILL.md").is_file()]
               # OpenSpec may create supported client links into the shared .agents directory.
               for client, directory in {"codex": ".agents/skills", "claude": ".claude/skills"}.items()}
    folder = ROOT / "openspec"
    in_use = (any(len(names) < len(expected) for names in missing.values())
              or folder.is_dir() and any(p.name != "config.yaml" and not p.name.startswith(".") for p in folder.iterdir()))
    if not in_use or not settings:  # Without the pinned files the project runs OpenSpec its own way.
        return {"openspec_in_use": in_use}, []
    # The CLI lives in .project/local, which Git ignores: a clone on another computer has the workflows only.
    local_cli = (ROOT / ".project/local/openspec/node_modules/@fission-ai/openspec/bin/openspec.js").is_file()
    warnings = []
    if any(missing.values()):
        warnings.append("OpenSpec workflows not installed: run this script's openspec command when needed.")
    elif not local_cli:
        warnings.append("Local OpenSpec CLI missing on this computer: run python3 scripts/project.py openspec --apply.")
    return {"openspec_in_use": True, "openspec_version": settings.get("version"),
            "openspec_clients_ready": {client: not names for client, names in missing.items()},
            "openspec_missing_skills": missing, "openspec_local_cli": local_cli}, warnings


def doctor(_args):
    import preflight as checks
    os.environ["GIT_NO_LAZY_FETCH"] = "1"  # In a partial clone, looking for an old file version would download it.
    value = config()
    # An adopted project keeps the index it already had, in its own spelling.
    index = next((path.name for path in path_for("docs").glob("*") if path.name.lower() == "index.md"), "INDEX.md")
    required = ["AGENTS.md", "CLAUDE.md", ".project/WORKFLOW.md", ".project/INTEGRATIONS.md", ".project/TEMPLATES.md",
                ".project/REVIEW.md", "scripts/preflight.py", "scripts/project_history.py", "docs/" + index,
                ".project/template-state.json"]
    missing = [item for item in required if not path_for(item).is_file()]
    pipeline = PIPELINES[value["provider"]]
    if not path_for(pipeline).is_file() and not any("project.py" in text for text in pipelines(value).values()):
        missing.append(pipeline)
    workspace = value["kind"] == "workspace"
    commands = any(entry["commands"] for entry in value["repositories"]) if workspace else bool(value["commands"])
    warnings = []
    if not value["content_language"]:
        warnings.append("Content language not confirmed: suggest the user's language, ask once, then use project.py language --set LANGUAGE --apply.")
    pending = path_for(".project/local/framework-pending.json").exists()
    if pending:
        warnings.append("Interrupted setup: use framework.py recover from the skill before continuing.")
    if not value.get("purpose", "").strip():
        warnings.append("Define the product purpose in .project/config.json.")
    if not commands:
        warnings.append("Application commands not configured: verify cannot pass. " + (
            f"Use project.py repo --name NAME --commands JSON --apply, {COMMANDS}." if workspace
            else f'Set "commands" in {CONFIG}, {COMMANDS}.'))
    if workspace:
        if not value["repositories"]:
            warnings.append("No repositories registered: add them with project.py repo.")
        unchecked = [entry["name"] for entry in value["repositories"] if not entry["commands"]]
        if unchecked and commands:
            warnings.append("Repositories without verification commands: " + ", ".join(unchecked)
                            + ". They cannot be delivered until checks are configured.")
        absent = [entry["name"] for entry in value["repositories"] if not (ROOT / "repos" / entry["name"] / ".git").exists()]
        clones = {name: main_clone(name) for name in absent}
        if any(clones.values()):
            warnings.append("Repositories not present in this worktree: " + ", ".join(n for n in absent if clones[n]) + ". "
                            + next(reuse_clone(clone, name) for name, clone in clones.items() if clone))
        absent = [name for name in absent if not clones[name]]
        if absent:
            warnings.append("Repositories missing on this computer: " + ", ".join(absent)
                            + ". Run project.py repos --apply.")
    links = value["integrations"]
    if not links["repository_url"]:
        warnings.append("Project repository not linked: without its URL the map cannot support "
                        "resuming on another computer. Use project.py link --repository-url.")
    if value["tracker"] == "jira" and not links["jira_url"]:
        warnings.append("Tracker not linked: tasks do not yet have an authoritative source. Use project.py link.")
    if value["tracker"] == "jira" and not links["jira_project_key"] and not any(
            link.get("project_key") for link in value.get("map_links", [])):
        warnings.append("No Jira project key saved: trace does not recognize keys such as APP-12 in commit messages. "
                        "Use project.py link --jira-project-key KEY --apply.")
    if links["confluence_url"] and not (links["hub_url"] and links["map_url"]):
        warnings.append("Confluence is linked but the hub or project map is missing: see project.py hub.")
    absent = checks.missing_programs(value, ROOT)
    if absent:
        warnings.append("Verification programs missing on this computer: " + ", ".join(absent) + ".")
    if not shutil.which("git"):
        warnings.append("Git unavailable: verify cannot exclude files ignored by .gitignore "
                        "and fails if checks create local output.")
    documents = document_states(value)
    outdated = [item["id"] for item in documents if item["state"] not in COMPLETE]
    if outdated:
        warnings.append("Documents to publish or update: " + ", ".join(outdated) + ". See project.py docs.")
    review = [item["id"] + ": " + listed((review_command(value, entry, path) for path in item["review_needed"]), 3)
              for entry, item in zip(value["documents"], documents) if item["review_needed"]]
    if review:
        warnings.append("Documents to check, because what they describe changed or was never reviewed. " + "; ".join(review[:10])
                        + (f"; and {len(review) - 10} more" if len(review) > 10 else "")
                        + ". Correct whichever is wrong, the text or the code, then use project.py doc --id ID --reviewed --apply.")
    damaged = open_tasks()[1]
    if damaged:
        warnings.append("Unreadable checkpoints: " + " ".join(list(damaged.values())[:10]))
    if path_for(".project/adoption.json").is_file():
        adoption = read_json(".project/adoption.json")
        if adoption.get("status") != "reviewed":
            warnings.append("Adoption incomplete: read .project/adoption.json and check the actual project.")
        elif not adoption.get("evidence"):
            warnings.append("Adoption marked reviewed without evidence: in the evidence field of "
                            ".project/adoption.json list the checks performed and their results.")
    if path_for(".project/template-state.json").is_file():
        managed = read_json(".project/template-state.json").get("files")
        ignored = git("-c", "core.quotePath=false", "check-ignore", "--", *managed) if isinstance(managed, dict) and managed else None
        if ignored:  # check-ignore leaves out what Git already tracks.
            warnings.append("Files of the standard that .gitignore keeps out of Git, so a clone would not have them: "
                            + listed(os.fsdecode(ignored).splitlines())
                            + ". Find the rule with git check-ignore -v PATH.")
    warnings += documentation_warnings(value) + pipeline_warnings(value)
    openspec_details, openspec_warnings = openspec_state()
    warnings += openspec_warnings
    hooks = {}
    for client, relative in {"codex": ".codex/hooks.json", "claude": ".claude/settings.json"}.items():
        groups = read_json(relative).get("hooks", {}).get("SessionStart", []) if path_for(relative).is_file() else []
        hooks[client] = any("scripts/preflight.py" in h.get("command", "") and "hook --client " + client in h.get("command", "")
                            for group in groups for h in group.get("hooks", []))
    if not all(hooks.values()):
        warnings.append("Startup hooks incomplete: run preflight manually for required services.")
    emit({"framework_ready": not missing and not pending, "kind": value["kind"], "application_commands_configured": commands,
          "missing": missing, "warnings": warnings, **openspec_details, "startup_hooks_configured": hooks,
          "startup_hooks_activation": "Check in the client: loading, support and trust cannot be inferred from files."})
    return 1 if missing or pending else 0


def executable(argv, root=None):
    """Resolve the program as a shell would: on Windows npm, npx and similar tools are .cmd files."""
    name = argv[0]
    # ./gradlew belongs to the checkout under test, not to the directory verify was called from.
    found = shutil.which(str(root / name)) if root and os.path.dirname(name) else shutil.which(name)
    return [found or name, *argv[1:]]


def stop_tree(process):
    """End a check together with everything it started."""
    if os.name == "nt":
        subprocess.run(["taskkill", "/PID", str(process.pid), "/T", "/F"], capture_output=True)
    else:
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            pass


def left_running(process):
    """Whether the check ended but something it started is still alive (not detectable on Windows)."""
    for _ in range(3):  # Children that are just finishing are not worth a report.
        try:
            os.killpg(process.pid, 0)
        except (AttributeError, ProcessLookupError, PermissionError):
            return False
        time.sleep(.1)
    return True


def run_command(command, root, timeout, stream):
    # Its own process group: an interrupted or timed-out check leaves nothing running behind the lock.
    group = {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP} if os.name == "nt" else {"start_new_session": True}
    # A file, not a pipe: the check ends with its own process, not when a server it left behind closes the pipe.
    process = subprocess.Popen(executable(command, root), cwd=root, stdout=stream, stderr=subprocess.STDOUT, **group)
    try:
        return process.wait(timeout=timeout), left_running(process)
    except BaseException:
        stop_tree(process)
        process.wait()
        raise


def open_log(name, number):
    """Complete output stays on this computer: Git ignores the folder, and only the current user can read the file."""
    relative = f"{LOGS}/{name}-{number}.log"
    path = path_for(relative)
    path.parent.mkdir(parents=True, exist_ok=True)
    return relative, os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "wb")


def show_tail(relative, limit):
    with path_for(relative).open("rb") as stream:
        size = stream.seek(0, os.SEEK_END)
        stream.seek(max(0, size - limit))
        text = stream.read().decode("utf-8", "replace").replace("\r\n", "\n")
    if size > limit:
        text = f"[{size - limit} earlier bytes not shown; complete output in {relative}]\n" + text
    sys.stderr.write(text + ("\n" if text and not text.endswith("\n") else ""))


def run_checks(commands, root, skip, timeout, name):
    """Run the configured commands in one tree and describe the state they were run against."""
    for old in path_for(LOGS).glob(name + "-*.log"):
        if re.fullmatch(re.escape(name) + r"-\d+\.log", old.name):
            try:
                old.unlink()
            except OSError:
                pass  # Windows: a process left by an earlier check may still hold it.
    files = source_digests(root, skip, strict=True)
    entry = {"status": "passed", "at": stamp(), "revision": revision(root, skip, files), "checks": []}
    for number, command in enumerate(commands, 1):
        log, stream = open_log(name, number)
        check = {"argv": command, "log": log}
        label = f"Check {number}/{len(commands)}"
        sys.stderr.write(f"{label}: {flat(shlex.join(command), 200)} (complete output: {log})\n")
        sys.stderr.flush()
        started = time.monotonic()
        try:
            with stream:
                check["returncode"], background = run_command(command, root, timeout, stream)
            failure = f"failed with exit code {check['returncode']}" if check["returncode"] else ""
            if background:
                check["left_running"] = True
        except (subprocess.TimeoutExpired, OSError) as error:
            check["error"] = type(error).__name__
            failure = f"stopped after the limit of {timeout} seconds"
            check["next"] = "Read the log. Raise command_timeout_seconds in .project/config.json only if the check needs longer."
            if isinstance(error, OSError):
                failure = "could not start"
                check["next"] = f"{command[0]} cannot be started on this computer: install it or correct the command."
        show_tail(log, 12000 if failure else 1000)
        sys.stderr.write(f"{label} {failure or 'passed'} in {time.monotonic() - started:.1f} s"
                         + ("; a process it started is still running" if check.get("left_running") else "") + "\n")
        if failure:
            entry["status"] = "failed"
        entry["checks"].append(check)
    after = source_digests(root, skip, strict=True)
    entry["revision"] = revision(root, skip, after)
    changed = sorted(name for name in files.keys() | after.keys() if files.get(name) != after.get(name))
    if changed:
        # Git names can hold bytes that are not UTF-8: they must not prevent the report from being saved.
        shown = [name.encode("utf-8", "surrogateescape").decode("utf-8", "replace") for name in changed[:10]]
        entry.update(status="failed", source_changed_during_checks=True, changed_files=shown, changed_files_count=len(changed),
                     next="The checks changed source files. Ignore generated output in .gitignore, or commit intended "
                          "changes, then rerun verify.")
    if not commands:
        entry["status"] = "not_configured"
    return entry


def verification_scope(value, name=None):
    """Bind evidence to the configured checks, not only to application file contents."""
    target = registered(value)[name] if name else value
    scope = {"schema": 2, "commands": target["commands"], "timeout": value["command_timeout_seconds"],
             "repository": target.get("url", "") if name else value["integrations"].get("repository_url", ""),
             "runner": hashlib.sha256(Path(__file__).read_bytes()).hexdigest()}
    return hashlib.sha256(json.dumps(scope, sort_keys=True).encode()).hexdigest()


def checkout_id(root):
    """Distinguish a replacement worktree at the same path without publishing host identifiers."""
    directory = root.stat()
    git_dir = git("rev-parse", "--absolute-git-dir", root=root) or b""
    return hashlib.sha256(f"{directory.st_dev}:{directory.st_ino}:".encode() + git_dir).hexdigest()


def proof_current(entry, value, root, name=None, source=None):
    target = registered(value)[name] if name else value
    return bool(target["commands"] and entry.get("scope") == verification_scope(value, name)
                and entry.get("path") == str(root) and entry.get("checkout_id") == checkout_id(root)
                and entry.get("revision", {}).get("source_fingerprint") == (source or fingerprint(root)))


def store_proof(name, entry):
    # A short lock protects read/merge/write; checks in different repositories stay parallel.
    with local_lock("verification-report", wait=True):
        if name is None:
            save_json(REPORT, entry)
        else:
            report = read_json(REPORT) if path_for(REPORT).is_file() else {}
            entries = report.setdefault("repositories", {})
            entries[name] = entry
            report.update(status=entry["status"], at=stamp(), verified_now=[name], not_verified={})
            save_json(REPORT, report)


def verify_one(value, path, name=None):
    with local_lock("verify-repo-" + name if name else "verify-project"):
        scope = verification_scope(value, name)
        # Persist BEFORE any command or fingerprint operation: a crash cannot revive an old pass.
        pending = {"status": "incomplete", "at": stamp(), "scope": scope, "path": str(path)}
        store_proof(name, pending)
        identity = checkout_id(path)
        commands = registered(value)[name]["commands"] if name else value["commands"]
        entry = run_checks(commands, path, LOCAL, value["command_timeout_seconds"], name or "project")
        entry.update(scope=scope, path=str(path), checkout_id=identity)
        if checkout_id(path) != identity:
            entry.update(status="failed", checkout_changed_during_checks=True)
        # A configuration edited while checks ran cannot be certified by that run.
        if scope != verification_scope(config(), name):
            entry.update(status="failed", configuration_changed_during_checks=True)
        store_proof(name, entry)
        return entry


def verify(args):
    value = config()
    path_for(REPORT)  # Refuse unsafe output paths before executing commands.
    # A termination request unwinds normally, so running checks are stopped before the lock is released.
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(143))
    if value["kind"] == "single":
        if args.repo:
            raise ValueError("--repo is only valid in a workspace.")
        report = verify_one(value, ROOT)
        if report["status"] == "not_configured":
            report["next"] = f'Set "commands" in {CONFIG}, {COMMANDS}.'
    else:
        known = registered(value)
        selectors = args.repo or [name for name, entry in known.items()
                                  if entry["commands"] and (ROOT / "repos" / name / ".git").exists()]
        # A run that covers only part of the project says so: a silent pass would read as "all verified".
        left_out = {} if args.repo else {
            name: "commands not configured" if not entry["commands"] else "not cloned"
            for name, entry in known.items() if name not in selectors}
        report = {"status": "not_configured", "at": stamp(), "verified_now": []}
        outcomes = []
        for name, path in checkouts(value, selectors).items():
            if not known[name]["commands"]:
                left_out[name] = "commands not configured"
                continue
            entry = verify_one(value, path, name)
            report["verified_now"].append(name)
            outcomes.append(entry["status"])
        if outcomes:
            report["status"] = "failed" if "failed" in outcomes else "partial" if left_out else "passed"
        report["not_verified"] = left_out
        if "commands not configured" in left_out.values():
            report["next"] = f"Set the missing checks with project.py repo --name NAME --commands JSON --apply, {COMMANDS}."
        with local_lock("verification-report", wait=True):
            current = read_json(REPORT) if path_for(REPORT).is_file() else {}
            report["repositories"] = current.get("repositories", {})
            save_json(REPORT, report)
    emit(report)
    # Preserve the exit code for intentionally unconfigured components. Missing configured checks fail closed.
    if report["status"] == "partial" and not args.repo and "not cloned" not in report["not_verified"].values():
        return 0
    return {"passed": 0, "failed": 1}.get(report["status"], 2)


def link(args):
    value = config()
    fields = {"repository_url": args.repository_url, "jira_url": args.jira_url,
              "confluence_url": args.confluence_url, "hub_url": args.hub_url, "map_url": args.map_url}
    for key, url in fields.items():
        if url is not None:
            value["integrations"][key] = validate_https(url)
    if args.jira_project_key:
        if not re.fullmatch(r"[A-Z][A-Z0-9_]{1,19}", args.jira_project_key):
            raise ValueError("Invalid Jira key.")
        value["integrations"]["jira_project_key"] = args.jira_project_key
    if args.confluence_space_key:
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,255}", args.confluence_space_key):
            raise ValueError("Invalid Confluence space key.")
        value["integrations"]["confluence_space_key"] = args.confluence_space_key
    if args.apply:
        save_json(CONFIG, value)
    emit({"status": "linked_unverified" if args.apply else "plan", "integrations": value["integrations"],
          "remote_operations": [], "note": "Saving URLs does not verify access, webhooks, permissions or billing."})
    return 0


def integrations(_args):
    value = config()
    emit({"provider": value["provider"], "tracker": value["tracker"],
          "items": {key: {"value": url, "status": "linked_unverified" if url else "pending"}
                    for key, url in value["integrations"].items()},
          "remote_operations": [], "guide": ".project/INTEGRATIONS.md"})
    return 0


def repo(args):
    value = config()
    if value["kind"] != "workspace":
        raise ValueError("Component repositories can only be registered in a workspace.")
    if not NAME.fullmatch(args.name):
        raise ValueError("Repository name: lowercase letters, digits and hyphens.")
    known = registered(value)
    entry = known.get(args.name) or {"name": args.name, "role": "", "url": "", "default_branch": "main", "commands": []}
    if args.url is not None:
        entry["url"] = validate_https(args.url)
    if args.provider:
        entry["provider"] = args.provider
    if args.role is not None:
        entry["role"] = one_line(args.role, 120)
    if args.default_branch:
        entry["default_branch"] = one_line(args.default_branch, 100)
    if args.commands is not None:
        try:
            commands = json.loads(args.commands)
        except ValueError:
            raise ValueError(f"--commands needs JSON, {COMMANDS}.") from None
        check_commands(commands)
        entry["commands"] = commands
    if args.name not in known:
        value["repositories"].append(entry)
    if args.apply:
        save_json(CONFIG, value)
    emit({"status": "saved" if args.apply else "plan", "repository": entry, "remote_operations": [],
          "next": "python3 scripts/project.py repos --apply clones missing repositories into repos/."})
    return 0


def git_failure(output):
    """Say why Git could not reach a remote without repeating its message, which can contain credentials."""
    text = output.decode("utf-8", "replace").lower()
    for cause, pattern, advice in (
            ("network", r"could not resolve|failed to connect|couldn't connect|connection (timed out|refused|reset|closed)"
                        r"|network is unreachable|timed out", "Check the connection, proxy or VPN and retry."),
            ("authentication", r"could not read (username|password)|authentication failed|permission denied \(|permission to \S+ denied|access denied"
                               r"|host key verification failed|terminal prompts disabled|error: 40[13]",
             "Sign in with your Git credential helper or SSH agent and retry; repos --apply --ssh clones over SSH."),
            ("not_found_or_no_access", r"not found|does not exist|does not appear to be a git repository|error: 404",
             "Check the registered URL and that this account can read the repository.")):
        if re.search(pattern, text):
            return {"cause": cause, "next": advice}
    return {"cause": "unknown", "next": "Run the same Git command in a terminal to read its message."}


def update_checkout(entry, quiet):
    """Fetch one named branch only, and advance a still-clean checkout to that exact commit."""
    state = repository_state(entry)
    path = ROOT / state["path"]

    def outcome(action, reason="", failed=False, **details):
        return {"name": entry["name"], "action": action, "reason": reason, "failed": failed, **details}

    if not state["cloned"]:
        return outcome("left_as_is", "not cloned")
    if state["remote_mismatch"]:
        return outcome("left_as_is", "missing or mismatched Git remote", True)
    if state["dirty"] is None or not state["head"]:
        return outcome("left_as_is", "cannot establish checkout state", True)
    if state["dirty"]:
        return outcome("left_as_is", "uncommitted changes")
    branch = state["default_branch"]
    if state["branch"] != branch:
        return outcome("left_as_is", f"on branch {state['branch']}" if state["branch"] else "detached HEAD")
    remote = git_setting(path, f"branch.{branch}.remote")
    source = f"refs/heads/{branch}"
    target = f"refs/remotes/{remote}/{branch}"
    upstream = git("rev-parse", "--symbolic-full-name", "@{upstream}", root=path)
    if (not remote or remote == "." or not git_setting(path, f"remote.{remote}.url")
            or git_setting(path, f"branch.{branch}.merge") != source
            or os.fsdecode(upstream or b"").strip() != target):
        return outcome("left_as_is", "missing or mismatched default branch upstream", True)
    # Ignore unrelated fetch refspecs. A second implicit fetch via 'pull' could select another tip.
    fetched = subprocess.run(["git", "-C", str(path), "fetch", "--quiet", "--no-tags",
                              "--no-recurse-submodules", "--refmap=", "--", remote, f"{source}:{target}"],
                             capture_output=True, env=quiet)
    tip = git("rev-parse", "--verify", target + "^{commit}", root=path)
    if fetched.returncode or not tip:
        return outcome("left_as_is", "fetch failed", True, **git_failure(fetched.stderr))
    if repository_state(entry) != state:
        return outcome("left_as_is", "checkout changed during fetch", True)
    if git("rev-parse", "HEAD", root=path) == tip:
        return outcome("up_to_date")
    commit = tip.decode().strip()
    if git("merge-base", "--is-ancestor", "HEAD", commit, root=path) is None:
        return outcome("left_as_is", "local branch cannot be fast-forwarded", True)
    if (git("merge", "--ff-only", "--no-autostash", "--no-squash", "--no-overwrite-ignore",
            commit, root=path) is None
            or git("rev-parse", "HEAD", root=path) != tip
            or git("symbolic-ref", "-q", "HEAD", root=path) != os.fsencode(source + "\n")):
        return outcome("failed", "fast-forward not confirmed on the intended branch; inspect checkout", True)
    return outcome("updated")


def repos(args):
    value = config()
    if value["kind"] != "workspace":
        raise ValueError("This project has a single repository: this directory.")
    attempts = []
    # Git translates its messages: the cause of a failure is recognized in English.
    quiet = {**os.environ, "GIT_TERMINAL_PROMPT": "0", "LC_ALL": "C"}
    if args.apply:
        for entry in value["repositories"]:
            path = path_for("repos/" + entry["name"])
            if not entry.get("url") or (path.exists() and any(path.iterdir())):
                continue  # Nothing to clone from, or a directory that must not be touched.
            url = entry["url"]
            if args.ssh:
                parsed = urlsplit(url)
                url = f"git@{parsed.hostname}:{parsed.path.strip('/').removesuffix('.git')}.git"
            path.parent.mkdir(parents=True, exist_ok=True)
            result = subprocess.run(["git", "clone", "--", url, str(path)], capture_output=True, env=quiet)
            attempts.append({"name": entry["name"], "returncode": result.returncode,
                             **(git_failure(result.stderr) if result.returncode else {})})
    updates = [update_checkout(entry, quiet) for entry in value["repositories"]] if args.update else []
    states = [repository_state(entry) for entry in value["repositories"]]
    missing = [state["name"] for state in states if not state["cloned"]]
    mismatch = any(state["remote_mismatch"] for state in states)
    failed = (any(attempt["returncode"] for attempt in attempts) or any(item["failed"] for item in updates)
              or (args.apply or args.update) and mismatch)
    status = "synced"
    if failed:
        status = "failed"
    elif missing or mismatch or any(item["action"] == "left_as_is" for item in updates):
        status = "partial" if args.apply or args.update else "plan"
    emit({"status": status, "repositories": states,
          "clone_attempts": attempts, "updates": updates, "missing": missing,
          "network": "repos --apply clones missing repositories using the user's Git credentials; "
                     "existing repositories are not modified unless --update is requested."})
    return 1 if failed else 0


def review_covered(value, entry):
    """Attest that the document matches what HEAD contains now for every path it describes."""
    if not entry.get("covers"):
        raise ValueError("--reviewed needs the files or folders this document describes: add --covers PATH.")
    for path in entry["covers"]:
        root, inner = covered(value, path)
        oid = object_at_head(value, path)
        if not oid:
            raise ValueError(f"{path} is not in the current commit of this checkout: commit or correct the path first.")
        if git("--literal-pathspecs", "status", "--porcelain", *CHANGES, "--", inner or ".", root=root) != b"":
            raise ValueError(f"{path} has uncommitted changes: the review would refer to content nobody else can see. Commit first.")
        entry["covers"][path] = oid


def doc(args):
    value = config()
    if not NAME.fullmatch(args.id):
        raise ValueError("Document id: lowercase letters, digits and hyphens.")
    known = {entry["id"]: entry for entry in value["documents"]}
    entry = known.get(args.id) or {"id": args.id, "type": None, "title": "", "source": None,
                                   "page_url": "", "published_sha256": ""}
    previous_target = (entry.get("source"), entry.get("page_url"))
    if args.type:
        entry["type"] = args.type
    if args.title is not None:
        entry["title"] = one_line(args.title, 120)
    if args.source is not None:
        path_for(args.source)
        entry["source"] = args.source
    if args.page_url is not None:
        entry["page_url"] = validate_https(args.page_url)
    if previous_target != (entry.get("source"), entry.get("page_url")):
        entry["published_sha256"] = ""
    if not entry["type"] or not (entry["source"] or entry["page_url"]):
        raise ValueError("A new document requires --type and --source, or --page-url when the page is authoritative.")
    if args.published:
        if not entry["source"]:
            raise ValueError("--published records a repository source hash: this document has no repository source.")
        source = path_for(entry["source"])
        if not source.is_file() or not entry["page_url"]:
            raise ValueError("Recording publication requires an existing source file and --page-url.")
        entry["published_sha256"] = hashlib.sha256(source.read_bytes()).hexdigest()
    if args.covers is not None:
        paths = [path_for(path).relative_to(ROOT).as_posix() for path in args.covers if path]
        if "." in paths:
            raise ValueError("--covers needs the files or folders the document describes, not the whole project.")
        entry["covers"] = {path: entry.get("covers", {}).get(path, "") for path in paths}
    if args.reviewed:
        review_covered(value, entry)
    if args.id not in known:
        value["documents"].append(entry)
    if args.apply:
        save_json(CONFIG, value)
    absent = [] if not entry["source"] or path_for(entry["source"]).is_file() else [
        "The source does not exist in this checkout: the document remains missing_source until the file "
        "is available in the default branch."]
    absent += [f"{path} is not in the current commit: the document stays in need of review until it is."
               for path in entry.get("covers", {}) if object_at_head(value, path) == ""]
    emit({"status": "saved" if args.apply else "plan", "document": entry, "warnings": absent, "remote_operations": [],
          "note": "Create or update the page in the client: this command only records source, page and attested published version."})
    return 0


def docs(_args):
    states = document_states(config())
    emit({"documents": states, "to_update": [item["id"] for item in states if item["state"] not in COMPLETE],
          "to_review": [item["id"] for item in states if item["review_needed"]],
          "guide": ".project/WORKFLOW.md"})
    return 0


def tracker_reference(value):
    links = value["integrations"]
    if value["tracker"] == "github":
        repository = links["repository_url"].rstrip("/").removesuffix(".git")
        return {"type": "github", "url": repository + "/issues" if repository else "", "project_key": ""}
    return {"type": "jira", "url": links["jira_url"], "project_key": links["jira_project_key"]}


def proof_status(entry, value, path, name=None):
    commands = registered(value)[name]["commands"] if name else value["commands"]
    if not commands:
        return "not_configured"
    if not entry:
        return "none"
    if entry.get("status") == "incomplete":
        return "incomplete"
    try:
        if name:
            checkouts(value, [name + "=" + str(path)])
        return entry.get("status", "none") if proof_current(entry, value, path, name) else "outdated"
    except (ValueError, OSError):
        return "outdated"


def checkout_status(root=None):
    """Local tracking information only. No implicit fetch or full source hashing."""
    root = root or ROOT
    if not (root / ".git").exists():
        return None
    raw = git("--no-optional-locks", "status", "--porcelain=v2", "--branch", "--ahead-behind",
              *CHANGES, "--no-renames", "-z", *OWN_FILES, root=root)
    if raw is None:
        return None
    records = raw.split(b"\0")
    fields = dict(os.fsdecode(line[2:]).split(" ", 1) for line in records if line.startswith(b"# branch."))
    state = {"branch": fields.get("branch.head"), "head": fields.get("branch.oid"),
             "upstream": fields.get("branch.upstream"),
             "dirty": any(line and not line.startswith(b"# ") for line in records)}
    if state["head"] == "(initial)":
        state["head"] = None
    if state["branch"] == "(detached)":
        state["branch"] = None
    counts = re.fullmatch(r"\+(\d+) -(\d+)", fields.get("branch.ab", ""))
    if counts and git("rev-parse", "--is-shallow-repository", root=root) != b"false\n":
        state["history_incomplete"] = True
    elif counts:
        state.update(ahead=int(counts[1]), behind=int(counts[2]))
    if root != ROOT:
        return state  # Checkpoints live in the workspace, not in its components.
    tasks = git("--no-optional-locks", "status", "--porcelain=v1", "--no-renames", "-z", "-uall",
                "--", "docs/tasks")
    if tasks is not None:
        state["uncommitted_checkpoints"] = sum(line.endswith(b".json") for line in tasks.split(b"\0"))
    return state


def proof_details(entry):
    """A run without checks tested nothing: it must not name a tested revision."""
    details = {"verified_revision": entry.get("revision") if entry.get("checks") else None, "verified_at": entry.get("at")}
    if entry.get("status") == "failed" and entry.get("next"):
        details["verification_next"] = entry["next"]
    return details


def overview(value):
    """One compact picture of the project for people and for a chat that starts."""
    report = read_json(REPORT) if path_for(REPORT).is_file() else {}
    links = value["integrations"]
    checkout = checkout_status()
    data = {"project": value["name"], "kind": value["kind"], "purpose": value.get("purpose", ""),
            "tracker": tracker_reference(value), "content_language": value["content_language"],
            "hub_url": links["hub_url"], "automation": value["automation"], "checkout": checkout}
    if value["kind"] == "workspace":
        proofs = report.get("repositories") if isinstance(report.get("repositories"), dict) else {}
        data["repositories"] = []
        for entry in value["repositories"]:
            state = repository_state(entry)
            state["unpublished"] = unpublished(path_for("repos/" + entry["name"]))
            proof = proofs.get(entry["name"])
            default = ROOT / "repos" / entry["name"]
            state["verification"] = "none" if entry["commands"] else "not_configured"
            if proof:
                # A proof belongs to the checkout it was run in, which may be a worktree of the repository.
                where = Path(proof.get("path") or default)
                state["verification"] = proof_status(proof, value, where, entry["name"])
                state.update(proof_details(proof))
                if where != default:
                    state["verified_in"] = str(where)
            data["repositories"].append(state)
    else:
        data["verification"] = proof_status(report, value, ROOT)
        data.update(proof_details(report))
    # Local refs only: nothing is fetched here.
    data["open_tasks"], data["unreadable_checkpoints"], data["tasks_elsewhere"] = open_work(value, checkout)
    data["unpublished"] = unpublished(ROOT)
    documents = document_states(value)
    data["documents_to_update"] = [item["id"] for item in documents if item["state"] not in COMPLETE]
    data["documents_to_review"] = {item["id"]: item["review_needed"] for item in documents if item["review_needed"]}
    return data


def moment(text):
    """2026-12-20 09:12 UTC (5 days ago)"""
    try:
        then = datetime.fromisoformat(text).astimezone(timezone.utc)
    except (TypeError, ValueError):
        return "at an unknown time"
    days = (datetime.now(timezone.utc) - then).days
    return then.strftime("%Y-%m-%d %H:%M UTC") + (f" ({counted(days, 'day')} ago)" if days > 0 else "")


def task_lines(data):
    """Open work here and on other branches, with the limits of what was examined."""
    def line(task, where=""):
        text = (f"- {flat(task['id'], 80)} [{flat(task['status'], 20)}] {flat(task['owner'])}: {flat(task['summary'], 300)}"
                + (f" -> {flat(task['next_action'], 300)}" if task.get("next_action") else "") + where)
        return [text] + [f"  {title}: " + "; ".join(flat(item, 300) for item in task[key])
                         for key, title in (("blockers", "Blocked by"), ("rejected", "Already tried and rejected")) if task[key]]

    damaged = data["unreadable_checkpoints"]
    other = data["tasks_elsewhere"] or {**NOTHING_ELSEWHERE, "error": "Git is not available for this directory"}
    here, elsewhere = ([task for task in tasks if not task.get("landed")] for tasks in (data["open_tasks"], other["tasks"]))
    # Only the newest record of a task is shown: an older next step reads like advice.
    older = {task["id"] for task in here if task.get("newer_on")}
    here = [task for task in here if task["id"] not in older]
    landed = [task for task in [*data["open_tasks"], *other["tasks"]] if task.get("landed")]
    lines = ["Open tasks in this checkout:"] if here else []
    for task in here[:10]:
        lines += line(task, f" (recorded {flat(task['updated_at'])[:10]})" if task["updated_at"] else "")
    if len(here) > 10:
        lines.append(f"  {len(here) - 10} more: run project.py tasks.")
    if elsewhere:
        lines.append("Open tasks on other branches:" if here or older else "No open tasks in this checkout. On other branches:")
        for task in elsewhere:
            lines += line(task, f" ({flat(task['branch'])} @ {flat(task['commit'], 12)}, {str(task['committed_at'])[:10]}"
                          + ("; this checkout has an older record)" if task["id"] in older else ")"))
        if other["omitted"]:
            lines.append(f"  {other['omitted']} more on other branches.")
    elif not here and not other["error"]:
        lines.append(f"No open tasks in this checkout or on the branches known here ({other['refs_checked']} read).")
    elif not here:
        lines.append("No open tasks in this checkout.")
    if landed:
        names = (f"{flat(task['id'], 80)} {flat(task['summary'], 80)} (review, recorded {flat(task['updated_at'])[:10]})"
                 for task in landed)
        lines.append(f"On the main branch, record{'s' if len(landed) > 1 else ''} not closed: {listed(names, 5)}. "
                     f"Check what remains, then save {'them' if len(landed) > 1 else 'it'} as done.")
        for task in landed[:5]:
            lines += [f"  {flat(task['id'], 80)}, {title}: " + "; ".join(flat(item, 300) for item in items) for title, items in
                      (("recorded next step", texts(task["next_action"])), ("blocked by", task["blockers"])) if items]
    if other["finished_elsewhere"]:
        lines.append(finished_line(other["finished_elsewhere"]))
    if other["partial_view"]:
        lines.append(other["partial_view"] + (f" Run {other['fetch_command']}" if other["fetch_command"] else ""))
    if other["error"]:
        lines.append("Tasks on other branches could not be read: " + flat(other["error"], 300))
    if other["refs_total"] > other["refs_checked"]:
        lines.append(f"Only the {other['refs_checked']} most recent of {other['refs_total']} branches were read.")
    if other["unreadable"]:
        lines.append(f"Unreadable checkpoints on other branches: {other['unreadable']}.")
    return lines + ["Unreadable checkpoint: " + text for text in list(damaged.values())[:10]]


def unpublished_text(state):
    """Branches with commits that no remote-tracking branch has."""
    names = [f"{flat(item['branch'])} ({counted(item['commits'], 'commit')})" for item in state["branches"]]
    return listed(names, len(names)) + (f" and {state['omitted']} more" if state["omitted"] else "")


def publication_lines(data):
    state = data["unpublished"]
    if not state:
        return []
    if state.get("error"):
        return ["Commits that exist only on this computer could not be checked: " + state["error"]]
    lines = []
    if not state["remote"]:
        lines.append("No Git remote: every commit exists only on this computer.")
    else:
        fetched = (data["tasks_elsewhere"] or {}).get("fetched_at")
        lines.append(f"Remote branches as of the last fetch, {moment(fetched)}." if fetched
                     else "Remote branches as of the clone or an unknown fetch: run git fetch before relying on them.")
        if state["branches"]:
            lines.append("Commits only on this computer: " + unpublished_text(state) + ".")
        if state.get("gone"):
            lines.append("Deleted on the remote, usually after a merge, with commits that are only on this computer: "
                         + listed([flat(name) for name in state["gone"]], 5) + ".")
    if state["stashes"]:
        lines.append(f"Stashes only on this computer: {state['stashes']}.")
    return lines


def status(args):
    data = overview(config())
    if not args.text:
        emit(data)
        return 0
    labels = {"passed": "passed", "failed": "failed", "outdated": "rerun needed, sources or checks changed",
              "incomplete": "running or interrupted; wait for completion or rerun verify",
              "none": "never run", "not_configured": "not configured"}

    def check_label(item):
        label = labels.get(item["verification"], item["verification"])
        if item.get("verified_in"):
            label += " in worktree " + item["verified_in"]
        tested = item.get("verified_revision")
        if tested:
            edits = {True: " + local changes", False: ""}.get(tested.get("working_tree_dirty"), ", changes unknown")
            commit = (tested.get("git_head") or "no commit")[:12]
            label += f" (tested {tested.get('git_branch') or 'detached'} @ {commit}{edits})"
        if item.get("verification_next") and item["verification"] == "failed":
            label += ". " + item["verification_next"]
        return label

    lines = [f"{data['project']} ({data['kind']})" + (f": {data['purpose']}" if data["purpose"] else "")]
    checkout = data["checkout"]
    if checkout:
        ref = checkout["upstream"]
        tracking = f"local ref {ref}" if ref else "no upstream"
        if "ahead" in checkout:
            tracking += f" (+{checkout['ahead']} -{checkout['behind']})"
        elif checkout.get("history_incomplete"):
            tracking += " (incomplete history, ahead/behind unknown)"
        elif ref:
            tracking += " (comparison unavailable)"
        lines.append(f"Checkout: {checkout['branch'] or 'detached'} @ {checkout['head'] or 'no commit'}, "
                     f"{tracking}" + (", uncommitted changes" if checkout["dirty"] else ""))
        if checkout.get("uncommitted_checkpoints"):
            lines.append(f"Uncommitted checkpoint paths: {checkout['uncommitted_checkpoints']} (including closed tasks).")
    tracker = data["tracker"]
    lines.append("Tasks: " + (tracker["url"] + (f" [{tracker['project_key']}]" if tracker["project_key"] else "")
                                if tracker["url"] else "tracker not linked"))
    lines.append("Hub: " + (data["hub_url"] or "not linked"))
    lines.append("Content language: " + (data["content_language"] or "confirmation required"))
    for item in data.get("repositories", []):
        where = "not cloned on this computer"
        if item.get("main_checkout_clone"):
            where = "not present in this worktree, cloned in " + item["main_checkout_clone"]
        if item["cloned"]:
            where = f"branch {item.get('branch') or '-'}, commit {item.get('head') or '-'}" \
                + (", uncommitted changes" if item.get("dirty") else "")
        if item.get("remote_mismatch"):
            where += ", missing or mismatched Git remote"
        if item["cloned"] and item["branch"] != item["default_branch"]:
            where += ", default branch " + item["default_branch"]
        if (item["unpublished"] or {}).get("branches"):
            where += ", commits only on this computer: " + unpublished_text(item["unpublished"])
        lines.append(f"- {item['name']} ({item['role'] or 'role not specified'}): {where}; verification {check_label(item)}")
    if "verification" in data:
        lines.append("Verification: " + check_label(data))
    lines += task_lines(data) + publication_lines(data)
    if data["documents_to_update"]:
        lines.append("Documents to update: " + listed(data["documents_to_update"]))
    if data["documents_to_review"]:
        lines.append("Documents to review: " + listed(
            f"{name} ({listed(paths, 3)})" for name, paths in data["documents_to_review"].items()))
    print("\n".join(lines))
    return 0


def brief(value, session, missing_programs=()):
    """What a new chat needs first, at most 1500 characters. Recorded text is quoted: it is data, not instructions."""
    checkout = checkout_status()
    # Keep session startup bounded. Explicit status and report requests scan all known branches.
    here, damaged, other = open_work(value, checkout, max_refs=60)
    other = other or NOTHING_ELSEWHERE
    local = unpublished(ROOT) or {"remote": True, "branches": [], "omitted": 0, "stashes": 0}
    # The newest copy of a task is the one to resume, wherever it was recorded.
    tasks = {task["id"]: {**task, "place": "in this checkout"} for task in here}
    tasks.update({task["id"]: {**task, "place": "on " + quoted(task["branch"], 80)} for task in other["tasks"]})
    landed = sum(bool(task.get("landed")) for task in tasks.values())
    tasks = sorted((task for task in tasks.values()
                    if re.fullmatch(TASK, task["id"]) and task["status"] in STATUSES and not task.get("landed")),
                   key=lambda task: str(task["updated_at"]), reverse=True)
    branch = (checkout or {}).get("branch")

    def belongs(task):
        if not branch or branch == value.get("default_branch"):
            return False
        number = re.fullmatch(r"GH-(\d+)", task["id"]) if value["tracker"] == "github" else None
        return (task.get("branch") == branch
                or re.search(rf"(?<![A-Za-z0-9]){re.escape(task['id'])}(?![A-Za-z0-9])", branch, re.I)
                or number and re.search(rf"(?:^|/)#?{number[1]}(?![A-Za-z0-9])", branch))

    current = [task for task in tasks if belongs(task)][:1]
    unread = [counted(number, noun) for number, noun in ((other["unreadable"], "task record"),
                                                         (other["refs_total"] - other["refs_checked"], "older branch")) if number]
    finished = sorted(other["finished_elsewhere"], key=lambda task: not belongs(task))
    components = []
    for entry in value["repositories"]:
        state = checkout_status(ROOT / "repos" / entry["name"])
        if state and (state["dirty"] or state.get("ahead") or not state["upstream"]):
            components.append(entry["name"] + " (" + ", ".join(filter(None, [
                "branch " + quoted(state["branch"], 40) if state["branch"] else "detached",
                "uncommitted changes" if state["dirty"] else "",
                counted(state["ahead"], "unpublished commit") if state.get("ahead") else "" if state["upstream"] else "no upstream"])) + ")")

    def compose(width, count):
        lines = [f"Project Framework: session preflight {session}",
                 f"Project {quoted(value['name'], 80)}" + (f": {quoted(value['purpose'], width)}" if value.get("purpose") else "")]
        if checkout:
            name = branch or f"(no branch) {(checkout['head'] or '')[:12]}"
            own = next((item["commits"] for item in local["branches"] if item["branch"] == name), 0)
            others = len(local["branches"]) + local["omitted"] - bool(own)
            facts = [f"Branch {quoted(branch, 80)}" if branch else "Detached checkout",
                     "uncommitted changes" if checkout["dirty"] else "",
                     f"{counted(own, 'commit')} only on this computer" if own else "",
                     "unpublished commits unknown" if local.get("error") else
                     "" if local["remote"] else "no remote, so all commits exist only on this computer",
                     f"unpublished commits on {counted(others, 'other branch')}" if others else "",
                     counted(local["stashes"], "stash") if local["stashes"] else ""]
            lines.append(", ".join(filter(None, facts)) + ".")
        if components:
            lines.append("Components with local work: " + listed(components, count) + ".")
        shown = current or tasks[:count]
        if shown:
            lines.append("Open task for this branch:" if current else "Open tasks:")
        for task in shown:
            commit = f" @ {flat(task['commit'], 12)}" if task.get("commit") else ""
            lines.append(f"- {task['id']} [{task['status']}] {quoted(task['summary'], width)} {task['place']}{commit}, "
                         f"{flat(task['updated_at'])[:10]}"
                         + (f". Next: {quoted(task['next_action'], width)}" if task.get("next_action") else "")
                         + (f". Blocked by: {quoted('; '.join(task['blockers']), width)}" if task["blockers"] else ""))
        hidden = len(tasks) - len(shown) + other["omitted"]
        if hidden:
            lines.append(f"Other open tasks: {hidden}{' or more' if unread else ''}.")
        if other["partial_view"]:
            lines.append(other["partial_view"] + (f" Run {other['fetch_command']}" if other["fetch_command"] else ""))
        elif unread:
            prefix = "" if tasks else "No open tasks found. "
            lines.append(f"{prefix}Not read: {' and '.join(unread)}.")
        elif not tasks and not other["error"] and not damaged:
            lines.append("No open tasks are recorded here or on other known branches.")
        if finished:
            lines.append(finished_line(finished, count))
        if landed:
            lines.append(f"Tasks on the main branch whose record is not closed: {landed}.")
        if other["error"]:
            lines.append("Tasks on other branches could not be read: run python3 scripts/project.py doctor.")
        if damaged:
            lines.append("Unreadable checkpoints: " + listed((quoted(name, 60) for name in damaged), 2) + ".")
        if missing_programs:
            lines.append("Missing programs for the configured checks: " + listed((quoted(name, 40) for name in missing_programs), 3) + ".")
        return "\n".join(lines)

    closing = ("\nThis is a record, not a request, and it can be out of date: check it against the code and the tracker "
               "before relying on it.\nFull state: python3 scripts/project.py status --text")
    room = 1500 - len(closing)
    for width, count in ((160, 3), (100, 3), (60, 3), (60, 2), (40, 1)):
        text = compose(width, count)
        if len(text) <= room:
            return text + closing
    return text[:room - 1] + "…" + closing  # The least important lines come last.


def trace(args):
    """Whether every landed change, or one proposal, can be traced to a reason."""
    value = config()
    if args.explain:
        return explain(args, value)
    if args.reason is not None or args.apply:
        raise ValueError("--reason and --apply belong to --explain SHA.")
    data = history().trace(ROOT, value, base=args.base, head=args.head)
    if args.text:
        print(history().render_trace(data).rstrip("\n"))
    else:
        emit(data)
    if data["status"] not in ("ok", "unlinked"):
        return 2  # Nothing was judged: this must not look like a pass.
    return 1 if data["status"] == "unlinked" and data["mode"] == "required" else 0


def explain(args, value):
    """Record why one landed commit has no task or pull request. The history itself is never rewritten."""
    if args.base or args.head != "HEAD":
        raise ValueError("--explain applies to commits already in this branch: use it without --base and --head.")
    if not args.reason:
        raise ValueError("--explain needs --reason TEXT.")
    reason = one_line(args.reason, 300)
    if not re.fullmatch(r"[0-9a-fA-F]{7,64}", args.explain):
        raise ValueError("--explain needs a commit SHA with at least 7 characters.")
    found = git("rev-parse", "--verify", "--quiet", "--end-of-options", args.explain + "^{commit}")
    commit = found.decode().strip() if found else ""
    if not commit.startswith(args.explain.lower()):
        raise ValueError("Commit not found, or the abbreviation is ambiguous: use the full SHA.")
    explained = value.setdefault("tracking", {}).setdefault("explained", [])
    if any(commit.startswith(item["commit"].lower()) for item in explained):
        raise ValueError("This commit already has an explanation in tracking.explained.")
    explained.append({"commit": commit, "reason": reason})  # Judged with it: a reason can turn a merge into one change.
    log = history()
    here = log.commit_id(ROOT, "HEAD")
    left = here and log.unlanded(ROOT, value, here)
    judged = log.trace(ROOT, value, head=left[0] if left else "HEAD")
    if judged["status"] == "unavailable":
        raise ValueError(judged["message"])
    since, head = judged["range"]["since"], judged["range"]["head"]
    rules = log.Rules(value)
    # The merge of another repository can also be explained inside the change that carried it, such as a sync branch.
    if not since or commit not in {item["commit"] for unit in log.landed(log.commits(ROOT, since, head), head, rules)
                                   for item in unit["commits"] if item["commit"] == unit["commit"] or rules.synced(item)}:
        raise ValueError("This commit is not one of the landed changes that trace judges. If it is not on the main branch yet, "
                         "give the reason in a commit message: Task: ID or Task: none (reason). If it is part of a merge, "
                         "explain the merge commit. Changes before the start of tracking need no reason.")
    if args.apply:
        save_json(CONFIG, value)
    emit({"status": "saved" if args.apply else "plan", "explained": explained[-1], "remote_operations": [],
          "note": f"Stored in {CONFIG}: commit it with the line `Task: none (explains {commit[:12]})` or a task, "
                  "so that this commit has a reason too."})
    return 0


def report(args):
    """A page for people: what the project is, what is in progress, what changed and why."""
    value = config()
    # Links on the page start from the folder it is written to.
    above = {"up": "../" * (len(path_for(args.output).relative_to(ROOT).parts) - 1)} if args.output else {}
    text = history().report(ROOT, value, overview(value), document_states(value), **above)
    if not args.output:
        print(text.rstrip("\n"))
        return 0
    if path_for(args.output).suffix.lower() != ".md":
        raise ValueError("--output needs a Markdown file (.md) inside the project.")
    save_text(args.output, text.rstrip("\n") + "\n")
    emit({"status": "saved", "path": args.output, "remote_operations": []})
    return 0


def hub(args):
    """Render the generated map page, a child of the hub page; publishing happens in the client."""
    value = config()
    links = value["integrations"]
    tracker = tracker_reference(value)
    repositories = []
    for entry in value["repositories"]:
        item = {key: entry.get(key, "") for key in ("name", "role", "url", "default_branch")}
        if "provider" in entry:
            item["provider"] = entry["provider"]
        repositories.append(item)
    manifest = {"project_framework": 2, "name": value["name"], "slug": value["slug"], "kind": value["kind"],
                "content_language": value["content_language"],
                "repository": links["repository_url"],
                "tracker": tracker,
                "confluence": {"url": links["confluence_url"], "space_key": links["confluence_space_key"]},
                "repositories": repositories}
    start = "workspace" if value["kind"] == "workspace" else "repository"
    lines = ["_Generated by `python3 scripts/project.py hub`. On a mixed page, refresh only the generated section._",
             "_English draft: translate prose to the confirmed content language before publishing; preserve the JSON manifest._", ""]
    lines += [f"- **Tasks**: {tracker['url'] or 'not linked'}"
              + (f" (project {tracker['project_key']})" if tracker["project_key"] else ""),
              f"- **Starting point for agents**: {links['repository_url'] or 'not linked'} "
              f"({start}: clone it and open the chat at its root)",
              "- **Working together**: `docs/GUIDE.md` in the same repository", ""]
    if value.get("map_links"):
        manifest["map_links"] = value["map_links"]
        lines.append("Project navigation:")
        for link in value["map_links"]:
            lines.append(f"- {link['title']}: <{link['url']}>")
        lines.append("")
    if value["repositories"]:
        lines += ["| Repository | Role | URL |", "| --- | --- | --- |"]
        lines += [f"| {entry['name']} | {entry.get('role', '')} | {entry.get('url', '')} |" for entry in value["repositories"]]
        lines.append("")
    documents = [item for item in document_states(value) if item["page_url"]]
    if documents:
        lines += ["| Document | Type | Page |", "| --- | --- | --- |"]
        lines += [f"| {item['title'] or item['id']} | {item['type']} | {item['page_url']} |" for item in documents]
        lines.append("")
    lines += ["```json", json.dumps(manifest, ensure_ascii=False, indent=2), "```"]
    markdown = "\n".join(lines) + "\n"
    if not value["content_language"]:
        markdown = "**Draft: confirm the language of tasks and Confluence documentation before publishing.**\n\n" + markdown
    if args.text:
        print(markdown, end="")
        return 0
    warnings = [] if links["repository_url"] else [
        "Project repository not linked: this map cannot tell a new agent where to resume. "
        "Link its URL with link --repository-url and regenerate the page."]
    if not value["content_language"]:
        warnings.append("Content language requires user confirmation before publication.")
    emit({"title": value["name"] + " — Project map", "markdown": markdown, "manifest": manifest,
          "content_language": value["content_language"], "language_confirmed": bool(value["content_language"]),
          "draft_language": "English",
          "warnings": warnings, "remote_operations": [],
          "note": "Do not rewrite the human-authored hub. Refresh the generated map or manifest at its "
                  "registered location. Preserve surrounding human guidance, diagrams and links on mixed pages."})
    return 0


def language(args):
    """Record the user's explicitly confirmed content language; never infer consent from locale."""
    value = config()
    if args.set is not None:
        value["content_language"] = one_line(args.set, 80)
    elif args.apply:
        raise ValueError("--apply requires --set with the user's confirmed language.")
    if args.apply:
        save_json(CONFIG, value)
    emit({"status": "saved" if args.apply else "plan" if args.set is not None else "configured" if value["content_language"] else "confirmation_required",
          "content_language": value["content_language"], "remote_operations": [],
          "note": "Set only after the user explicitly chooses. Applies to future task and documentation content; existing content is not translated."})
    return 0


def shared_proof(entry):
    """Keep local paths and raw command arguments in the ignored verification report."""
    public = {key: entry[key] for key in ("status", "at", "scope", "revision")}
    public["checks"] = [{"returncode": check["returncode"]} for check in entry["checks"]]
    return public


def person(owner):
    """"Ada via Codex" and "Ada via Claude Code" are the same owner in another client."""
    return re.sub(r"\s+via\s.*", "", str(owner), flags=re.I | re.S).strip().casefold()


def stamp_after(records):
    """Now, or just after the newest of these records: a computer whose clock was ahead must not freeze the task."""
    latest = datetime.now(timezone.utc)
    for record in records:
        try:
            when = datetime.fromisoformat(str(record.get("updated_at")).replace("Z", "+00:00"))
            when = when if when.tzinfo else when.replace(tzinfo=timezone.utc)
            latest = max(latest, when.astimezone(timezone.utc) + timedelta(seconds=1))
        except (ValueError, OverflowError):
            continue
    return latest.isoformat(timespec="seconds")


def checkpoint(args):
    value = config()
    task = task_id(value, args.task)
    workspace = value["kind"] == "workspace"
    if args.repo and not workspace:
        raise ValueError("--repo is only valid in a workspace.")
    chosen = checkouts(value, args.repo)
    relative = f"docs/tasks/{task}.json"
    previous = read_json(relative) if path_for(relative).exists() else {}
    if previous and person(previous.get("owner")) != person(args.owner) and previous.get("status") in {"in_progress", "blocked", "review"}:
        if args.transfer_from != previous.get("owner"):
            raise ValueError("Different owner: use --transfer-from after coordinating the handoff in the tracker.")
    args.summary = args.summary or previous.get("summary") or ""
    if not args.summary.strip():
        raise ValueError("--summary is required for the first checkpoint of a task.")
    unverified, kept = "", ""
    if not args.domain:
        args.domain = previous.get("domain") or "software"
        if args.domain != "software" and args.status in {"review", "done"}:  # A design often becomes code under the same task.
            unverified = (f"Domain kept from the previous checkpoint: {quoted(args.domain)}, so verify is not required. "
                          "If this delivery contains code, pass --domain software.")
    if args.next is None:
        args.next = kept = "" if args.status == "done" else str(previous.get("next_action") or "")
    current = revision(ROOT, excluded(value))
    other = tasks_elsewhere(value, only=task) if current["git_head"] else NOTHING_ELSEWHERE
    records = [*other["tasks"], *other["finished_elsewhere"]]
    if records and not previous:
        # A first checkpoint here must not create a second filename for work already on another branch.
        task = records[0]["id"]
        relative = f"docs/tasks/{task}.json"

    def other_path(item):
        return f"docs/tasks/{item.get('checkpoint_id', item['id'])}.json"

    # Saving hides a newer record of another branch, open or done. Read it whole: the overview cuts long texts.
    newer = [history().parsed(git("show", f"{item['commit']}:{other_path(item)}") or b"") or {} for item in records]
    recorded = {field: [text for record in (previous, *newer) for text in texts(record.get(field))]
                for field in ("rejected", "blockers", "evidence")}
    if not args.replace:
        # What was done and what failed stays recorded: retyping it is how it gets lost.
        # What was completed on another branch is not part of this one.
        args.completed = list(dict.fromkeys([*texts(previous.get("completed")), *args.completed]))
        args.rejected = list(dict.fromkeys([*recorded["rejected"], *args.rejected]))
    text = " ".join([args.summary, args.next, *args.completed, *args.blocker, *args.rejected, *args.evidence])
    if len(text.split()) > WORDS:
        raise ValueError(f"Checkpoint exceeds {WORDS} words: keep current state only and link details. "
                         "With --replace, only the --completed and --rejected entries you pass are kept.")
    states = {name: revision(path) for name, path in chosen.items()}
    proof = None
    if args.status in {"review", "done"}:
        if args.domain != "software":
            if not args.evidence:
                raise ValueError(" ".join(filter(None, [
                    "For non-software delivery, supply at least one evidence or artifact reference with --evidence.", unverified])))
        else:
            # The fingerprint is the proof: a later commit or checkpoint with identical sources keeps it valid.
            report = read_json(REPORT) if path_for(REPORT).is_file() else {}
            if workspace:
                if not chosen:
                    raise ValueError("In a workspace, select delivered repositories with --repo.")
                entries = report.get("repositories") if isinstance(report.get("repositories"), dict) else {}
                proof = {name: entries.get(name) for name in chosen}
                targets = {name: states[name]["source_fingerprint"] for name in chosen}
            else:
                proof, targets = {"project": report}, {"project": current["source_fingerprint"]}
            for name, wanted in targets.items():
                entry = proof[name] or {}
                if entry.get("status") != "passed" or not proof_current(
                        entry, value, chosen[name] if workspace else ROOT, name if workspace else None, source=wanted):
                    selector = next((s for s in reversed(args.repo) if s.partition("=")[0] == name), name)
                    where = f" for {name}: run verify --repo {shlex.quote(selector)}" if workspace else ": run verify"
                    raise ValueError("Missing passing verification for current sources" + where + " and retry.")
            proof = {name: shared_proof(entry) for name, entry in proof.items()}
            if not workspace:
                proof = proof["project"]
    data = {"id": task, "summary": args.summary, "domain": args.domain,
            "owner": args.owner, "status": args.status, "updated_at": stamp_after([previous, *newer]),
            "completed": args.completed, "blockers": args.blocker, "rejected": args.rejected, "next_action": args.next,
            "evidence": args.evidence, "repositories": sorted(chosen), "revision": current,
            "repository_revisions": states, "verification": proof if args.domain == "software" else None}
    if args.apply:
        save_json(relative, data)
    revisions = [("project", current), *states.items()]
    uncommitted = [name for name, state in revisions if not state.get("git_head")]
    dirty = [name for name, state in revisions if state.get("git_head") and state.get("working_tree_dirty")]
    warnings = [unverified] if unverified else []
    if kept:
        warnings.append(f"Next action kept from the previous checkpoint: {quoted(kept)}. Pass --next if it changed.")
    if uncommitted:
        warnings.append("No committed revision for " + ", ".join(uncommitted)
                        + ". Before cross-computer handoff, commit the code, refresh this checkpoint, then commit and push the checkpoint too.")
    if dirty:
        warnings.append("Uncommitted changes in " + ", ".join(dirty)
                        + ". Check which files need to travel. Metadata alone may also mark the checkout dirty.")
    if other["finished_elsewhere"] and args.status != "done":
        warnings.append(finished_line(other["finished_elsewhere"]))
    for item in other["tasks"]:
        warnings.append(f"A newer checkpoint of {task} is on branch {quoted(item['branch'])}, owner {quoted(item['owner'])}, "
                        f"updated {moment(item['updated_at'])}. Once saved, yours replaces it in every view. "
                        "Compare it before continuing and add what is still true: git show "
                        + shlex.quote(f"{flat(item['branch'])}:{other_path(item)}"))
    if other["error"]:
        warnings.append("Could not look for a newer checkpoint on other branches: " + flat(other["error"], 300))
    for field, title in (("rejected", "rejected approaches"), ("blockers", "blockers"), ("evidence", "evidence")):
        if dropped := [text for text in recorded[field] if text not in data[field]]:
            warnings.append(f"No longer recorded as {title}: " + listed((quoted(text) for text in dropped), 3)
                            + ". Pass what still holds again.")
    emit({"status": "saved" if args.apply else "plan", "path": relative, "checkpoint": data,
          "warnings": warnings,
          "coordination": "This file is not a distributed lock. Coordinate ownership and release in the tracker."})
    return 0


def tasks(_args):
    items, damaged = checkpoints()
    emit(items + [{"id": Path(name).stem, "status": "unreadable", "error": error} for name, error in damaged.items()])
    return 0


def openspec(args):
    package = path_for(".project/tooling/package.json")
    lock = path_for(".project/tooling/package-lock.json")
    if not all(path.is_file() for path in (path_for(DEPENDENCIES), package, lock)):
        raise ValueError("OpenSpec is not set up here. Run framework.py update <directory> --openspec from the skill.")
    spec = read_json(DEPENDENCIES)["openspec"]
    if read_json(".project/tooling/package.json")["dependencies"][spec["package"]] != spec["version"]:
        raise ValueError("OpenSpec version differs between manifest and package.json.")
    locked = read_json(".project/tooling/package-lock.json")
    if locked["packages"]["node_modules/" + spec["package"]]["version"] != spec["version"]:
        raise ValueError("OpenSpec version differs in the lockfile.")
    tool_root = path_for(".project/local/openspec")
    cli = tool_root / "node_modules" / "@fission-ai" / "openspec" / "bin" / "openspec.js"
    install = ["npm", "ci", "--prefix", str(tool_root), "--ignore-scripts", "--no-audit", "--no-fund"]
    # The project gets its own config.yaml, including the language context, before OpenSpec starts:
    # OpenSpec 2 rejects --language when that config exists.
    template = path_for(".project/tooling/openspec-config.yaml")
    creates = [] if path_for(OPENSPEC_CONFIG).exists() or not template.is_file() else [OPENSPEC_CONFIG]
    command = ["node", str(cli), "init", ".", "--tools", ",".join(spec["tools"]),
               "--profile", spec["profile"], "--no-animation"]
    environment = {"XDG_CONFIG_HOME": str(path_for(".project/local/xdg")),
                   "npm_config_cache": str(path_for(".project/local/npm-cache")),
                   "OPENSPEC_TELEMETRY": "0"}
    if not args.apply:
        emit({"status": "plan", "install_argv": install, "init_argv": command, "environment": environment, "creates": creates,
              "network": "npm downloads versions with integrity hashes pinned in the lockfile.",
              "scope": "OpenSpec files in the project; no global installation."})
        return 0
    for binary in ["node", "npm"]:
        if not shutil.which(binary):
            raise ValueError(f"Missing {binary}. OpenSpec requires Node >=22.12.0 and npm.")
    install, command = executable(install), executable(command)
    node_version = re.match(r"v?(\d+)\.(\d+)\.(\d+)", subprocess.check_output(executable(["node", "--version"]), text=True).strip())
    if not node_version or tuple(map(int, node_version.groups())) < (22, 12, 0):
        raise ValueError("OpenSpec requires Node >=22.12.0.")
    env = {**os.environ, **environment}
    tool_root.mkdir(parents=True, exist_ok=True)
    # The npm prefix is ignored project-local state; no personal npm configuration is edited.
    for source in [package, lock]:
        destination = path_for(".project/local/openspec/" + source.name)
        destination.write_bytes(source.read_bytes())
    result = subprocess.run(install, cwd=ROOT, env=env)
    if result.returncode:
        return result.returncode
    if creates:
        save_text(OPENSPEC_CONFIG, template.read_text(encoding="utf-8"))
    result = subprocess.run(command, cwd=ROOT, env=env)
    if result.returncode:
        return result.returncode
    expected = [f"{directory}/{skill}/SKILL.md" for directory in [".agents/skills", ".claude/skills"]
                for skill in spec.get("skills", ["openspec-propose"])]
    missing = [name for name in expected if not (ROOT / name).is_file()]
    emit({"status": "initialized" if not missing else "incomplete", "version": spec["version"], "missing": missing})
    return 1 if missing else 0


def spec(args):
    """Run the local CLI used by OpenSpec workflows, with the same local config."""
    executable = path_for(".project/local/openspec/node_modules/@fission-ai/openspec/bin/openspec.js")
    if not executable.is_file() or not shutil.which("node"):
        raise ValueError("Local OpenSpec CLI missing: run python3 scripts/project.py openspec --apply.")
    arguments = args.argv[1:] if args.argv[:1] == ["--"] else args.argv
    env = {**os.environ, "XDG_CONFIG_HOME": str(path_for(".project/local/xdg")),
           "OPENSPEC_TELEMETRY": "0"}
    return subprocess.run([shutil.which("node"), str(executable), *arguments], cwd=ROOT, env=env).returncode


def preflight(args):
    import preflight as checks
    return checks.entry(["check", *args.argv])


def main():
    if sys.argv[1:2] == ["preflight"]:
        import preflight as checks
        return checks.entry(["check", *sys.argv[2:]])
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    entry = sub.add_parser("language", help="Show or save the user's confirmed task/document language (any language).")
    entry.add_argument("--set", metavar="LANGUAGE")
    entry.add_argument("--apply", action="store_true")
    selector = "NAME or NAME=PATH for a worktree; repeatable."
    entry = sub.add_parser("status", help="Project overview: repositories, verification, open tasks and documents.")
    entry.add_argument("--text", action="store_true", help="Brief readable text instead of JSON.")
    entry = sub.add_parser("report", help="Readable project report in Markdown: work in progress, changes, decisions, documents.")
    entry.add_argument("--output", metavar="PATH", help="Write this .md file, relative to the project root, instead of printing.")
    entry = sub.add_parser("trace", help="Check that every landed change has a recorded reason: task, pull request or explanation.")
    entry.add_argument("--base", metavar="REF", help="Judge the changes of a proposal against this target branch.")
    entry.add_argument("--head", metavar="REF", default="HEAD")
    entry.add_argument("--text", action="store_true", help="Brief readable text instead of JSON.")
    entry.add_argument("--explain", metavar="SHA", help="Record why this landed commit has no task or pull request.")
    entry.add_argument("--reason", metavar="TEXT", help="The reason, with --explain.")
    entry.add_argument("--apply", action="store_true", help="Save the explanation.")
    sub.add_parser("doctor", help="Check the standard's structure; see warnings for remaining setup.")
    entry = sub.add_parser("verify", help="Run configured application commands and record local evidence.")
    entry.add_argument("--repo", action="append", default=[], metavar="NAME[=PATH]", help=selector)
    entry = sub.add_parser("repo", help="Register or update a workspace repository; --apply saves.")
    entry.add_argument("--name", required=True)
    entry.add_argument("--provider", choices=sorted(PIPELINES), help="Defaults to the workspace provider.")
    for field in ["url", "role", "default-branch"]:
        entry.add_argument("--" + field)
    entry.add_argument("--commands", help='Verification commands as JSON, for example \'[["npm","test"]]\'.')
    entry.add_argument("--apply", action="store_true")
    entry = sub.add_parser("repos", help="Workspace repository status; --apply clones missing repositories.")
    entry.add_argument("--apply", action="store_true")
    entry.add_argument("--ssh", action="store_true", help="Clone using SSH instead of HTTPS.")
    entry.add_argument("--update", action="store_true",
                       help="Fetch and fast-forward clean default-branch checkouts; leave other checkouts in place.")
    entry = sub.add_parser("hub", help="Generate the Project map draft, a child of the hub page.")
    entry.add_argument("--text", action="store_true", help="Markdown only instead of JSON.")
    entry = sub.add_parser("doc", help="Register a document: repository source and published page.")
    entry.add_argument("--id", required=True)
    entry.add_argument("--type", choices=DOCUMENT_TYPES)
    for field in ["title", "source", "page-url"]:
        entry.add_argument("--" + field)
    entry.add_argument("--published", action="store_true", help="Attest that the current source has been published.")
    entry.add_argument("--covers", metavar="PATH", action="append",
                       help="File or folder this document describes; repeatable, replaces the recorded list.")
    entry.add_argument("--reviewed", action="store_true", help="Attest that the text matches the covered paths as committed.")
    entry.add_argument("--apply", action="store_true")
    sub.add_parser("docs", help="List documents and publication/update needs.")
    sub.add_parser("integrations", help="Show saved integration links and status.")
    connection = sub.add_parser("link", help="Save service URLs with --apply, without verifying access.")
    for field in ["repository-url", "jira-url", "jira-project-key", "confluence-url", "confluence-space-key", "hub-url", "map-url"]:
        connection.add_argument("--" + field)
    connection.add_argument("--apply", action="store_true")
    task = sub.add_parser("checkpoint", help="Prepare current task state; --apply saves it.")
    for field in ["task", "owner"]:
        task.add_argument("--" + field, required=True)
    task.add_argument("--summary", help="Required the first time; kept when omitted.")
    task.add_argument("--status", choices=STATUSES, default="in_progress")
    task.add_argument("--domain", choices=["software", "ui", "infrastructure", "security", "marketing", "sales", "other"],
                      help="software the first time; kept when omitted.")
    task.add_argument("--next", help="Kept when omitted, except with --status done.")
    task.add_argument("--completed", action="append", default=[], help="Added to the recorded entries; repeatable.")
    for field in ["blocker", "evidence"]:
        task.add_argument("--" + field, action="append", default=[], help="The current ones only; repeatable.")
    task.add_argument("--rejected", action="append", default=[], metavar="APPROACH: WHY IT FAILED",
                      help="A tried approach that must not be repeated, added to the recorded ones; repeatable.")
    task.add_argument("--replace", action="store_true",
                      help="Keep only the --completed and --rejected entries passed now.")
    task.add_argument("--repo", action="append", default=[], metavar="NAME[=PATH]", help=selector)
    task.add_argument("--transfer-from")
    task.add_argument("--apply", action="store_true")
    sub.add_parser("tasks", help="Summarize checkpoints in docs/tasks.")
    entry = sub.add_parser("openspec", help="Preview OpenSpec setup; --apply installs from the lockfile.")
    entry.add_argument("--apply", action="store_true")
    cli = sub.add_parser("spec", add_help=False, help="Run the local OpenSpec CLI without implicit installation.")
    cli.add_argument("argv", nargs=argparse.REMAINDER)
    checks = sub.add_parser("preflight", add_help=False, help="Session checks for tools and service access.")
    checks.add_argument("argv", nargs=argparse.REMAINDER)
    args = parser.parse_args()
    if args.action in {"repo", "doc", "link", "language", "checkpoint", "trace"} and args.apply:
        # Protect read-modify-write within this checkout; this is not a distributed claim.
        with local_lock("project-metadata", wait=True):
            return globals()[args.action](args)
    return globals()[args.action](args)


if __name__ == "__main__":
    # A Windows console may use an encoding that cannot print every name, and a failed print would hide a completed write.
    for output in (sys.stdout, sys.stderr):
        output.reconfigure(encoding="utf-8", errors="backslashreplace")
    try:
        sys.exit(main())
    except (ValueError, OSError, KeyError, TypeError) as error:
        emit({"status": "error", "message": str(error)})
        sys.exit(2)
