"""Local Git observations for resuming work, including projects with older runtimes."""
import json
import os
from pathlib import Path
import re
import subprocess


MANIFEST = ".project/template-state.json"
TASK = r"[A-Za-z0-9][A-Za-z0-9_-]{0,79}"
MATCHES = 20


def git(root, *argv, text=None, binary=False):
    # Avoid index refreshes and implicit object downloads in partial clones.
    result = subprocess.run(
        ["git", "--no-optional-locks", "-c", "core.fsmonitor=false", "-C", str(root), *argv],
        capture_output=True, input=text.encode("utf-8", "surrogateescape") if text is not None else None,
        env={**os.environ, "GIT_NO_LAZY_FETCH": "1", "GIT_ALLOW_PROTOCOL": ""},
    )
    if result.returncode:
        return None
    return result.stdout if binary else result.stdout.decode("utf-8", "replace").rstrip("\n")


def manifest(raw):
    if raw is None:
        return {"state": "absent"}
    try:
        data = json.loads(raw)
        kind = data["answers"]["kind"]
        version = data["template_version"]
        if (data["schema_version"] == 1 and kind in ("single", "workspace", "component")
                and re.fullmatch(r"\d+\.\d+\.\d+", version)):
            return {"state": "present", "kind": kind, "version": version}
    except (ValueError, KeyError, TypeError):
        pass
    return {"state": "invalid"}


def committed_template(root, commit):
    raw = git(root, "cat-file", "blob", commit + ":" + MANIFEST)
    if raw is None and git(root, "ls-tree", "--name-only", commit, "--", MANIFEST) != "":
        return {"state": "unavailable"}  # Missing object in a partial clone, or unreadable tree.
    return manifest(raw)


class Task:
    """Recognize 1.x filenames without treating every number or custom ID as a tracker issue."""

    def __init__(self, root, manifest_raw, value):
        def metadata(raw):
            try:
                data = json.loads(raw)
                return data if isinstance(data, dict) else {}
            except (ValueError, TypeError):
                return {}

        config = root / ".project/config.json"
        settings = metadata(config.read_bytes()) if not config.is_symlink() and config.is_file() else {}
        answers = metadata(manifest_raw).get("answers")
        github = settings.get("tracker", answers.get("tracker") if isinstance(answers, dict) else None) == "github"
        links = settings.get("map_links")
        keys = [link.get("project_key") for link in links if isinstance(link, dict)] if isinstance(links, list) else []
        if isinstance(settings.get("integrations"), dict):
            keys.append(settings["integrations"].get("jira_project_key"))
        if value.startswith("#") or github and value.isdecimal():
            value = "GH-" + value.lstrip("#")
        key, _, number = value.upper().rpartition("-")
        recognized = key and number.isdecimal() and key in ("GH", *keys)
        self.id = value.upper() if recognized else value
        self.aliases = {self.id}
        branch = r"(?<![A-Za-z0-9])" + re.escape(self.id)
        if recognized and github and key == "GH":
            self.aliases.add(number)
            branch += r"|(?:^|/)#?" + number
        self.branch = re.compile(r"(?:" + branch + r")(?![A-Za-z0-9])", re.I)
        self.recognized = recognized

    def matches(self, name):
        return (name.upper() if self.recognized else name) in self.aliases


def task_files(root, heads, task):
    """Read directory entries in one batch. Never read the contents of the checkpoints."""
    # A missing root tree in a treeless clone looks like a tip with no docs/tasks directory.
    roots = git(root, "cat-file", "--batch-check=%(objecttype)", text="".join(f"{head}^{{tree}}\n" for head in heads))
    if roots is None or roots.splitlines() != ["tree"] * len(heads):
        return None
    data = git(root, "cat-file", "--batch", binary=True, text="".join(f"{head}:docs/tasks/\n" for head in heads))
    if data is None:
        return None
    found, position = {}, 0
    for head in heads:
        end = data.index(b"\n", position)
        header, position = data[position:end].split(), end + 1
        found[head] = []
        if len(header) != 3:  # No task directory at this tip.
            continue
        oid, kind, size = header
        end = position + int(size)
        # A Git tree entry is mode, space, filename, NUL and the raw object ID.
        while kind == b"tree" and position < end:
            nul = data.index(b"\0", position)
            mode, name = data[position:nul].split(b" ", 1)
            position = nul + 1 + len(oid) // 2
            match = re.fullmatch(r"(" + TASK + r")\.json", name.decode("utf-8", "replace"))
            if mode.startswith(b"100") and match and task.matches(match[1]):
                found[head].append(match[1])
        position = end + 1
    return found


