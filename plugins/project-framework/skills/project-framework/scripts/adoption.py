"""Conservative adoption of existing repositories; no application commands executed."""
from __future__ import annotations

from collections import deque
import hashlib
import json
from pathlib import Path, PurePosixPath
import posixpath
import re
from urllib.parse import quote


INSTRUCTIONS = {"AGENTS.md", "AGENTS.override.md", "CLAUDE.md"}
MANIFESTS = {"package.json", "pyproject.toml", "requirements.txt", "go.mod", "Cargo.toml",
             "composer.json", "Gemfile", "Dockerfile", "docker-compose.yml", "compose.yaml",
             "pnpm-lock.yaml", "yarn.lock", "package-lock.json", "Makefile", "justfile", "pom.xml",
             "build.gradle", "build.gradle.kts", "pubspec.yaml", "theme.json", "block.json"}
SKIP = {".git", "node_modules", ".venv", "venv", "vendor", "third_party", "bower_components", "Pods",
        "dist", "build", ".project"}
# An existing project may keep sources in these directories: only new projects get rules for them.
GENERIC_IGNORES = {b"dist/", b"build/", b"coverage/", b"node_modules/", b".venv/"}
DOCUMENTS_MARKER = b"<!-- existing documents -->"


def markers(name):
    if name == ".gitignore":
        return b"# >>> project-framework >>>\n", b"# <<< project-framework <<<\n"
    return b"<!-- project-framework:begin -->\n", b"<!-- project-framework:end -->\n"


def block_bounds(data, name):
    start, end = markers(name)
    starts = list(re.finditer(re.escape(start.rstrip(b"\n")) + rb"\r?\n", data))
    ends = list(re.finditer(re.escape(end.rstrip(b"\n")) + rb"\r?\n", data))
    if len(starts) != 1 or len(ends) != 1:
        raise ValueError("Managed section missing, duplicated or damaged: " + name)
    first, last = starts[0].end(), ends[0].start()
    if first > last:
        raise ValueError("Invalid managed section: " + name)
    return first, last, b"\r\n" if starts[0].group().endswith(b"\r\n") else b"\n"


def has_markers(data, name):
    return any(marker.rstrip(b"\n") in data for marker in markers(name))


def block_content(data, name):
    first, last, _ = block_bounds(data, name)
    return data[first:last].replace(b"\r\n", b"\n")


def replace_block(current, body, name, append=False):
    if current.startswith((b"\xff\xfe", b"\xfe\xff")):
        raise ValueError(f"{name} is saved as UTF-16: save it as UTF-8 first.")
    start, end = markers(name)
    body = body.replace(b"\r\n", b"\n").rstrip(b"\n") + b"\n"
    if start.rstrip(b"\n") in current or end.rstrip(b"\n") in current:
        first, last, newline = block_bounds(current, name)
        if append:
            raise ValueError("Section already present without a manifest: inspect " + name)
        return current[:first] + body.replace(b"\n", newline) + current[last:]
    if not append:
        raise ValueError("Managed section removed: " + name)
    separator = b"\n\n" if current and not current.endswith(b"\n") else b"\n" if current else b""
    return current + separator + start + body + end


def metadata(data, ownership, name):
    item = {"sha256": hashlib.sha256(data.replace(b"\r\n", b"\n")).hexdigest(), "ownership": ownership}
    if ownership == "block":
        item["block_sha256"] = hashlib.sha256(block_content(data, name)).hexdigest()
    return item


def ownership(name, data, project_owned):
    """A template that ships its own markers is managed as a section from the first write."""
    if markers(name)[0] in data:
        return "block"
    return "project" if name in project_owned else "template"


def managed_body(name, incoming, current=b""):
    """Section for a file the project already had; current is the section it holds now, if any."""
    if markers(name)[0] in incoming:
        return block_content(incoming, name)
    if name == ".gitignore":
        kept = current.splitlines()
        return b"".join(line + b"\n" for line in incoming.splitlines() if line not in GENERIC_IGNORES or line in kept)
    if name.casefold() == "readme.md":
        return ("## Project status and documentation\n\n"
                "- What is in progress, what changed and why: run `python3 scripts/project.py report`, or open it from "
                "the latest CI run if the pipeline publishes it.\n"
                "- Documentation and decisions: start from [docs/INDEX.md](docs/INDEX.md).\n"
                "- Rules for coding agents: [AGENTS.md](AGENTS.md).\n"
                "- Something wrong or missing: open a task in the project's tracker.\n").encode()
    return incoming


