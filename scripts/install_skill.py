#!/usr/bin/env python3
"""Install or upgrade the skills without a plugin marketplace. Preview by default."""
import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import sys
import tempfile

REPOSITORY = Path(__file__).resolve().parent.parent
SOURCE = REPOSITORY / "plugins/project-framework/skills"
MAIN = "project-framework"
RECORD = ".installed.json"


def package_files(root):
    return {path.relative_to(root).as_posix(): path for path in sorted(root.rglob("*"))
            if path.is_file() and path.name not in {".DS_Store", RECORD} and "__pycache__" not in path.parts}


def digests(files):
    return {name: hashlib.sha256(path.read_bytes()).hexdigest() for name, path in files.items()}


def source_files():
    """The skills call each other by sibling path, so they are always installed together."""
    skills = {path.parent.name: package_files(path.parent) for path in sorted(SOURCE.glob("*/SKILL.md"))}
    skills[MAIN]["LICENSE"] = REPOSITORY / "LICENSE"
    return skills


def number(version):
    return tuple(map(int, version.split(".")))


def installed_version(path):
    try:
        version = (path / "VERSION").read_text(encoding="utf-8").strip()
    except OSError:
        return None
    return version if re.fullmatch(r"\d+\.\d+\.\d+", version) else None


def local_changes(path):
    """Files changed since installation; None when an older installer left no record to compare."""
    try:
        recorded = json.loads((path / RECORD).read_text(encoding="utf-8"))["files"]
    except (OSError, ValueError, KeyError, TypeError):
        return None
    current = digests(package_files(path))
    return sorted(name for name in recorded.keys() | current.keys() if recorded.get(name) != current.get(name))


def earlier_copies(root, missing):
    """How to put back skills that are only in a backup; the names of the backups end with their time."""
    moves = []
    for name, path in missing.items():
        copies = [backup / name for backup in root.glob("project-framework-backup-*") if (backup / name).is_dir()]
        if copies:
            newest = max(copies, key=lambda copy: copy.parent.name.rsplit("-", 1)[1])
            moves.append(f"put {newest} in place of {path}")
    return moves


def client_root(client, args):
    base = (args.project or args.base or Path.home()).expanduser().resolve()
    if client == "claude" and not args.project and not args.base and os.environ.get("CLAUDE_CONFIG_DIR"):
        root = Path(os.environ["CLAUDE_CONFIG_DIR"]).expanduser().resolve()
        return root, root
    # Codex reads personal and project skills from .agents/skills; CODEX_HOME holds configuration only.
    return base / (".agents" if client == "codex" else ".claude"), base


def plan_client(client, args, skills, version):
    root, safety_root = client_root(client, args)
    paths = {name: root / "skills" / name for name in skills}
    for path in paths.values():
        if REPOSITORY == path or REPOSITORY in path.parents or path in REPOSITORY.parents:
            raise ValueError("Installation cannot contain or be contained in the source package.")
        current = safety_root
        for part in path.relative_to(safety_root).parts:
            current /= part
            if current.is_symlink():
                raise ValueError("Symbolic-link destination not allowed: " + str(current))
    entry = {"client": client, "paths": list(map(str, paths.values())), "available": version,
             "installed": installed_version(paths[MAIN]), "action": "install"}
    present = [name for name, path in paths.items() if path.exists()]
    if moves := earlier_copies(root, {name: path for name, path in paths.items() if name not in present}):
        entry["earlier_copy"] = ("A skill was missing here and a backup holds it, as after an interrupted upgrade. To return to "
                                 f"that copy, {' and '.join(moves)}. Installing this version leaves the backup in place.")
    if not present:
        return entry, root, paths
    changes = {name: local_changes(paths[name]) for name in present}
    if all(name in present and digests(package_files(path)) == digests(skills[name]) for name, path in paths.items()):
        entry["action"] = "current"
        return entry, root, paths
    if entry["installed"] and number(entry["installed"]) > number(version):
        entry.update(action="refused", reason="The installed version is newer than this package.")
        return entry, root, paths
    entry["action"] = "upgrade"
    entry["changed_files"] = sorted(f"{name}/{item}" for name, items in changes.items() for item in items or [])
    if any(items is None for items in changes.values()):
        entry["note"] = "Installed without a file record: local edits cannot be detected. The old copy is kept."
    if not args.upgrade:
        entry.update(action="refused", reason="Already installed. Review this plan, then add --upgrade. "
                                              "The replaced copy is kept outside the skills directory.")
    return entry, root, paths


def apply_client(entry, root, paths, skills, version):
    """Prepare complete copies first, then swap directories; restore the old ones if a swap fails."""
    root.mkdir(parents=True, exist_ok=True)
    staging = Path(tempfile.mkdtemp(prefix=".project-framework-", dir=root))
    # Outside skills/: a backup there would be discovered as a duplicate skill.
    backup = root / (f"project-framework-backup-{entry['installed'] or 'unknown'}-"
                     + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ"))
    moved, placed = [], []
    try:
        for name, files in skills.items():
            for relative, source in files.items():
                target = staging / name / relative
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(source, target)
            record = {"version": version, "files": digests(package_files(staging / name))}
            (staging / name / RECORD).write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
        for name, path in paths.items():
            path.parent.mkdir(parents=True, exist_ok=True)
            if path.exists():
                backup.mkdir(exist_ok=True)
                os.replace(path, backup / name)
                moved.append(name)
            os.replace(staging / name, path)
            placed.append(name)
    except BaseException:
        for name in placed:
            shutil.rmtree(paths[name], ignore_errors=True)
        for name in moved:
            os.replace(backup / name, paths[name])
        if backup.is_dir():
            backup.rmdir()
        raise
    finally:
        shutil.rmtree(staging, ignore_errors=True)
    if moved:
        entry["backup"] = str(backup)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--client", choices=["codex", "claude", "both"], default="codex")
    parser.add_argument("--project", type=Path, help="Install in a project instead of the personal profile.")
    parser.add_argument("--base", type=Path, help="Explicit base directory for a portable personal installation.")
    parser.add_argument("--upgrade", action="store_true", help="Replace an installed copy and keep the old one as a backup.")
    parser.add_argument("--apply", action="store_true", help="Write the planned changes.")
    args = parser.parse_args()
    if args.project and args.base:
        parser.error("Choose either --project or --base.")
    skills = source_files()
    version = (SOURCE / MAIN / "VERSION").read_text(encoding="utf-8").strip()
    clients = ["codex", "claude"] if args.client == "both" else [args.client]
    plans = [plan_client(client, args, skills, version) for client in clients]
    for entry, root, paths in plans:
        if args.apply and entry["action"] in {"install", "upgrade"}:
            try:
                apply_client(entry, root, paths, skills, version)
                entry["action"] = {"install": "installed", "upgrade": "upgraded"}[entry["action"]]
            except OSError as error:  # The other client is independent: finish it and report both.
                entry.update(action="failed", reason=str(error))
    actions = {entry["action"] for entry, *_ in plans}
    status = "error" if "failed" in actions else "refused" if "refused" in actions else "applied" if args.apply else "plan"
    print(json.dumps({"status": status,
                      "clients": [entry for entry, *_ in plans],
                      "note": "Open a new session to load the skills. Remove this copy if you install the plugin instead."},
                     indent=2))
    return 2 if status in {"error", "refused"} else 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (ValueError, OSError) as error:
        print(json.dumps({"status": "error", "message": str(error)}))
        sys.exit(2)