def task_branches(root, task):
    """Known branches that carry this task: its handoff is often committed only on the task branch."""
    raw = git(root, "for-each-ref", "--sort=-committerdate",
              "--format=%(refname)%09%(objectname)%09%(committerdate:iso-strict)%09%(symref)",
              "refs/heads", "refs/remotes")
    if raw is None:
        return None
    refs = [line.split("\t") for line in raw.split("\n")]  # Branch names may contain Unicode line separators.
    refs = [fields[:3] for fields in refs if len(fields) == 4 and not fields[3]]  # origin/HEAD repeats its target.
    found = task_files(root, dict.fromkeys(head for _, head, _ in refs), task)
    if found is None:
        return None
    matches = [{"ref": ref, "head": head, "committed_at": date, "checkpoint": bool(found[head]),
                "checkpoint_ids": found[head]} for ref, head, date in refs if found[head] or task.branch.search(ref)]
    return {"count": len(matches), "newest": matches[:MATCHES]}


def worktrees(root, task):
    raw = git(root, "worktree", "list", "--porcelain", "-z")
    if raw is None:
        return None
    records = [dict(field.split(" ", 1) if " " in field else (field, "") for field in part.split("\0"))
               for part in raw.split("\0\0") if part]
    summary = {"count": len(records), "prunable": sum("prunable" in item for item in records)}
    if task:
        summary["branch_matches"] = [
            {"path": item["worktree"], "branch": item["branch"].removeprefix("refs/heads/"),
             "head": item.get("HEAD"), "prunable": "prunable" in item}
            for item in records if task.branch.search(item.get("branch", ""))]
    return summary


def checkpoint_summary(root, commit, task):
    # Count names only. A matching path may have different content or be an untracked collision.
    directory = root / "docs/tasks"
    if (root / "docs").is_symlink() or directory.is_symlink():
        return None
    local = {path.stem for path in directory.glob("*.json")
             if re.fullmatch(TASK, path.stem) and not path.is_symlink() and path.is_file()}
    status = git(root, "status", "--porcelain=v1", "--no-renames", "-z", "-uall", "--", "docs/tasks")
    if status is None:
        return None
    changes = {Path(line[3:]).stem: line[:2] for line in status.split("\0")
               if re.fullmatch(r".. docs/tasks/" + TASK + r"\.json", line)}
    summary = {"local": len(local), "uncommitted": len(changes),
               "untracked": sum(code == "??" for code in changes.values())}
    target = None
    if commit:
        paths = git(root, "ls-tree", "-r", "--name-only", "-z", commit, "--", "docs/tasks")
        if paths is None:
            return None
        target = {Path(p).stem for p in paths.split("\0") if re.fullmatch(r"docs/tasks/" + TASK + r"\.json", p)}
        summary.update(local_only=len(local - target), target_only=len(target - local),
                       untracked_on_target=sorted(key for key in target if changes.get(key) == "??"))
    if task:
        present = sorted(filter(task.matches, local))
        there = sorted(filter(task.matches, target or ()))
        edits = {name: code for name, code in changes.items() if task.matches(name)}
        if target is not None:
            # The files can coexist on disk yet describe the same tracker issue.
            summary["untracked_aliases_on_target"] = [
                {"local": name, "target": other} for name in present if edits.get(name) == "??"
                for other in there if name != other]
        summary["task"] = {"id": task.id, "local": bool(present), "git_status": next(iter(edits.values()), None),
                           "on_target": bool(there) if target is not None else None}
        if any(name != task.id for name in [*present, *there, *edits]):
            summary["task"].update(local_ids=present, target_ids=there if target is not None else None, edits=edits)
    return summary


