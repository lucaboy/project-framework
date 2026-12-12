"""Local Git observations for resuming work, including projects with older runtimes."""
import json
import os
from pathlib import Path
import re
import subprocess


MANIFEST = ".project/template-state.json"
TASK = r"[A-Za-z0-9][A-Za-z0-9_-]{0,79}"


def git(root, *argv):
    # Avoid index refreshes and implicit object downloads in partial clones.
    result = subprocess.run(
        ["git", "--no-optional-locks", "-c", "core.fsmonitor=false", "-C", str(root), *argv],
        capture_output=True, env={**os.environ, "GIT_NO_LAZY_FETCH": "1", "GIT_ALLOW_PROTOCOL": ""},
    )
    return result.stdout.decode("utf-8", "replace").rstrip("\n") if not result.returncode else None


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


def worktrees(root, task):
    raw = git(root, "worktree", "list", "--porcelain", "-z")
    if raw is None:
        return None
    records = [dict(field.split(" ", 1) if " " in field else (field, "") for field in part.split("\0"))
               for part in raw.split("\0\0") if part]
    summary = {"count": len(records), "prunable": sum("prunable" in item for item in records)}
    if task:
        pattern = re.compile(r"(?<![A-Za-z0-9])" + re.escape(task) + r"(?![A-Za-z0-9])", re.I)
        summary["branch_matches"] = [
            {"path": item["worktree"], "branch": item["branch"].removeprefix("refs/heads/"),
             "head": item.get("HEAD"), "prunable": "prunable" in item}
            for item in records if pattern.search(item.get("branch", ""))]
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
        summary["task"] = {"id": task, "local": task in local, "git_status": changes.get(task),
                           "on_target": task in target if target is not None else None}
    return summary


def checkout(root, target, task):
    path = root / MANIFEST
    if (root / ".project").is_symlink() or path.is_symlink() or (root / ".git").is_symlink():
        return {"path": str(root), "error": "Unsupported symbolic link in project metadata."}
    top = git(root, "rev-parse", "--show-toplevel")
    if not top or Path(top).resolve() != root:
        return {"path": str(root), "error": "Git root unavailable."}
    working = manifest(path.read_bytes() if path.is_file() else None)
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
            or any(item and item["state"] in ("invalid", "unavailable") for item in
                   (working, report["head_template"], (report["target"] or {}).get("template")))):
        report["error"] = "Incomplete Git or template data."
    return report


def inspect(root, version, target, task):
    if not root.is_dir():
        raise ValueError("Inspect an existing directory.")
    if task is not None and not re.fullmatch(TASK, task):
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