def merge_hooks(current, incoming, name):
    try:
        existing = json.loads(current)
    except ValueError as error:
        raise ValueError(f"{name} is not plain JSON ({error}): remove comments and trailing commas, then retry.") from None
    template = json.loads(incoming)
    if not isinstance(existing, dict) or not isinstance(existing.setdefault("hooks", {}), dict):
        raise ValueError("Invalid hooks configuration.")
    for event, groups in template["hooks"].items():
        dest = existing["hooks"].setdefault(event, [])
        if not isinstance(dest, list):
            raise ValueError("Invalid hooks event: " + event)
        for group in groups:
            # Same command under another matcher does not cover the requested events.
            commands = {h.get("command") for g in dest if isinstance(g, dict) and g.get("matcher", "") == group.get("matcher", "")
                        for h in g.get("hooks", []) if isinstance(h, dict)}
            if not all(h.get("command") in commands for h in group["hooks"]):
                dest.append(group)
    # Deny rules are additive too: the project's own rules stay, the standard's are added once.
    wanted = template.get("permissions", {}).get("deny", [])
    if wanted:
        permissions = existing.setdefault("permissions", {})
        if not isinstance(permissions, dict) or not isinstance(permissions.setdefault("deny", []), list):
            raise ValueError("Invalid permissions configuration.")
        permissions["deny"].extend(rule for rule in wanted if rule not in permissions["deny"])
    return (json.dumps(existing, ensure_ascii=False, indent=2) + "\n").encode()


def case_variants(names, existing):
    """Existing paths that differ from a planned one only by letter case: {planned path or directory: existing}.

    The same two names are one file on macOS and Windows and two files on Linux."""
    known = {}
    for path in existing:
        known.setdefault(path.casefold(), set()).add(path)
    found = {}
    for name in names:
        for path in [*reversed(PurePosixPath(name).parents), PurePosixPath(name)][1:]:
            same = known.get(path.as_posix().casefold(), set())
            if same and path.as_posix() not in same:
                found[path.as_posix()] = min(same)
                break
    return found


def existing_paths(root, names, tracked):
    """Spelling in the Git index and on disk of everything beside the planned files."""
    tops = {name.split("/")[0].casefold() for name in names}
    paths = {path.as_posix() for name in tracked or () if name.split("/")[0].casefold() in tops
             for path in (PurePosixPath(name), *PurePosixPath(name).parents)}
    for directory in {parent for name in names for parent in PurePosixPath(name).parents}:
        if (root / directory).is_dir():
            paths.update((directory / child.name).as_posix() for child in (root / directory).iterdir())
    return paths


def other_readme(root):
    """The README of a project that keeps it in another format: README.rst, README.txt or README."""
    names = sorted(path.name for path in root.iterdir() if path.stem.casefold() == "readme" and path.is_file()) if root.is_dir() else []
    return names[0] if names and "readme.md" not in map(str.casefold, names) else ""


def project_files(root, listed):
    """Project files without dependencies and outputs, and whether a limit was reached.

    listed holds the names known to Git; without them the walk is bounded, nearest directories first."""
    if listed is not None:
        return sorted(name for name in listed if not SKIP.intersection(PurePosixPath(name).parts[:-1])), False
    names, queue, visited = [], deque([root]), 0
    while queue and visited < 1000:
        directory = queue.popleft()
        visited += 1
        try:
            children = sorted(directory.iterdir())
        except OSError:
            continue
        for child in children:
            if child.is_symlink():
                continue
            if child.is_dir():
                if child.name not in SKIP:
                    queue.append(child)
            elif child.is_file():
                names.append(child.relative_to(root).as_posix())
    return sorted(names), bool(queue)


