#!/usr/bin/env python3
"""Build the Codex and Claude Code submission ZIPs from the installable plugin directory."""

import argparse
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo


ROOT = Path(__file__).resolve().parent.parent
PLUGIN = ROOT / "plugins/project-framework"
NAME = "project-framework"
# One directory serves both clients; each archive carries only its own manifest.
MANIFESTS = {"codex": "plugin.json", "claude-code": ".claude-plugin/plugin.json"}
CLIENT_FILES = {"codex": ("plugin.json",), "claude-code": (".claude-plugin/",)}


def git(*arguments):
    result = subprocess.run(["git", "-C", str(ROOT), *arguments], capture_output=True)
    if result.returncode:
        raise ValueError("Build from a Git checkout of this repository.")
    return result.stdout.decode("utf-8")


def plugin_files(allow_dirty):
    if Path(git("rev-parse", "--show-toplevel").strip()).resolve() != ROOT:
        raise ValueError("Build from the root of this repository, not from a copy inside another one.")
    pathspec = ("--", PLUGIN.relative_to(ROOT).as_posix())
    if not allow_dirty and git("status", "--porcelain", "--untracked-files=all", *pathspec).strip():
        raise ValueError("Uncommitted changes in the plugin: commit them, or use --allow-dirty for a local test build.")
    selection = ("--cached", "--others", "--exclude-standard") if allow_dirty else ("--cached",)
    files = {}
    for name in filter(None, git("ls-files", "-z", *selection, *pathspec).split("\0")):
        source = ROOT / name
        if allow_dirty and not source.exists():
            continue  # Deleted in the working tree but still in the index.
        if source.resolve() != source or not source.is_file():
            raise ValueError(f"Missing or unsupported plugin file: {name}")
        relative = source.relative_to(PLUGIN).as_posix()
        if not relative.startswith("evals/"):  # For maintainers: a user of the plugin has no use for them.
            files[relative] = source.read_bytes()
    return files


def write_zip(path, files):
    with tempfile.NamedTemporaryFile(dir=path.parent, suffix=".zip", delete=False) as stream:
        staged = Path(stream.name)
    try:
        with ZipFile(staged, "w") as archive:
            for name, data in sorted(files.items()):
                entry = ZipInfo(name)
                entry.create_system = 3
                entry.external_attr = 0o100644 << 16
                archive.writestr(entry, data, compress_type=ZIP_DEFLATED)
        staged.chmod(0o644)
        staged.replace(path)
    finally:
        staged.unlink(missing_ok=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, default=ROOT / "dist")
    parser.add_argument("--allow-dirty", action="store_true", help="Include uncommitted files and mark the archive names.")
    args = parser.parse_args()

    files = plugin_files(args.allow_dirty)
    version = files[f"skills/{NAME}/VERSION"].decode("utf-8").strip()
    if not re.fullmatch(r"(0|[1-9][0-9]*)(\.(0|[1-9][0-9]*)){2}", version):
        raise ValueError("VERSION must be a semantic release version such as 1.0.0.")
    for path in MANIFESTS.values():
        manifest = json.loads(files[path])
        if (manifest["name"], manifest["version"]) != (NAME, version):
            raise ValueError(f"{path} does not match VERSION {version}: clients would miss the update.")
    suffix = "-dirty" if args.allow_dirty else ""
    args.output_dir.mkdir(parents=True, exist_ok=True)
    for client in MANIFESTS:
        others = tuple(name for other, names in CLIENT_FILES.items() if other != client for name in names)
        selected = {name: data for name, data in files.items() if not name.startswith(others)}
        path = args.output_dir / f"{NAME}-{client}-{version}{suffix}.zip"
        write_zip(path, selected)
        print(path.resolve())


if __name__ == "__main__":
    try:
        main()
    except (ValueError, KeyError, OSError) as error:
        print(f"Build stopped: {error}", file=sys.stderr)
        sys.exit(2)