def checkout(root, target, task):
    path = root / MANIFEST
    if (root / ".project").is_symlink() or path.is_symlink() or (root / ".git").is_symlink():
        return {"path": str(root), "error": "Unsupported symbolic link in project metadata."}
    # Git compares the paths itself: letter case and Unicode form can differ from the ones on disk.
    if git(root, "rev-parse", "--is-inside-work-tree", "--show-prefix") != "true":
        records = [part.split("\0") for part in (git(root, "worktree", "list", "--porcelain", "-z") or "").split("\0\0")]
        trees = [record[0].removeprefix("worktree ") for record in records if record[0] and "bare" not in record]
        return {"path": str(root), "error": "No working tree at this path." + (
                    " Inspect one of its worktrees instead." if trees else " Git root unavailable."),
                "worktree_paths": trees[:MATCHES]}
    raw = path.read_bytes() if path.is_file() else None
    working, task = manifest(raw), Task(root, raw, task) if task else None
    head = git(root, "rev-parse", "--verify", "HEAD")
    branch = git(root, "branch", "--show-current") or None
    upstream = git(root, "for-each-ref", "--format=%(upstream)", "refs/heads/" + branch) if branch else None
    upstream = upstream or None
    ref = target or upstream
    # Plain rev-parse can choose a local branch named origin/main over the remote-tracking ref.
    resolved = git(root, "-c", "core.warnAmbiguousRefs=true", "rev-parse", "--symbolic-full-name",
                   "--verify", "--end-of-options", ref) if ref else None
    commit = git(root, "rev-parse", "--verify", "--end-of-options", resolved + "^{commit}") if resolved else None
    status = git(root, "status", "--porcelain=v1", "-z", "-unormal", "--ignore-submodules=none")
    report = {"path": str(root), "branch": branch, "head": head, "upstream": upstream,
              "dirty": bool(status) if status is not None else None, "working_template": working,
              "head_template": committed_template(root, head) if head else None,
              "worktrees": worktrees(root, task), "checkpoints": checkpoint_summary(root, commit, task),
              "target": {"ref": ref, "head": commit} if ref else None}
    if task:
        report["task_branches"] = task_branches(root, task)
    if commit:
        comparison = report["target"]
        comparison["template"] = report["head_template"] if head == commit else committed_template(root, commit)
        if head and head != commit and git(root, "rev-parse", "--is-shallow-repository") != "false":
            report["error"] = "Shallow or unavailable history. Ahead/behind counts withheld."
        elif head:
            counts = git(root, "rev-list", "--left-right", "--count", head + "..." + commit)
            if counts:
                comparison["ahead"], comparison["behind"] = map(int, counts.split())
            else:
                report["error"] = "Could not compare local history."
    elif ref:
        report["error"] = "Target ref unavailable or ambiguous. Check the full local ref name."
    if (status is None or report["checkpoints"] is None or report["worktrees"] is None
            or (task and report["task_branches"] is None)
            or any(item and item["state"] in ("invalid", "unavailable") for item in
                   (working, report["head_template"], (report["target"] or {}).get("template")))):
        report["error"] = "Incomplete Git or template data."
    return report


def inspect(root, version, target, task):
    if not root.is_dir():
        raise ValueError("Inspect an existing directory.")
    if task is not None and not re.fullmatch(r"#\d+|" + TASK, task):
        raise ValueError("Invalid task ID.")
    if target is not None and not re.fullmatch(r"[\w][\w./+-]*", target):
        raise ValueError("Specify a local Git ref such as origin/main.")
    # Do not descend into archives, nested dependencies or arbitrary worktree directories.
    roots = [root] if (root / ".git").exists() else sorted(
        p for p in root.iterdir() if not p.is_symlink() and p.is_dir() and (p / ".git").exists())
    if not roots:
        raise ValueError("No Git checkout at this path or in its immediate children.")
    results = [checkout(path, target, task) for path in roots]
    return {"status": "partial" if any("error" in result for result in results) else "inspected",
            "skill_version": version, "remote_operations": [], "checkouts": results,
            "note": "Local refs only. Confirm the integration target and remote state separately. "
                    "Checkpoint counts compare paths. Inspect content before reconciling changes."}