def shown(name):
    """A file name that can be saved as UTF-8 even when the name on disk is not."""
    return name.encode("utf-8", "surrogateescape").decode("utf-8", "replace")


def inventory(root, names, truncated):
    def present(selected):
        return [shown(name) for name in names if PurePosixPath(name).name in selected
                and (root / name).is_file() and not (root / name).is_symlink()]

    manifests = present(MANIFESTS)
    nested = [name for name in present(INSTRUCTIONS) if "/" in name]
    return {"manifests_found": manifests[:80], "nested_instructions": nested[:40],
            "inventory_truncated": truncated or len(manifests) > 80 or len(nested) > 40}


def first_heading(data):
    """First Markdown heading outside code and front matter, or the front matter title."""
    lines = data.decode("utf-8", "replace").removeprefix("\ufeff").splitlines()
    title, fence = "", None
    if lines and lines[0].strip() == "---" and "---" in (line.strip() for line in lines[1:]):
        end = next(index for index, line in enumerate(lines[1:], 1) if line.strip() == "---")
        title = next((line[6:].strip().strip("\"'") for line in lines[1:end] if line.startswith("title:")), "")
        lines = lines[end + 1:]
    for index, line in enumerate(lines):
        mark = re.match(r" {0,3}(```|~~~)", line)
        if mark and fence in (None, mark[1]):
            fence = None if fence else mark[1]
        elif not fence:
            heading = re.fullmatch(r" {0,3}#{1,6}[ \t]+(.*?)(?:[ \t]+#+)?[ \t]*", line)
            if heading and heading[1]:
                return heading[1]
            if line.strip() and index + 1 < len(lines) and re.fullmatch(r" {0,3}={2,}[ \t]*", lines[index + 1]):
                return line.strip()
    return title


def table_text(value):
    """Text found in the project, as one inert table cell."""
    value = re.sub(r"!?\[([^\]]*)\]\([^)]*\)", r"\1", value)
    value = " ".join("".join(c if c.isprintable() else " " for c in value).split())
    value = value if len(value) <= 120 else value[:117] + "..."
    return re.sub(r"([\\|\[\]])", r"\\\1", value).replace("<", "&lt;")


def list_documents(index, root, names):
    """Replace the marker line of the generated index with a table of the documentation the project already has."""
    documents = [name for name in names if name.lower().endswith((".md", ".markdown", ".mdx"))
                 and not any(part.startswith(".") for part in PurePosixPath(name).parts)
                 and PurePosixPath(name).name not in INSTRUCTIONS
                 and (root / name).is_file() and not (root / name).is_symlink()]
    table = b""
    if documents:
        rows = ["Found during setup, not checked against the code yet.", "", "| Existing document | First heading |", "| --- | --- |"]
        for name in documents[:40]:
            with (root / name).open("rb") as stream:
                heading = first_heading(stream.read(65536))
            link = quote(posixpath.relpath(name, "docs"), errors="surrogateescape")
            rows.append(f"| [{table_text(shown(name))}]({link}) | {table_text(heading)} |")
        if len(documents) > 40:
            rows += ["", f"{len(documents) - 40} more Markdown files are not listed here."]
        table = "\n".join(rows).encode()
    before, _, after = index.partition(DOCUMENTS_MARKER)
    return b"\n\n".join(filter(None, (before.rstrip(b"\n"), table, after.strip(b"\n")))) + b"\n"


def release_notes(root):
    """Pipelines that publish on merge make a harmless-looking pull request a release."""
    pipelines = sorted((root / ".github/workflows").glob("*.y*ml")) if (root / ".github/workflows").is_dir() else []
    pipelines.extend(root / name for name in ("bitbucket-pipelines.yml", ".gitlab-ci.yml") if (root / name).is_file())
    releasing = []
    for path in pipelines[:40]:
        if path.is_symlink():
            continue
        text = path.read_bytes()[:200000].lower()
        if any(word in text or word in path.name.lower().encode() for word in (b"deploy", b"release", b"publish")):
            releasing.append(path.relative_to(root).as_posix())
    if not releasing:
        return []
    return ["Release pipelines detected (" + ", ".join(releasing) + "): before proposing a PR, check what "
            "merging into the default branch triggers and ensure release archives exclude AGENTS.md, CLAUDE.md and .project/."]


