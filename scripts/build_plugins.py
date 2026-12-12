#!/usr/bin/env python3
"""Build the Codex and Claude Code submission ZIPs from the same skill sources."""

import argparse
import json
from pathlib import Path
import re
import subprocess
import tempfile
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo


ROOT = Path(__file__).resolve().parent.parent
PACKAGING = ROOT / "packaging"
NAME = "project-framework"
SKILL_ROOT = f"skills/{NAME}"
SKILL_FILES = (
    "SKILL.md", "VERSION", "VALIDATION.md", "agents/openai.yaml",
    "scripts/adoption.py", "scripts/framework.py", "scripts/inspection.py",
)


def skill_payload():
    # Include hidden project templates and exclude untracked state, even under assets/.
    tracked = subprocess.check_output(
        ["git", "ls-files", "-z", "--", "assets/project/", "references/"], cwd=ROOT,
    ).decode("utf-8").split("\0")
    payload = {}
    for name in (*SKILL_FILES, *filter(None, tracked)):
        source = ROOT / name
        if source.resolve() != source or not source.is_file():
            raise ValueError(f"Missing or unsupported skill file: {name}")
        payload[f"{SKILL_ROOT}/{name}"] = source.read_bytes()
    return payload


def json_file(value):
    return (json.dumps(value, indent=2) + "\n").encode("utf-8")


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
    args = parser.parse_args()

    version = (ROOT / "VERSION").read_text(encoding="utf-8").strip()
    if not re.fullmatch(r"(0|[1-9][0-9]*)(\.(0|[1-9][0-9]*)){2}", version):
        parser.error("VERSION must be a semantic release version such as 1.0.0.")

    manifest = json.loads((PACKAGING / "claude-code.json").read_text(encoding="utf-8"))
    manifest.update(name=NAME, version=version)
    codex_manifest = {
        "$schema": "https://agent-plugins.org/schemas/1.0.0/plugin.schema.json",
        **manifest,
        **json.loads((PACKAGING / "codex.json").read_text(encoding="utf-8")),
    }
    files = {
        **skill_payload(),
        "LICENSE": (ROOT / "LICENSE").read_bytes(),
        "README.md": (PACKAGING / "PLUGIN_README.md").read_bytes(),
        "assets/icon.png": (PACKAGING / "icon.png").read_bytes(),
    }
    variants = {
        "codex": ("plugin.json", codex_manifest),
        "claude-code": (".claude-plugin/plugin.json", manifest),
    }
    args.output_dir.mkdir(parents=True, exist_ok=True)
    for client, (manifest_path, metadata) in variants.items():
        path = args.output_dir / f"{NAME}-{client}-{version}.zip"
        write_zip(path, {**files, manifest_path: json_file(metadata)})
        print(path.resolve())


if __name__ == "__main__":
    main()
