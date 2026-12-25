#!/usr/bin/env python3
"""Session-scoped, read-only integration checks. Never install tools or perform login."""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import time
from urllib.parse import urlsplit
import uuid

ROOT = Path(__file__).resolve().parent.parent
TTL = 600
IDENTITY = {}
SERVICES = ("repository", "jira", "confluence")
ROUTES = ("connector", "browser", "cli", "api")
OUTCOMES = ("verified_read", "auth_required", "access_denied", "not_found_or_denied",
            "unavailable", "network_error", "unverified")


class Notice(ValueError):
    """A fixed message written in this file: safe to show because it never echoes input."""


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def emit(value):
    print(json.dumps(value, ensure_ascii=False, indent=2))


def local_path(relative):
    path = Path(relative)
    if path.is_absolute() or ".." in path.parts:
        raise Notice("Local path not allowed.")
    current = ROOT
    for part in path.parts:
        current /= part
        if current.is_symlink():
            raise Notice("Local symbolic-link path not allowed.")
    return current


def save(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix=".preflight-", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
            json.dump(value, f, ensure_ascii=False, indent=2)
            f.write("\n")
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def session_path(session):
    if not re.fullmatch(r"[A-Za-z0-9_.:-]{1,200}", session):
        raise Notice("Invalid session ID.")
    key = hashlib.sha256(session.encode()).hexdigest()[:24]
    return local_path(f".project/local/preflight/{key}.json")


def configuration():
    value = json.loads(local_path(".project/config.json").read_text(encoding="utf-8"))
    if value.get("schema_version") != 2:
        raise Notice("Unsupported project configuration.")
    return value


def clean_url(value):
    if not value:
        return ""
    parsed = urlsplit(value)
    if (parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password
            or parsed.query or parsed.fragment or parsed.port not in (None, 443)):
        raise Notice("Use HTTPS URLs without credentials, queries, fragments or custom ports.")
    return value.rstrip("/")


def targets(value):
    links = value.get("integrations", {})
    return {
        "repository": {"provider": value["provider"], "url": clean_url(links.get("repository_url", ""))},
        "jira": {"url": clean_url(links.get("jira_url", "")), "key": links.get("jira_project_key", "")},
        "confluence": {"url": clean_url(links.get("confluence_url", "")), "key": links.get("confluence_space_key", "")},
    }


def configured(service, target):
    return bool(target["url"] and (service == "repository" or target["key"]))


def components(value):
    """Application repositories of a workspace: each one is a destination of its own."""
    if value.get("kind") != "workspace":
        return {}
    return {entry["name"]: {"provider": entry.get("provider", value["provider"]), "url": clean_url(entry.get("url", ""))}
            for entry in value.get("repositories", []) if isinstance(entry, dict) and entry.get("name")}


def scope_hash(value):
    scope = {"targets": targets(value), "tracker": value["tracker"], "repositories": components(value)}
    return hashlib.sha256(json.dumps(scope, sort_keys=True).encode()).hexdigest()


def run(argv):
    try:
        result = subprocess.run(argv, cwd=ROOT, capture_output=True, text=True, errors="replace",
                                timeout=8, env={**os.environ, "GH_PROMPT_DISABLED": "1", "GIT_TERMINAL_PROMPT": "0"})
        return result.returncode, result.stdout, result.stderr
    except subprocess.TimeoutExpired:
        return 124, "", "network timeout"
    except OSError:
        return 127, "", "tool unavailable"


def failure(code, text):
    text = text.lower()
    if re.search(r"\b401\b|not logged|authentication required|gh auth login|bad credentials", text):
        return "auth_required"
    if re.search(r"\b404\b", text):
        return "not_found_or_denied"
    if re.search(r"rate limit|\b429\b", text):
        return "unverified"
    if re.search(r"\b403\b|forbidden", text):
        return "access_denied"
    if code == 124 or re.search(r"connect|resolve|timeout|network|tls|certificate", text):
        return "network_error"
    return "unverified"


def read_access(status):
    """Only a successful read or an explicit denial settles the access question."""
    return {"verified_read": True, "access_denied": False}.get(status)


def github_probe(target):
    """CLI fallback only for github.com; other hosts are delegated to the client."""
    parsed = urlsplit(target["url"])
    path = parsed.path.removesuffix(".git").strip("/")
    if parsed.hostname != "github.com" or not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", path):
        return None
    if not shutil.which("gh"):
        return None

    def problem(status, identity=None):
        return {"status": status, "source": "gh_api", "identity": identity,
                "read_access": read_access(status), "write_access": "unverified"}

    # One identity call per run, however many repositories are probed.
    if "error" in IDENTITY:
        return IDENTITY["error"].copy()
    identity = IDENTITY.get("login")
    if identity is None:
        code, output, error = run(["gh", "api", "--hostname", "github.com", "user", "--jq", ".login"])
        identity = output.strip()
        if code or not re.fullmatch(r"[A-Za-z0-9_\[\]-]{1,100}", identity):
            reason = failure(code, output + error) if code else "unverified"
            status = reason if reason in ("auth_required", "network_error") else "unverified"
            IDENTITY["error"] = {**problem(status), "identity_status": reason}
            return IDENTITY["error"].copy()
    IDENTITY["login"] = identity
    code, output, error = run(["gh", "api", "--hostname", "github.com", "repos/" + path,
                               "--jq", '{name: .full_name, permissions: .permissions}'])
    if code:
        return problem(failure(code, output + error), identity)
    try:
        repository = json.loads(output)
        if not isinstance(repository["name"], str) or repository["name"].lower() != path.lower():
            raise ValueError("Unexpected repository")
        permissions = repository.get("permissions") or {}
        if not isinstance(permissions, dict):
            raise ValueError("Unexpected permissions")
    except (ValueError, KeyError, TypeError):
        return problem("unverified", identity)
    return {"status": "verified_read", "source": "gh_api", "identity": identity,
            "read_access": True, "write_access": "reported_allowed" if permissions.get("push") is True else "unverified",
            "evidence": "GET /user + GET /repos/" + path,
            "note": "A push role does not prove token scopes or branch rules; no write performed."}


def missing_programs(value, root):
    """Programs of the configured checks that verify could not start, looked up in the checkout it runs them in."""
    missing = set()
    components = [(entry, root / "repos" / str(entry.get("name"))) for entry in value.get("repositories", [])
                  if isinstance(entry, dict)]
    for entry, checkout in [(value, root), *components]:
        for command in entry.get("commands", []):
            name = command[0] if isinstance(command, list) and command else ""
            local = bool(os.path.dirname(name))  # ./gradlew exists only inside its own checkout.
            if name and (not local or checkout.is_dir()) and not shutil.which(str(checkout / name) if local else name):
                missing.add(name)
    return sorted(missing)


def tool_inventory(value):
    tools, dependencies = {}, local_path(".project/dependencies.json")
    openspec = dependencies.is_file()  # An optional tool, and the only reason to look for Node.
    for name in ("git", *(("node", "npm") if openspec else ()), "gh", "codex", "claude"):
        available = bool(shutil.which(name))
        item = {"available": available}
        if available and name in ("git", "node"):
            code, out, _ = run([name, "--version"])
            item["version"] = out.strip()[:100] if not code else "unverified"
        tools[name] = item
    if openspec:
        match = re.search(r"v?(\d+)\.(\d+)\.(\d+)", tools["node"].get("version", ""))
        tools["node"]["meets_openspec_minimum"] = bool(match and tuple(map(int, match.groups())) >= (22, 12, 0))
        tools["openspec_local"] = {"available": local_path(
            ".project/local/openspec/node_modules/@fission-ai/openspec/bin/openspec.js").is_file()}
        expected = json.loads(dependencies.read_text(encoding="utf-8"))["openspec"].get("skills", ["openspec-propose"])
        tools["openspec_workflows"] = {
            client: {"missing": [skill for skill in expected if not (ROOT / folder / skill / "SKILL.md").is_file()]}
            for client, folder in {"codex": ".agents/skills", "claude": ".claude/skills"}.items()}
    # A missing program is known now, not when verify fails.
    tools["verification_programs"] = {"missing": missing_programs(value, ROOT)}
    tools["note"] = "Availability on this terminal's PATH: a desktop app may be in use without its CLI."
    return tools


def load_current(session, value):
    path = session_path(session)
    if not path.is_file():
        return None
    report = json.loads(path.read_text(encoding="utf-8"))
    if report.get("session") != session or report.get("scope") != scope_hash(value):
        return None
    return report


def prune(directory):
    """Evidence expires within minutes: drop the reports left behind by chats older than a day."""
    try:
        for path in directory.glob("*.json"):
            if (re.fullmatch(r"[0-9a-f]{24}\.json", path.name) and not path.is_symlink()
                    and path.stat().st_mtime < time.time() - 86400):
                path.unlink()
    except OSError:
        pass


def fresh(item):
    try:
        age = (datetime.now(timezone.utc) - datetime.fromisoformat(item["checked_at"])).total_seconds()
        return 0 <= age <= TTL
    except (ValueError, KeyError, TypeError):
        return False


def local_result(target, configured_target=True):
    return {"target": target, "status": "agent_check_required" if configured_target else "not_configured",
            "source": "local_configuration", "read_access": None, "write_access": "unverified"}


def update_readiness(report):
    """Apply the same freshness and route rules after checks and individual attestations."""
    items = dict(report["services"])
    items.update(("repository:" + name, item) for name, item in report.get("repositories", {}).items())
    required = report["required"] + ["repository:" + name for name in report.get("required_repositories", [])]
    via = report.get("required_via")
    for item in items.values():
        # A long run or a later 'record' can leave another target's evidence expired.
        if item["source"] != "local_configuration" and not fresh(item):
            reset = local_result(item["target"])
            item.clear()
            item.update(reset)
        item["read_access"] = read_access(item["status"])
    blocked, pending = [], []
    for name in required or items:
        item = items[name]
        wrong_route = via and item.get("via") != via
        if required and (wrong_route or item["read_access"] is not True):
            blocked.append(name)
        if item["status"] == "agent_check_required" or (wrong_route and item["status"] != "not_configured"):
            pending.append(name)
    report.update(blocked=blocked, ready_for_requested_reads=not blocked, agent_checks=pending)


def excerpt(report, services, repositories):
    """Print what this call was about. The saved report stays complete; printing all of it again costs context."""
    keys = ("schema_version", "session", "at", "required", "required_repositories", "required_via", "blocked",
            "ready_for_requested_reads", "agent_checks", "guide", "ttl_seconds")
    return {**{key: report[key] for key in keys if key in report},
            "services": {name: report["services"][name] for name in services},
            "repositories": {name: report["repositories"][name] for name in repositories},
            "complete_report": session_path(report["session"]).relative_to(ROOT).as_posix()}


def check(args):
    value = configuration()
    repositories = components(value)
    services = list(dict.fromkeys(args.require))
    names = list(dict.fromkeys(args.require_repo))
    if any(name not in repositories for name in names):
        raise Notice("--require-repo needs a registered workspace repository name.")
    scoped = bool(services or names)
    if args.via and not scoped:
        raise Notice("--via needs a target selected with --require or --require-repo.")
    session = args.session or os.environ.get("CODEX_THREAD_ID") or str(uuid.uuid4())
    old = load_current(session, value) or {}
    IDENTITY.clear()

    def inspect(section, name, target, selected):
        service = "repository" if section == "repositories" else name
        if not configured(service, target):
            return local_result(target, False)
        selected = selected or not scoped
        live = selected and args.live and target.get("provider") == "github" and args.via in (None, "cli")
        previous = old.get(section, {}).get(name)
        if previous and fresh(previous) and not (selected and args.refresh):
            if not live or (previous["source"] == "agent_readonly_probe"
                            and (args.via is None or previous.get("via") == args.via)):
                return previous
        item = local_result(target)
        if live:
            result = github_probe(target)
            if result:
                item.update(result, via="cli", checked_at=now())
        return item

    report = {"schema_version": 1, "session": session, "scope": scope_hash(value), "at": now(),
              "tools": tool_inventory(value),
              "services": {k: inspect("services", k, t, k in services) for k, t in targets(value).items()},
              "repositories": {k: inspect("repositories", k, t, k in names) for k, t in repositories.items()},
              "required": services, "required_repositories": names, "required_via": args.via,
              "guide": ".project/INTEGRATIONS.md", "ttl_seconds": TTL,
              "note": "No remote writes, installations or login. Test MCP/plugins in the current client."}
    update_readiness(report)
    save(session_path(session), report)
    prune(session_path(session).parent)
    emit(excerpt(report, services, names) if scoped else report)
    return 2 if report["blocked"] else 0


def record(args):
    value = configuration()
    report = load_current(args.session, value)
    if report is None:
        raise Notice("Preflight missing or targets changed: run check for this session.")
    if args.repo:
        # A workspace repository is recorded with --service repository --repo NAME.
        target = components(value).get(args.repo) if args.service == "repository" else None
        if not target or not target["url"]:
            raise Notice("Repository not registered in the workspace or missing its URL.")
    else:
        target = targets(value)[args.service]
        if not configured(args.service, target):
            raise Notice("Target not configured; link the actual resource first.")
    try:
        supplied = json.loads(args.target)
    except ValueError:
        supplied = None
    if supplied != target:
        raise Notice("The read does not match the configured target.")
    if args.status == "verified_read" and not (args.identity and args.tool and args.evidence):
        raise Notice("A verified read requires identity, tool and evidence of the actual read.")
    for field in (args.identity, args.tool, args.evidence):
        if field and (len(field) > 500 or any(ord(c) < 32 for c in field)
                      or re.search(r"(?i)bearer\s|authorization:|gh[pousr]_[A-Za-z0-9]+|://[^ /]+@", field)):
            raise Notice("Record only short references without credentials or raw output.")
    section = report.setdefault("repositories", {}) if args.repo else report["services"]
    section[args.repo or args.service] = {
        "target": target, "status": args.status, "source": "agent_readonly_probe", "checked_at": now(),
        "identity": args.identity, "tool": args.tool, "via": args.via, "evidence": args.evidence,
        "read_access": read_access(args.status), "write_access": "unverified",
        "note": "Agent attestation based on reads in the client; the Python process cannot see MCP tools."}
    update_readiness(report)
    save(session_path(args.session), report)
    emit(excerpt(report, [] if args.repo else [args.service], [args.repo] if args.repo else []))
    return 0


def session_context():
    """Run the local inventory for this session and describe the project it starts in."""
    global ROOT
    try:
        payload = json.load(sys.stdin)
        cwd = Path(payload.get("cwd", str(ROOT))).resolve()
    except (ValueError, TypeError, AttributeError):
        raise Notice("The client sent no readable session data.") from None
    # Git exports these to the commands it starts, and they would redirect every later Git call to one repository.
    for name in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_COMMON_DIR", "GIT_PREFIX"):
        os.environ.pop(name, None)
    # Claude can run a shared hook from the main checkout while cwd is a worktree.
    # Check that active worktree, not the checkout containing the hook script.
    active = next((p for p in [cwd, *cwd.parents] if (p / ".project/config.json").is_file()
                   and (p / ".project/template-state.json").is_file()), None)
    if active is None:
        raise Notice("No initialized project in the active directory.")
    ROOT = active
    import project
    project.ROOT = active
    value = project.config()  # First: its messages name the setting to correct.
    session = payload.get("session_id") or str(uuid.uuid4())
    # Hook output must remain compact; run checks without exposing raw command output.
    import contextlib
    import io
    with contextlib.redirect_stdout(io.StringIO()):
        # Startup only inventories local tools. The task determines which reads to request.
        check(argparse.Namespace(session=session, require=[], require_repo=[], via=None, live=False, refresh=False))
    missing = load_current(session, configuration())["tools"]["verification_programs"]["missing"]
    return project.brief(value, session, missing)


def hook(args):
    """Always a valid response: when a hook fails, clients hide the reason from the agent that could act on it."""
    response = {}
    try:
        context = session_context()
    except Exception as error:
        # Only messages written by this project, and never an address or a path outside it.
        reason = str(error) if type(error) in (Notice, ValueError) else f"Unexpected {type(error).__name__}."
        if re.search(r"://|(?:^|[\s'\"(=])(?:/|~|[A-Za-z]:[\\/])", reason) or len(reason) > 300 or not reason.isprintable():
            reason = f"Unexpected {type(error).__name__}."
        context = (f"Project Framework: the project brief is unavailable. {reason} "
                   "Run python3 scripts/project.py doctor before relying on the recorded state.")
        if args.client == "claude":  # Documented there as the field shown to the user.
            response["systemMessage"] = context
    emit({**response, "hookSpecificOutput": {"hookEventName": "SessionStart", "additionalContext": context}})
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    checks = sub.add_parser("check")
    checks.add_argument("--session")
    checks.add_argument("--live", action="store_true", help="Allow GitHub CLI reads for selected targets (all if omitted).")
    checks.add_argument("--refresh", action="store_true", help="Discard evidence for selected targets (all if omitted).")
    checks.add_argument("--require", action="append", choices=SERVICES, default=[])
    checks.add_argument("--require-repo", metavar="NAME", action="append", default=[],
                        help="Require read access to a registered workspace component. Repeat for more components.")
    checks.add_argument("--via", choices=ROUTES, help="Require read evidence through this route for selected targets.")
    evidence = sub.add_parser("record")
    evidence.add_argument("--session", required=True)
    evidence.add_argument("--service", choices=SERVICES, required=True)
    evidence.add_argument("--status", choices=OUTCOMES, required=True)
    evidence.add_argument("--target", required=True, help="Exact target JSON object from the report.")
    evidence.add_argument("--repo", help="With --service repository: a workspace repository name.")
    evidence.add_argument("--identity")
    evidence.add_argument("--tool")
    evidence.add_argument("--via", choices=ROUTES, help="How this read was performed.")
    evidence.add_argument("--evidence")
    start = sub.add_parser("hook")
    start.add_argument("--client", choices=("codex", "claude"), required=True)
    args = parser.parse_args(argv)
    return globals()[args.action](args)


def entry(argv=None):
    """Command-line entry shared with project.py, so both paths report errors the same way."""
    try:
        return main(argv)
    except Notice as error:
        emit({"status": "error", "error": "Notice", "message": str(error)})
    except (ValueError, OSError, KeyError, TypeError) as error:
        # Avoid echoing exception contents: malformed config may contain credentials.
        emit({"status": "error", "error": type(error).__name__,
              "message": "Preflight incomplete: check configuration, arguments and local paths."})
    return 2


if __name__ == "__main__":
    # Clients exchange UTF-8 with hooks whatever the console encoding is.
    sys.stdin.reconfigure(encoding="utf-8", errors="replace")
    for output in (sys.stdout, sys.stderr):
        output.reconfigure(encoding="utf-8", errors="backslashreplace")
    sys.exit(entry())