def prepare(root, files, safe_path, project_owned, variants, found):
    """Preflight all collisions before the caller writes any bytes."""
    writes, entries, merged, preserved, conflicts = {}, {}, [], [], []
    notes = release_notes(root)
    review = ["Derive purpose, commands and dependencies from the actual project; run relevant checks.",
              "Check directory-specific instructions and resolve conflicting rules.",
              "In Codex trust the project and approve its hook in /hooks. A changed hook command needs approval again."]
    if safe_path(root, "AGENTS.override.md").is_file():
        files = {**files, "AGENTS.override.md": files["AGENTS.md"]}
    for name, incoming in files.items():
        path = safe_path(root, name)
        if name == "docs/INDEX.md" and name in variants:
            entries[name] = metadata(safe_path(root, variants[name]).read_bytes(), "project", name)
            preserved.append(variants[name])
            notes.append(f"{variants[name]} was kept as the documentation index. The project tools look for {name}: "
                         f"rename it with git mv {variants[name]} {name} if nothing depends on the current name.")
            continue
        if not path.exists():
            if name == ".gitignore":
                incoming = replace_block(b"", managed_body(name, incoming), name, append=True)
            writes[name] = incoming
            entries[name] = metadata(incoming, ownership(name, incoming, project_owned), name)
            continue
        if not path.is_file():
            conflicts.append(name)
            continue
        current = path.read_bytes()
        if name in INSTRUCTIONS or name == ".gitignore" or name.casefold() == "readme.md":
            if name == "CLAUDE.md" and len(current.split()) > 40:
                notes.append("CLAUDE.md already contains instructions that Codex does not read: propose moving "
                             "shared rules into AGENTS.md, keeping the import in CLAUDE.md.")
            if name == "CLAUDE.md" and any(line.strip() in (b"@AGENTS.md", b"@./AGENTS.md") for line in current.splitlines()):
                entries[name] = metadata(current, "project", name)
                preserved.append(name)
            else:
                writes[name] = replace_block(current, managed_body(name, incoming), name, append=True)
                entries[name] = metadata(writes[name], "block", name)
                merged.append(name)
        elif name in {".claude/settings.json", ".codex/hooks.json"}:
            writes[name] = merge_hooks(current, incoming, name)
            # User settings are never replaced by future template updates.
            entries[name] = metadata(writes[name], "project", name)
            merged.append(name)
        elif name in project_owned or name == ".env.example" or name.startswith(".github/") or name == "bitbucket-pipelines.yml":
            # config.json is reserved: silently adopting a foreign schema would break the runtime.
            if name == ".project/config.json":
                conflicts.append(name)
                continue
            entries[name] = metadata(current, "project", name)
            preserved.append(name)
            if name.endswith(("ci.yml", "bitbucket-pipelines.yml")):
                review.append("Existing CI preserved: integrate doctor/verify only after mapping its actual checks.")
        elif current == incoming:
            entries[name] = metadata(current, "template", name)
            preserved.append(name)
        else:
            conflicts.append(name)
    if (root / "openspec/config.yaml").is_file():
        review.append("Existing OpenSpec config preserved: " + (
            "compare it with .project/tooling/openspec-config.yaml and integrate relevant context and rules."
            if ".project/tooling/openspec-config.yaml" in files else
            "framework.py update DIRECTORY --openspec adds the version pinned by the standard, if the project wants it."))
    report = {"schema_version": 1, "status": "requires_project_review", "merged": merged,
              "preserved": preserved, "blocking_collisions": conflicts, **found,
              "review": list(dict.fromkeys(review + notes)), "notes": notes, "evidence": [],
              "application_commands_executed": [],
              "note": "No migration of code, backlog or remote services; the generator has not executed "
                      "application commands. After review, list the checks performed and their "
                      "results in evidence, then set status to reviewed."}
    return writes, entries, report
