"""Read-only Git history: work on other branches, change tracking and the project report (Python >=3.10)."""
from __future__ import annotations

from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import subprocess
from urllib.parse import quote

CONFIG = ".project/config.json"
MARKER = "scripts/project_history.py"  # The commit that brings this file in is where tracking starts.
TASKS = "docs/tasks"
PIPELINES = {"github": ".github/workflows/ci.yml", "bitbucket": "bitbucket-pipelines.yml", "gitlab": ".gitlab-ci.yml"}
LISTED = 50
NOT_COVERED = "Uncommitted or unpushed work and changes made directly in external tools are outside this check."
FULL_HISTORY = ("Get the full history: `git fetch --unshallow`, or in CI `fetch-depth: 0` (GitHub checkout), "
                "`GIT_DEPTH: 0` (GitLab), `clone: depth: full` (Bitbucket).")

TASK_FILE = re.compile(r"([A-Za-z0-9][A-Za-z0-9_-]{0,79})\.json")
TASK_LINE = re.compile(r"^[ \t]*(?:[*-][ \t]+)?Task:[ \t]*(.*?)[ \t]*$", re.I | re.M)
NO_TASK = re.compile(r"^[ \t]*(?:[*-][ \t]+)?Task:[ \t]*none(?![\w-])(.*)$", re.I | re.M)
# These wordings name a pull request on any host. A bare "(#12)" does so only on GitHub, at the end of a subject.
PULL = re.compile(r"^[ \t]*(?:[*-][ \t]+)?Merge pull request #(\d+)\b|\(pull request #(\d+)\)[ \t]*$"
                  r"|^[ \t]*See merge request [^\s!]*!(\d+)\b", re.M)
SQUASHED = re.compile(r"\(#(\d+)\)\s*$")
ISSUE = re.compile(r"(?<![\w/&-])#([1-9]\d{0,4})(?!\w|\]\()")  # Longer numbers are more often colors than issues.
UNSAFE = re.compile(r"[\x00-\x1f\x7f-\x9f\u2028\u2029\u202a-\u202e\u2066-\u2069\ud800-\udfff]+")


class Unavailable(Exception):
    """Git cannot answer. The message says what to do."""


def git(root, *argv, data=None):
    """Output of one command, or None when it fails. Never refreshes the index or downloads missing objects."""
    try:
        result = subprocess.run(
            ["git", "--no-optional-locks", "-c", "core.fsmonitor=false", "-c", "log.showSignature=false",
             "-C", str(root), *argv], capture_output=True, input=data,
            env={**os.environ, "GIT_NO_LAZY_FETCH": "1", "GIT_ALLOW_PROTOCOL": ""})
    except OSError:
        raise Unavailable("Git is not installed or not in PATH.") from None
    return result.stdout if result.returncode == 0 else None


def read(root, *argv, data=None):
    output = git(root, *argv, data=data)
    if output is None:
        raise Unavailable(f"Git could not read the history (`git {argv[0]}` failed). Run `git status` and `git fsck` here.")
    return output.decode("utf-8", "replace")


def repository(root):
    """Shared Git directory, and the commits where a shallow clone cuts the history."""
    raw = git(root, "rev-parse", "--show-toplevel", "--git-common-dir", "--git-path", "shallow")
    if raw is None:
        raise Unavailable("Git cannot open this folder: it is not a repository, or Git does not trust its owner. "
                          "`git status` here shows the reason.")
    top, common, shallow = os.fsdecode(raw).rstrip("\n").split("\n")
    if not os.path.samefile(top, root):
        raise Unavailable("This folder is not the root of its Git repository, so its history cannot be told apart.")
    shallow = root / shallow
    return root / common, set(shallow.read_text().split()) if shallow.is_file() else set()


def commit_id(root, name):
    raw = git(root, "rev-parse", "--verify", "--quiet", "--end-of-options", name + "^{commit}")
    return raw.decode().strip() if raw else None


def objects(root, names):
    """Read any number of objects with one process: {name: (id, type, content)}. Missing ones are left out."""
    names = list(dict.fromkeys(names))
    raw = git(root, "cat-file", "--batch", data="".join(name + "\n" for name in names).encode()) if names else b""
    if raw is None:
        raise Unavailable("Git could not read the stored files. Run `git fsck` here.")
    found, position = {}, 0
    for name in names:
        end = raw.index(b"\n", position)
        header, position = raw[position:end].split(b" "), end + 1
        if len(header) == 3:
            size = int(header[2])
            found[name] = header[0].decode(), header[1], raw[position:position + size]
            position += size + 1
    return found


def recorded(root, commit):
    """Task records in one commit: {ID: blob}."""
    name = f"{commit}:{TASKS}"
    return task_files(*objects(root, [name]).get(name, ("", b"", b"")))


def task_files(oid, kind, tree):
    """Task records in a raw Git tree: {ID: blob}. Links and folders are not records."""
    found, position, width = {}, 0, len(oid) // 2
    while kind == b"tree" and position < len(tree):
        end = tree.index(b"\0", position)
        mode, name = tree[position:end].split(b" ", 1)
        position = end + 1 + width
        match = TASK_FILE.fullmatch(name.decode("utf-8", "replace"))
        if match and mode.startswith(b"100"):
            found[match[1]] = tree[end + 1:position].hex()
    return found


def clean(text, limit=120):
    """Text written by others, safe on one line."""
    text = " ".join(UNSAFE.sub(" ", str(text)).split())
    return text if len(text) <= limit else text[:limit - 1].rstrip() + "…"


def mention(task):
    return re.compile(rf"(?<![A-Za-z0-9]){re.escape(task)}(?![A-Za-z0-9])", re.I)


def parsed(raw):
    try:
        value = json.loads(raw)
    except (ValueError, RecursionError):
        return None
    return value if isinstance(value, dict) else None


def checkpoint(raw):
    """A task record as anyone may have written it, with its time. None when it cannot be used."""
    item = parsed(raw) or {}
    if any(not isinstance(item.get(key), str) or not item[key].strip()
           for key in ("id", "summary", "owner", "status", "updated_at")):
        return None
    try:
        when = datetime.fromisoformat(item["updated_at"].replace("Z", "+00:00"))
    except ValueError:
        return None
    return item, when if when.tzinfo else when.replace(tzinfo=timezone.utc)


def merged_reviews(root, branch):
    """Records that say `review` on the default branch, {ID: time}: that work was merged and nobody closed it."""
    tip = branch and (commit_id(root, f"refs/remotes/origin/{branch}") or commit_id(root, f"refs/heads/{branch}"))
    files = recorded(root, tip) if tip else {}
    stored = objects(root, files.values())
    records = {task: checkpoint(stored[blob][2]) for task, blob in files.items() if blob in stored}
    return {task: record[1] for task, record in records.items() if record and record[0]["status"] == "review"}


def partial_view(root, refs):
    """What to say when this copy knows one branch of its remote at most, and the command that fetches the others."""
    raw = git(root, "config", "--null", "--get-regexp", r"^remote\..*\.(url|fetch)$") or b""
    settings = [entry.partition("\n")[::2] for entry in raw.decode("utf-8", "replace").split("\0")]
    known = {ref.split("/", 3)[-1] for ref in refs if ref.startswith("refs/remotes/")}
    if not raw or len(known) > 1:
        return {}
    local = {ref.split("/", 2)[-1] for ref in refs if ref.startswith("refs/heads/")} - known
    subject = (f"Only the branch {clean(*known)}{' of the remote' if local else ''}" if known else "No branch of the remote")
    narrow = "remote.origin.url" in dict(settings) and not any(
        key == "remote.origin.fetch" and text.lstrip("+").startswith("refs/heads/*:") for key, text in settings)
    return {"partial_view": subject + " is known in this copy: tasks open on other branches would not appear here.",
            "fetch_command": 'git fetch origin "+refs/heads/*:refs/remotes/origin/*"' if narrow else None}


def tasks_elsewhere(root, limit=10, max_refs=None, default_branch="", only=None, canonical=str):
    """Open tasks whose newest record is on another known branch, and what that says about the records here. No fetch.
    `only` limits the search to one task and reports it as finished also when this checkout has no record of it."""
    root = Path(root)
    result = {"tasks": [], "omitted": 0, "finished_elsewhere": [], "landed_here": [], "refs_checked": 0, "refs_total": 0,
              "fetched_at": None, "partial_view": None, "fetch_command": None, "unreadable": 0, "error": None}

    # Version 1.x used the spelling supplied by the caller. Compare tracker IDs but read the exact paths.
    local = {canonical(path.stem): path for path in (root / TASKS).glob("*.json")
             if TASK_FILE.fullmatch(path.name) and not path.is_symlink() and path.is_file()}
    if only:
        only = canonical(only)

    def here(key):
        return checkpoint(local[key].read_bytes()) if key in local else None

    try:
        common, _ = repository(root)
        # Every worktree has its own FETCH_HEAD but updates the same branches. A failed fetch leaves it empty.
        fetched = [path.stat() for path in (common / "FETCH_HEAD", *common.glob("worktrees/*/FETCH_HEAD")) if path.is_file()]
        if times := [item.st_mtime for item in fetched if item.st_size]:
            result["fetched_at"] = datetime.fromtimestamp(max(times), timezone.utc).isoformat(timespec="seconds")
        raw = read(root, "for-each-ref", "--sort=-committerdate",
                   "--format=%(refname)%09%(objectname)%09%(committerdate:iso-strict)%09%(symref)",
                   "refs/heads", "refs/remotes")
        rows = [line.split("\t") for line in raw.split("\n") if line]
        aliases = [row for row in rows if row[0].startswith("refs/remotes/") and row[0].endswith("/HEAD")]
        defaults = {row[3] for row in aliases} | {f"refs/remotes/origin/{default_branch}", f"refs/heads/{default_branch}"}
        refs = [row for row in rows if row not in aliases]
        result.update(partial_view(root, [row[0] for row in refs]))
        result["refs_total"] = len(refs)
        if max_refs is not None and not only:
            refs = refs[:max_refs]
        result["refs_checked"] = len(refs)
        current = commit_id(root, "HEAD")  # The checkout itself is read from its files, not from its commit.
        others = {row[1] for row in refs} - {current}
        trees = objects(root, [commit + part for commit in others for part in (":" + TASKS, "^{tree}")])
        parsed_trees, holders = {}, {}
        for row in refs:
            tree = trees.get(f"{row[1]}:{TASKS}", ("", b"", b""))
            if tree[0] not in parsed_trees:
                parsed_trees[tree[0]] = task_files(*tree)
            for task, blob in parsed_trees[tree[0]].items():
                if only is None or only == canonical(task):
                    holders.setdefault((task, blob), []).append(row)
        blobs = objects(root, [blob for _, blob in holders])
        # A folder that does not exist and one that was not downloaded read the same: the tree above it tells them apart.
        if any(commit + "^{tree}" not in trees for commit in others) or any(blob not in blobs for _, blob in holders):
            result.update(partial_view="This is a partial clone: task records on other branches were not all downloaded.",
                          fetch_command="git fetch --refetch --no-filter origin")
        newest, unreadable = {}, set()
        for task, blob in holders:
            record = checkpoint(blobs[blob][2]) if blob in blobs else None
            if not record:
                unreadable.add(blob)
                continue
            rank = record[1], record[0]["status"] == "done"
            key = canonical(task)
            if key not in newest or rank > newest[key][0]:
                newest[key] = rank, record[0], holders[task, blob], task
        result["unreadable"] = len(unreadable)
        merged = {canonical(task): when for task, when in merged_reviews(root, default_branch).items()}
        for key, when in merged.items():
            own = here(key)
            if own and own[1] == when and own[0]["status"] == "review" and (key not in newest or newest[key][0][0] <= when):
                result["landed_here"].append(local[key].stem)
        found, waiting = [], []
        for key, ((when, done), item, places, stored) in sorted(newest.items(), key=lambda entry: entry[1][0], reverse=True):
            own = here(key)
            open_here = own[0]["status"] != "done" if own else only
            if own and own[1] >= when or done and not open_here:
                continue
            task = local[key].stem if key in local else stored
            # Later branches also contain this record: prefer the task's own branch, then the default one.
            # Finished work is looked up on the default branch first.
            name = mention(task)
            tips = [row[1] for row in places]
            ref, tip, date, _ = min(places, key=lambda row: (
                done or not name.search(row[0]), row[0] not in defaults, tips.index(row[1]), row[0].startswith("refs/heads/")))
            place = {"branch": ref.split("/", 2)[2], "commit": tip[:12]}
            if stored != task:
                place["checkpoint_id"] = stored
            if done:
                result["finished_elsewhere"].append({"id": task, **place, "updated_at": clean(item["updated_at"])})
                continue
            closing = {"landed": True} if item["status"] == "review" and merged.get(key) == when else {}
            # Hiding a newer record would make the local copy look current and count the task twice.
            if not closing and len(found) >= limit and not (own and open_here):
                result["omitted"] += 1
                continue
            for key in ("blockers", "rejected"):  # A record written by hand may hold one text instead of a list.
                item[key] = [item[key]] if isinstance(item.get(key), str) else item.get(key)
            lists = {key: [clean(text, 400) for text in item[key] if isinstance(text, str) and text.strip()]
                     if isinstance(item.get(key), list) else [] for key in ("blockers", "rejected")}
            (waiting if closing else found).append({
                "id": task, "summary": clean(item["summary"], 400), "owner": clean(item["owner"]),
                "status": clean(item["status"]), "next_action": clean(item.get("next_action") or "", 400),
                **lists, "updated_at": clean(item["updated_at"]), **place, "committed_at": date, **closing})
        # Merged work that nobody closed must not push open tasks out of the list.
        result["tasks"] = found + waiting
    except Unavailable as error:
        result["error"] = str(error)
    return result


def unpublished(root, limit=10):
    """Local branches and detached checkouts with commits that no remote-tracking branch has. `gone` names the branches
    that were deleted on the remote, usually after a squash merge."""
    root = Path(root)
    result = {"remote": False, "branches": [], "omitted": 0, "stashes": 0}
    try:
        repository(root)
        result["stashes"] = len((git(root, "rev-list", "-g", "refs/stash", "--") or b"").split())
        result["remote"] = bool(read(root, "remote").strip())
        if result["remote"]:
            checkouts = read(root, "worktree", "list", "--porcelain")
            detached = dict.fromkeys(re.findall(r"^HEAD (\w+)\ndetached$", checkouts, re.M))
            raw = read(root, "rev-list", "--parents", "--branches", *detached, "--not", "--remotes")
            graph = {commit: parents for commit, *parents in (line.split() for line in raw.splitlines())}
            raw = read(root, "for-each-ref", "--sort=-committerdate", "--format=%(refname) %(objectname) %(upstream)",
                       "refs/heads", "refs/remotes")
            refs = {name: rest for name, *rest in (line.split(" ") for line in raw.split("\n") if line)}

            def only_here(*tips):
                seen, stack = set(), list(tips)
                while stack:
                    commit = stack.pop()
                    if commit in graph and commit not in seen:
                        seen.add(commit)
                        stack += graph[commit]
                return seen

            branches, gone = [], []
            for ref, (tip, upstream) in refs.items():
                name = ref.removeprefix("refs/heads/")
                if name == ref or tip not in graph:
                    continue
                # Only its own copy counts, not the branch it started from. Work may go on in a branch that is checked out.
                deleted = upstream.split("/", 3)[-1] == name and upstream not in refs and f"\nbranch {ref}\n" not in checkouts
                (gone if deleted else branches).append((name, tip))
            on_branches = only_here(*(tip for _, tip in branches + gone))
            ahead = [("(no branch) " + tip[:12], tip, on_branches) for tip in detached if tip in graph and tip not in on_branches]
            ahead += [(name, tip, set()) for name, tip in branches]
            result["branches"] = [{"branch": name, "commits": len(only_here(tip) - known)} for name, tip, known in ahead[:limit]]
            result["omitted"] = len(ahead) - len(result["branches"])
            if gone:
                result["gone"] = [name for name, _ in gone]
    except Unavailable as error:
        result["error"] = str(error)
    return result


def issue(message):
    """`#12` in a message, unless it is a pull request, also in a title listed by a squash or quoted by a revert."""
    for position, line in enumerate(message.split("\n")):
        if not position or re.match(r"[ \t]*[*-][ \t]", line):
            line = re.sub(r"(?:\(#\d+\)[\"\s]*)+$", "", line)
        if match := ISSUE.search(re.sub(r"\b(?:pull request|PR)[ \t]+#\d+", "", line, flags=re.I)):
            return "GH-" + match[1]
    return None


def section(value, key, kind=dict):
    # The base revision of a proposal is read as it is, without the checks of project.py.
    item = value.get(key)
    return item if isinstance(item, kind) else kind()


class Rules:
    """What counts as a reason in this project, and where it can be opened."""

    def __init__(self, value):
        links, tracking = section(value, "integrations"), section(value, "tracking")
        self.provider = section(value, "provider", str)
        self.issues = value.get("tracker") == "github"
        self.main = section(value, "default_branch", str) or "main"
        self.repository = section(links, "repository_url", str).rstrip("/").removesuffix(".git")
        self.mode = "required" if tracking.get("mode") == "required" else "report"
        self.accept_pull_requests = tracking.get("accept_pull_requests") is not False
        self.since = section(tracking, "since", str)
        self.explained = [(entry["commit"].lower(), entry["reason"]) for entry in section(tracking, "explained", list)
                          if isinstance(entry, dict) and isinstance(entry.get("reason"), str) and entry["reason"].strip()
                          and re.fullmatch(r"[0-9a-fA-F]{7,64}", str(entry.get("commit")))]
        self.sites = {}
        for key, url in [(links.get("jira_project_key"), links.get("jira_url")),
                         *((link.get("project_key"), link.get("url")) for link in section(value, "map_links", list)
                           if isinstance(link, dict))]:
            if isinstance(key, str) and re.fullmatch(r"[A-Z][A-Z0-9_]{1,19}", key):
                url = url if isinstance(url, str) else ""
                cloud = re.match(r"https://[^/]+\.atlassian\.net(?=/|$)", url)
                site = cloud[0] if cloud else re.split(r"/(?:browse|projects|secure|issues)(?:/|$)", url)[0].rstrip("/")
                self.sites.setdefault(key, site)
        self.keyless = value.get("tracker") == "jira" and not self.sites
        # Only configured keys: UTF-8, SHA-256 or CVE numbers are not tasks.
        numbered = "(?:" + "|".join([*self.sites, "GH"]) + r")-[1-9]\d*"
        self.key = re.compile(rf"(?<![A-Za-z0-9])(?:{numbered}|LOCAL-[A-Za-z0-9][A-Za-z0-9_-]*)(?![A-Za-z0-9])")
        self.branch_key = re.compile(rf"(?<![A-Za-z0-9]){numbered}(?![A-Za-z0-9])", re.I)
        main = re.escape(self.main)  # As written by Git, by Bitbucket ("Merged ... into") and by hand.
        self.pull_subject = re.compile(
            rf"Merge (?:branch '|remote-tracking branch '[^/']+/){main}'(?: of | into |$)|Merged {main} into "
            rf"|Merge (?:origin/)?{main}(?= into |$)", re.M)
        own = re.escape("/".join(self.repository.split("/")[3:]))
        self.other_repository = re.compile(r"Merge (?:tag '|remote-tracking branch '(?!origin/)"
                                           + (rf"|branch '[^']+' of (?!\S*[/:]{own}(?:\s|$))" if own else "") + ")", re.I)

    def synced(self, commit):
        """Another repository, such as the upstream of a fork, merged with a reason: one change that covers all it brings."""
        return bool(self.other_repository.match(commit["message"])) and bool(
            stated_reasons([commit["message"]])[0]  # Not a task: its ID is often only in the name of the branch.
            or any(commit["commit"].startswith(prefix) for prefix, _ in self.explained))

    def pulled(self, commit):
        """The main branch merged into something else: by `git pull` into an older copy of it, or into a feature branch. What
        had landed before is the second parent. A request from the main branch of a fork reads the same, but has a number."""
        return (len(commit["parents"]) > 1 and self.pull_subject.match(commit["message"])
                and not PULL.search(commit["message"]) and not self.synced(commit))

    def declared(self, text, known):
        """ID on a `Task:` line. Placeholders such as ID or TBD are not tasks unless such a record exists."""
        token, _, rest = text.partition(" ")
        token = token.rstrip(",;:.")
        number = re.fullmatch(r"#(\d+)" if rest else r"#?(\d+)", token)
        if number:
            return "GH-" + number[1] if self.issues else None
        if self.branch_key.fullmatch(token):
            return token.upper()
        if rest:
            return token if re.fullmatch(r"[A-Za-z][A-Za-z0-9_]*-\d+|LOCAL-[A-Za-z0-9_-]+", token) else None
        shaped = TASK_FILE.fullmatch(token + ".json") and (re.search(r"\d", token) or token.startswith("LOCAL-"))
        return token if token in known or shaped else None

    def task(self, messages, known):
        messages = [NO_TASK.sub("", message) for message in messages]  # Its reason may mention a task.
        lines = [line for message in messages for line in TASK_LINE.findall(message)]
        declared = [task for line in lines if (task := self.declared(line, known))]
        found = min(declared, key=lambda task: task.startswith("LOCAL-"), default=None)  # The ID of the tracker replaced it.
        if not found:
            found = next((match[0] for message in messages if (match := self.key.search(message))), None)
        if not found and self.issues:
            found = next(filter(None, map(issue, messages)), None)
        return found

    def pull_request(self, messages):
        for message in messages:
            match = PULL.search(message)
            if not match and self.provider in ("github", ""):
                match = SQUASHED.search(message.split("\n", 1)[0])
            if match:
                return match[match.lastindex]
        return None

    def url(self, task, number):
        if task:
            key, _, digits = task.rpartition("-")
            if key in self.sites:
                return f"{self.sites[key]}/browse/{task}" if self.sites[key] else None
            hosted = key == "GH" and self.provider == "github" and self.repository
            return f"{self.repository}/issues/{digits}" if hosted else None
        path = {"github": "pull", "gitlab": "-/merge_requests", "bitbucket": "pull-requests"}.get(self.provider)
        return f"{self.repository}/{path}/{number}" if number and path and self.repository else None


def stated_reasons(messages):
    """(reasons, declared): `Task: none (reason)`. Without a reason it explains nothing."""
    reasons, declared = [], False
    for message in messages:
        for text in NO_TASK.findall(message):
            declared, text = True, text.strip(" \t:,;.-–—")
            text = text[1:-1].strip() if re.fullmatch(r"\([^()]*\)", text) else text
            if re.search(r"\w", text) and text.strip("<>").casefold() != "reason":  # Not the unfilled example.
                reasons.append(clean(text, 300))
    return reasons, declared


def commits(root, since, head, *options):
    """{ID: commit}, newest first and never a parent before its children."""
    raw = read(root, "log", "--date-order", *options, "-z", "--encoding=UTF-8", "--format=%H%x00%P%x00%cI%x00%aN%x00%B",
               *(["^" + since] if since else []), head, "--")
    found = {}
    for commit, parents, date, author, message in zip(*[iter(raw.split("\0"))] * 5):
        message = message.replace("\r\n", "\n").strip()
        found[commit] = {"commit": commit, "parents": parents.split(), "date": date, "message": message,
                         "author": clean(re.sub(r"(?<=\S)@\S+", "", author)),  # Some use their e-mail as a name.
                         "subject": clean(message.split("\n", 1)[0]) or "(no message)"}
    return found


def landed(log, head, rules):
    """Changes of the main line, newest first, each with the commits it brought in. That line also continues where main was
    merged into something else, and such a merge is not a change of its own."""
    line, branches = set(), set()
    stack = [(head, line)]
    while stack:
        commit, group = stack.pop()
        while commit in log and commit not in line and commit not in group:
            group.add(commit)
            first, *others = log[commit]["parents"] or [None]
            if rules.pulled(log[commit]):
                stack.append((others[0], line))
            elif not PULL.search(log[commit]["message"]) and not rules.synced(log[commit]):
                # The host merges into the current main branch, a person perhaps into an old copy of it.
                stack += [(other, branches) for other in others]
            commit = first
    seen, units, place = set(line), [], {commit: index for index, commit in enumerate(log)}
    for tip in reversed(log):  # A commit belongs to the oldest change that contains it.
        if tip not in line or rules.pulled(log[tip]):
            continue
        parents = log[tip]["parents"]
        stack, brought = list(parents), [log[tip]]
        while stack:
            commit = stack.pop()
            if commit in log and commit not in seen:
                seen.add(commit)
                brought.append(log[commit])
                stack += log[commit]["parents"]
        # The newest main that a branch had taken in before a person merged it, perhaps into an older copy of main.
        whole = PULL.search(log[tip]["message"]) or rules.synced(log[tip])
        pulls = [] if whole else [commit for commit in brought[1:] if rules.pulled(commit)]
        units.append({**log[tip], "base": next(iter(parents), None), "commits": brought,
                      "synced": min(pulls, key=lambda commit: place[commit["commit"]])["parents"][1] if pulls else None})
    return units[::-1]


def changed_files(root, bases, watched):
    """{commit: [(status, old, new, path)]} compared with the given bases, with one process."""
    lines = "".join(" ".join(filter(None, pair)) + "\n" for pair in bases.items())
    fields = iter(read(root, "diff-tree", "--stdin", "--root", "--raw", "-r", "-z", "--no-renames", "--",
                       TASKS, *watched, data=lines.encode()).split("\0") if lines else [])
    found = {commit: [] for commit in bases}
    for field in fields:
        if field.startswith(":"):
            before, after, old, new, status = field.split(" ")
            path = next(fields)
            if path.startswith(TASKS + "/"):
                # Only regular files can hold checkpoints. Turning one into a link removes it.
                if not before.startswith(":100") and not after.startswith("100"):
                    continue
                if status == "T":
                    status = "A" if after.startswith("100") else "D"
            files.append((status, old, new, path))
        elif field.strip():
            files = found[field.strip()]
    return found


def add_files(root, units, watched=(), cut=()):
    """Compare each unit with its base. A cut commit has no base to compare with."""
    found = changed_files(root, {unit["commit"]: unit["base"] for unit in units if unit["commit"] not in cut}, watched)
    # What a branch had received from a newer main is the work of others: only what differs from that main as well is its own.
    own = changed_files(root, {unit["commit"]: unit["synced"] for unit in units if unit.get("synced")}, watched)
    for unit in units:
        files, paths = found.get(unit["commit"], []), {item[3] for item in own.get(unit["commit"], [])}
        unit["files"] = [item for item in files if item[3] in paths] if unit.get("synced") else files


def read_records(root, tip, units):
    """Validate the records in each change and at the tip, reading the blobs in one batch."""
    current = recorded(root, tip)
    blobs = set()
    for unit in units:
        unit["records"] = []
        for status, old, new, path in unit["files"]:
            if path == CONFIG:
                blobs.update((old, new))
            elif match := TASK_FILE.fullmatch(path.removeprefix(TASKS + "/")):
                blob = old if status == "D" else new
                blobs.add(blob)
                unit["records"].append((status, match[1], blob))
    # The all-zero side of a creation or deletion has no object. A real missing blob is
    # different from a damaged record and must not turn a partial clone into a false gap.
    blobs = {blob for blob in blobs if blob.strip("0")}
    stored = objects(root, blobs | set(current.values()))
    if not blobs.issubset(stored):
        raise Unavailable("Git objects needed for change tracking are missing. In a partial clone, "
                          "run `git fetch --refetch --no-filter origin` and try again.")
    records = {}
    for blob, (_, kind, raw) in stored.items():
        if kind != b"blob" or not (entry := checkpoint(raw)):
            continue
        item = entry[0]
        revision = item.get("revision") or {}
        if (item["status"] in ("todo", "in_progress", "blocked", "review", "done") and isinstance(revision, dict)
                and all(revision.get(key) is None or isinstance(revision[key], str) for key in ("git_head", "git_branch"))):
            records[item["id"], blob] = item
    for unit in units:
        unit["records"] = [(status, task, records.get((task, blob))) for status, task, blob in unit["records"]]
    return {task for task, blob in current.items() if (task, blob) in records}, stored


def judge(unit, rules, known, branches=(), number=None):
    """Attach the recorded reason, if any."""
    # The numbers and tasks in the messages of another repository are its own.
    messages = [commit["message"] for commit in ([unit] if rules.synced(unit) else unit["commits"])]
    records = [task for status, task, item in unit["records"] if status != "D" and item]
    named = next((match[0].upper() for name in branches if (match := rules.branch_key.search(name))), None)
    unit["reasons"], unit["none"] = stated_reasons(messages)
    # A record often travels with another change, for example to be closed: a stated reason says more.
    written = rules.task(messages, known) or (None if unit["reasons"] else next(iter(records), None))
    unit["task"], unit["only_branch"] = written or named, bool(named and not written)
    unit["pull_request"] = number or rules.pull_request(messages)
    unit["exempt"] = next(iter(unit["reasons"]), None)
    return unit


def reason_kind(unit, pull_requests=True):
    """A stated exemption says more than the pull request that carried it."""
    return ("task" if unit["task"] else "exempt" if unit["exempt"]
            else "pull_request" if unit["pull_request"] and pull_requests else "unlinked")


def explain(units, rules):
    """Apply the explanations written after the fact, by commit."""
    for prefix, reason in rules.explained:
        matches = [unit for unit in units if unit["commit"].startswith(prefix)]
        if len(matches) == 1:
            matches[0]["exempt"] = matches[0]["explained"] = clean(reason, 300)


def lost_records(unit, known):
    """Unfinished task records that this change removed: [(ID, status)]."""
    # Each valid addition may account for one record renamed to its tracker's ID.
    renamed = [item["summary"] for status, _, item in unit["records"] if status == "A" and item]
    lost = []
    for status, task, before in unit["records"]:
        if status != "D" or task.casefold() in map(str.casefold, known) or before and before["status"] == "done":
            continue
        if before and before["summary"] in renamed:
            renamed.remove(before["summary"])
        else:
            lost.append((task, before["status"] if before else "unreadable"))
    return lost


def proposal(root, head):
    """Branch names and pull request number of the change under review, from CI or from the checkout."""
    names = [os.environ[key] for key in ("GITHUB_HEAD_REF", "CI_MERGE_REQUEST_SOURCE_BRANCH_NAME", "BITBUCKET_BRANCH")
             if os.environ.get(key)]
    if not names:
        branch = git(root, "rev-parse", "--verify", "--quiet", "--abbrev-ref", "--end-of-options", head) or b""
        names = [branch.decode("utf-8", "replace")]
    match = re.fullmatch(r"refs/pull/(\d+)/(?:merge|head)", os.environ.get("GITHUB_REF", ""))
    numbers = [match[1]] if match else [os.environ.get("CI_MERGE_REQUEST_IID", ""), os.environ.get("BITBUCKET_PR_ID", "")]
    return names, next((number for number in numbers if re.fullmatch(r"[0-9]+", number)), None)


def starting_point(root, rules, head, cut):
    """Commit after which changes are judged. None before the setup is committed."""
    if rules.since:
        since = commit_id(root, rules.since) if re.fullmatch(r"[0-9a-fA-F]{7,64}", rules.since) else None
        if not since or git(root, "merge-base", "--is-ancestor", since, head) is None:
            raise Unavailable("The starting commit in `tracking.since` is not in this history. "
                              + (FULL_HISTORY if cut else "If the history was rewritten, set it to the matching commit."))
        return since
    start = None
    # The oldest first-parent change of the file is the one that added it, also through a merge or a squash.
    while head and (added := read(root, "rev-list", "--first-parent", head, "--", MARKER).split()):
        start = added[-1]
        if start in cut:
            raise Unavailable("This clone does not contain the start of change tracking. " + FULL_HISTORY)
        merge = commits(root, None, start, "--no-walk")[start]
        # A merge into a copy older than the setup may only pass on what had already landed on the main branch.
        old_copy = len(merge["parents"]) > 1 and not PULL.search(merge["message"])
        brought = commits(root, merge["parents"][0], start).values() if old_copy else ()
        head = next((item["parents"][1] for item in brought if rules.pulled(item)), None)
    return start


def unlanded(root, value, tip):
    """(commit, branch) where this commit left the default branch. None when it is part of it, or when nobody can tell."""
    names = [prefix + Rules(value).main for prefix in ("refs/heads/", "refs/remotes/origin/")]
    raw = git(root, "for-each-ref", "--format=%(refname) %(objectname)", *names) or b""
    tips = dict(line.split(" ") for line in raw.decode("utf-8", "replace").split("\n") if line)
    tips = {name.split("/", 2)[2]: tips[name] for name in names if name in tips}
    if not tips or tip in tips.values():
        return None
    base = (git(root, "merge-base", tip, *tips.values()) or b"").decode().strip()
    return (base, list(tips)[-1]) if base not in ("", tip) else None


def trace(root, value, base=None, head="HEAD"):
    """Which changes have a recorded reason: everything landed since the start, or one proposal against its base."""
    root, rules = Path(root), Rules(value)
    data = {"status": "unavailable", "mode": rules.mode, "range": {"since": None, "head": None, "proposal": base is not None},
            "counts": dict.fromkeys(("units", "task", "pull_request", "exempt", "unlinked", "open_checkpoints_removed"), 0),
            "landed": None, "problems": [], "omitted": 0, "exemptions": [], "guard_changed": [], "guard_commits": {},
            "message": "", "not_covered": NOT_COVERED}
    if names := [clean(entry.get("name")) for entry in section(value, "repositories", list) if isinstance(entry, dict)]:
        data["not_covered"] += (" The other repositories of this project are not checked here: " + ", ".join(names[:10])
                                + (f" and {len(names) - 10} more." if len(names) > 10 else "."))
    try:
        _, cut = repository(root)
        tip = commit_id(root, head)
        if not tip:
            raise Unavailable("There are no commits yet." if head == "HEAD" else f"Revision {clean(head)} is not available here.")
        data["range"]["head"] = tip
        if base is None:
            since = starting_point(root, rules, tip, cut)
            if not since:
                data.update(status="not_started", message="Change tracking starts with the commit that adds "
                            f"{MARKER}, and this history does not have it yet: commit the project setup.")
                return data
        else:
            target = commit_id(root, base)
            if not target:
                raise Unavailable(f"The base {clean(base) or '(empty)'} is not available here: fetch it, for example "
                                  "with `git fetch origin`." + (" " + FULL_HISTORY if cut else ""))
            # A change must not relax its own check: the base revision decides.
            settings = objects(root, [f"{target}:{CONFIG}"]).get(f"{target}:{CONFIG}")
            rules = Rules((parsed(settings[2]) if settings else None) or value)
            data["mode"] = rules.mode
            since = (git(root, "merge-base", target, tip) or b"").decode().strip()
            if not since:
                raise Unavailable("The proposal and its base have no common history here. "
                                  + (FULL_HISTORY if cut else "Check the base."))
        data["range"]["since"] = since
        log = commits(root, since if base is None else target, tip)
        if cut & log.keys():
            raise Unavailable("This clone cuts the range to check. " + FULL_HISTORY)
        if base is None:
            units, context = landed(log, tip, rules), ()
        else:
            # Shown as its newest real commit: the merge that a host prepares for CI has no useful title.
            shown = next((item for item in log.values() if len(item["parents"]) < 2), log.get(tip))
            units = [{**shown, "commit": tip, "base": since, "commits": list(log.values())}] if log else []
            context = proposal(root, head)
        guards = [item for item in ("scripts/project.py", MARKER, PIPELINES.get(rules.provider)) if item]
        add_files(root, units, (*guards, CONFIG))
        known, stored = read_records(root, tip, units)
        for unit in units:
            judge(unit, rules, known, *context)
        explain(units, rules)
        left = unlanded(root, value, tip) if base is None else None
    except Unavailable as error:
        data.update(status="unavailable", message=str(error))
        return data

    problems, exemptions, counts = [], [], data["counts"]
    for unit in units:
        about = {"commit": unit["commit"], "date": unit["date"], "author": unit["author"], "subject": unit["subject"]}
        kind = reason_kind(unit, rules.accept_pull_requests)
        counts["units"] += 1
        counts[kind] += 1
        if kind == "unlinked":
            problems.append({**about, "kind": "unlinked", "reason":
                             "`Task: none` does not say why: write `Task: none (reason)`." if unit["none"] else
                             f"Only pull request {unit['pull_request']}: this project also asks for a task."
                             if unit["pull_request"] else "No task or pull request is named."})
        removed, excuses = [], []
        for task, state in lost_records(unit, known):
            # A reason given for something else in the same change does not cover the lost record.
            excuse = unit.get("explained") or next(filter(mention(task).search, unit["reasons"]), None)
            if excuse:
                excuses.append(excuse)
            else:
                removed.append({**about, "kind": "open_checkpoint_removed",
                                "reason": f"Removed the record of {task}, which was not done (status: {state})."})
        reasons = ([unit["exempt"]] if kind == "exempt" else []) + excuses
        if reasons:
            exemptions.append({**about, "reason": clean("; ".join(dict.fromkeys(reasons)), 300)})
        counts["open_checkpoints_removed"] += len(removed)
        problems += removed

    def commands(config):
        entries = [entry for entry in section(config, "repositories", list) if isinstance(entry, dict)]
        return config.get("commands") or [], {str(entry.get("name")): entry["commands"] for entry in entries if entry.get("commands")}

    settings, latest = {"tracking settings": lambda config: config.get("tracking"), "check commands": commands}, {}
    for unit in units:
        for _, old, new, path in unit["files"]:
            if path == CONFIG:
                before, after = ((parsed(stored[oid][2]) if oid in stored else None) or {} for oid in (old, new))
                touched = [title for title, setting in settings.items() if setting(before) != setting(after)]
            else:
                touched = [path] if path in guards else []
            for item in touched:
                latest.setdefault(item, {"commit": unit["commit"], "date": unit["date"]})
    data["guard_changed"] = [item for item in (*guards, *settings) if item in latest]
    if base is None:  # The range grows for ever: what was reviewed long ago must not read like news.
        data["guard_commits"] = latest
    data.update(status="unlinked" if problems else "ok", problems=problems[:LISTED],
                omitted=max(0, len(problems) - LISTED), exemptions=exemptions[:LISTED])
    data["landed"] = base is None and not left
    data["message"] = summary(counts, base is not None, since, left[1] if left else "")
    if any(unit["only_branch"] and reason_kind({**unit, "task": None}, rules.accept_pull_requests) == "unlinked" for unit in units):
        data["message"] += " Only the branch name gives the task: repeat it in a commit, or in the merge or squash message."
    if counts["unlinked"] and rules.keyless:
        data["message"] += (" No Jira project key is saved, so keys such as APP-12 are not recognized: "
                            "`python3 scripts/project.py link --jira-project-key KEY --apply`.")
    return data


def summary(counts, proposed, since, ahead_of=""):
    """`ahead_of` is the main branch when the judged history goes further than that branch."""
    total, unlinked, removed = counts["units"], counts["unlinked"], counts["open_checkpoints_removed"]
    if not total:
        return "This proposal adds no commits." if proposed else f"No changes after the starting point {since[:12]}."
    if not unlinked and not removed:
        return ("This proposal names" if proposed else f"{total} checked: each change names"
                ) + " a task, a pull request or an explanation. Whether it is the right one is not checked."
    parts = []
    if unlinked:
        parts.append("This proposal has no recorded reason." if proposed
                     else f"Changes without a recorded reason: {unlinked} of {total}.")
    if removed:
        parts.append(f"{removed} unfinished task record{'s were' if removed > 1 else ' was'} removed.")
    if ahead_of:
        parts.append(f"This branch is not part of {ahead_of} yet: check its own commits with `--base {ahead_of}`.")
    if proposed or ahead_of:
        if unlinked:
            parts.append("Add a `Task: ID` line to a commit message, or `Task: none (reason)` for a small change without a task.")
        if removed:
            parts.append("Restore the record or save it as done, or name it in the reason: `Task: none (GH-12 was dropped by ...)`.")
    if not proposed:
        command = "why with `python3 scripts/project.py trace --explain COMMIT --reason \"...\" --apply`."
        parts.append(f"If the change is already on {ahead_of}, record {command}" if ahead_of else
                     f"Restore the record or save it as done, or record {command}" if removed else f"Record {command}")
    return " ".join(parts)


def render_trace(data):
    counts, span = data["counts"], data["range"]
    lines = [data["message"]]
    if data["status"] in ("ok", "unlinked"):
        scope = "one proposal" if span["proposal"] else "landed changes" if data["landed"] else "landed changes and this branch"
        lines.append(f"Range: {span['since'][:12]}..{span['head'][:12]} ({scope}), mode {data['mode']}. "
                     f"By task {counts['task']}, by pull request {counts['pull_request']}, "
                     f"explained {counts['exempt']}, without a reason {counts['unlinked']}.")

    def listed(title, items, total):
        if items:
            lines.append(title)
            lines.extend(f"- {item['date'][:10]} {item['commit'][:12]} {item['author']}: {item['subject']}\n  {item['reason']}"
                         for item in items)
            if total > len(items):
                lines.append(f"- and {total - len(items)} more")

    listed("To explain:", data["problems"], len(data["problems"]) + data["omitted"])
    listed("Explanations given:", data["exemptions"], counts["exempt"])
    if data["guard_changed"]:
        last = {item: f" (last in {unit['commit'][:12]}, {unit['date'][:10]})" for item, unit in data["guard_commits"].items()}
        lines.append("Changed in this range, for a person to review: "
                     + ", ".join(item + last.get(item, "") for item in data["guard_changed"]) + ".")
    return "\n".join([*lines, data["not_covered"]])


def changes(root, value, limit=15, head="HEAD"):
    """Newest landed changes, with the task or pull request they name."""
    root, rules = Path(root), Rules(value)
    try:
        _, cut = repository(root)
        reach = 3 * limit  # The merges of a pull are on the way, but they are not changes.
        chain = (git(root, "rev-list", "--first-parent", f"--max-count={reach + 1}", head, "--") or b"").decode().split()
        if not chain:
            return []
        units = landed(commits(root, chain[reach] if len(chain) > reach else None, chain[0]), chain[0], rules)[:limit]
        add_files(root, units, cut=cut)
        known, _ = read_records(root, chain[0], units)
    except Unavailable:
        return []
    for unit in units:
        judge(unit, rules, known)
    explain(units, rules)
    result = []
    for unit in units:
        task, number = unit["task"], unit["pull_request"]
        body = [line for line in unit["message"].split("\n")[1:] if line.strip()]
        # The subject of a hosted merge names the branch; its title is the first line below.
        merged = body and re.match(r"Merge (?:pull request|branch) |Merged in ", unit["subject"]) and not PULL.match(body[0])
        result.append({"commit": unit["commit"], "date": unit["date"], "author": unit["author"], "subject": unit["subject"],
                       "title": clean(body[0]) if merged else unit["subject"],
                       "kind": reason_kind(unit), "id": task or number, "reason": unit["exempt"], "url": rules.url(task, number)})
    return result


def markdown(text, limit=400):
    """Data inside Markdown: no HTML, links, tables or headings of its own."""
    text = re.sub(r"[\\`*\[\]|~]|(?<![A-Za-z0-9])_|_(?![A-Za-z0-9])", r"\\\g<0>", clean(text, limit))
    text = text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    return re.sub(r"^(?=[#+-])", r"\\", text)


def linked(label, target):
    return f"[{markdown(label)}]({quote(target, safe=':/?#@!$&*+,;=%~')})" if target else markdown(label)


def heading(text):
    """First `# Title`, or a line underlined with `===`, outside front matter and code, where # starts a comment."""
    text = re.sub(r"\A\ufeff?---[ \t]*\n(?:.*\n)*?---[ \t]*$", "", text, flags=re.M)
    text = re.sub(r"^ {0,3}(`{3,}(?!.*`)|~{3,})(?:.*\n)*?(?: {0,3}\1[`~]*[ \t]*$|.*\Z)", "", text, flags=re.M)
    found = re.search(r"^ {0,3}#[ \t]+(.+?)(?:[ \t]+#+)?[ \t]*$|^ {0,3}(\S.*)\n {0,3}={2,}[ \t]*$", text, re.M)
    return found and (found[1] or found[2])


def recorded_on(task):
    return f", recorded {clean(task['updated_at'])[:10]}" if task.get("updated_at") else ""


def tracking_line(root, tracked):
    """Whether, and since when, changes are checked: a page without gaps must not look like one that was never checked."""
    if tracked["status"] == "not_started":
        return "Change tracking has not started: the project setup is not on the main branch yet."
    if tracked["status"] == "unavailable":
        return "Whether every change has a recorded reason could not be checked. " + tracked["message"]
    counts, since = tracked["counts"], tracked["range"]["since"]
    total, unlinked, removed = counts["units"], counts["unlinked"], counts["open_checkpoints_removed"]
    date = (git(root, "log", "-1", "--format=%cI", since, "--") or b"").decode()[:10]
    # The table above may list older changes too: say why the numbers differ.
    text = f"Checked since {date} ({since[:7]}), earlier changes are not counted: " + (
        f"{total} change{'s' if total > 1 else ''}, " if total else "no changes yet.")
    if unlinked:
        text += f"{unlinked} without an accepted reason, listed below."
    elif total:
        text += ("each" if total > 1 else "it") + " names a task, a pull request or an explanation."
    return text + (f" Unfinished task records removed: {removed}, listed below." if removed else "")


def report(root, value, overview, documents, up=""):
    """The project for a person who does not know this tool. `up` leads from the page's folder to the project root."""
    root, rules, head, until = Path(root), Rules(value), None, "HEAD"
    lines = ["# " + markdown(value.get("name") or overview.get("project") or "Project"), ""]
    if purpose := value.get("purpose"):
        lines += [markdown(purpose, 1000), ""]
    checkout = overview.get("checkout") or {}
    try:
        repository(root)
        raw = git(root, "log", "-1", "--format=%H %cI")
        head = raw.decode().split() if raw else None
        lines.append(f"As of commit {head[0][:12]}, {head[1][:10]}" + (
            ", with changes on this computer that are not committed." if checkout.get("dirty") else ".") if head
            else "Nothing is committed yet.")
        if left := head and unlanded(root, value, head[0]):
            until, main = left[0], markdown(rules.main)
            lines.append(f"This copy holds work that is not part of {main} yet. The changes below are those already on {main}.")
    except Unavailable as error:
        lines.append("The history could not be read. " + markdown(error))

    def page(label, path):
        """Link to a file of the project. A page published by CI is read outside the repository: only full addresses work."""
        if not os.environ.get("CI"):
            return linked(label, up + quote(path))
        folder = {"github": "blob", "gitlab": "-/blob", "bitbucket": "src"}.get(rules.provider)
        if rules.repository and folder and head:
            return linked(label, f"{rules.repository}/{folder}/{head[0]}/{quote(path)}")
        return f"{markdown(label)} ({markdown(path)})"

    if names := [entry.get("name") for entry in value.get("repositories") or []]:
        lines.append("The changes below are those of the main repository. The project also uses: "
                     + ", ".join(map(markdown, names)) + ".")

    elsewhere = overview.get("tasks_elsewhere") or tasks_elsewhere(root, default_branch=value.get("default_branch"))
    newer = {task["id"] for task in elsewhere["tasks"] + elsewhere["finished_elsewhere"]}
    here = f"this branch ({markdown(checkout['branch'])})" if checkout.get("branch") else "this copy"
    records = [(task, here) for task in overview.get("open_tasks") or []
               if task.get("summary") and task.get("status") != "done" and task.get("id") not in newer]
    records += [(task, "branch " + markdown(task["branch"])) for task in elsewhere["tasks"]]
    open_tasks = [(task, where) for task, where in records if not task.get("landed")]
    lines += ["", "## In progress", ""]
    words = {"todo": "to do", "in_progress": "in progress", "review": "in review"}
    for task, where in open_tasks:
        lines.append(f"- **{markdown(task['id'])}: {markdown(task['summary'])}**")
        state = task.get("status") or "status unknown"
        lines.append(f"  - {markdown(task.get('owner') or 'Nobody')}, {markdown(words.get(state, state))}")
        if task.get("next_action"):
            lines.append("  - Next: " + markdown(task["next_action"]))
        if task.get("blockers"):
            lines.append("  - Blocked by: " + "; ".join(map(markdown, task["blockers"])))
        lines.append("  - Where: " + where + recorded_on(task))
    damaged = [markdown(Path(name).stem) for name in overview.get("unreadable_checkpoints") or {}]
    if not open_tasks and not damaged:
        lines.append("Nothing in progress is recorded.")
    if waiting := [task for task, _ in records if task.get("landed")]:
        names = [f"{markdown(task['id'])} {markdown(task['summary'], 120)}{recorded_on(task)}" for task in waiting[:10]]
        more = f"; and {len(waiting) - 10} more" if len(waiting) > 10 else ""
        lines += ["", "Merged, waiting to be closed: " + "; ".join(names) + more + "."]
        details = [f"- {markdown(task['id'])}, {title}: {text}" for task in waiting[:10] for title, text in (
            ("recorded next step", markdown(task.get("next_action") or "")),
            ("blocked by", "; ".join(map(markdown, task.get("blockers") or [])))) if text]
        lines += ["", *details] if details else []
    notes = [f"{elsewhere['omitted']} more tasks are open on other branches."] if elsewhere["omitted"] else []
    if elsewhere["error"]:
        notes.append("Other branches could not be read.")
    elif elsewhere["refs_checked"] < elsewhere["refs_total"]:
        notes.append(f"Only the {elsewhere['refs_checked']} most recent of {elsewhere['refs_total']} branches were read.")
    if damaged:
        notes.append("Task records that could not be read: " + ", ".join(damaged[:10])
                     + (f" and {len(damaged) - 10} more." if len(damaged) > 10 else "."))
    if elsewhere["unreadable"]:
        notes.append(f"Task records on other branches that could not be read: {elsewhere['unreadable']}.")
    if elsewhere["partial_view"]:
        notes.append(markdown(elsewhere["partial_view"]))
    if notes:
        lines += [""] * bool(lines[-1]) + [" ".join(notes)]

    tracked = trace(root, value, head=until)
    unexplained = {item["commit"] for item in tracked["problems"] if item["kind"] == "unlinked"}
    if recent := changes(root, value, head=until):
        lines += ["", "## Recent changes", "", "| Date | Change | Task or reason |", "| --- | --- | --- |"]
        for item in recent:
            label = {"task": item["id"], "pull_request": f"Pull request {item['id']}",
                     "exempt": item["reason"]}.get(item["kind"], "Not recorded" if item["commit"] in unexplained else "")
            lines.append(f"| {item['date'][:10]} | {markdown(item['title'])} | {linked(label, item['url'])} |")
    if recent or (head and tracked["status"] == "unavailable"):
        lines += ["", tracking_line(root, tracked)]
    if tracked["problems"]:
        total = len(tracked["problems"]) + tracked["omitted"]
        lines += ["", "## Changes without a recorded reason", ""]
        lines += [f"- {item['date'][:10]}, {markdown(item['author'])}: {markdown(item['subject'])} ({item['commit'][:12]}). "
                  + markdown(item["reason"]) for item in tracked["problems"][:20]]
        if total > 20:
            lines.append(f"- {total - 20} more: `python3 scripts/project.py trace --text` lists them.")

    folder, decisions = root / "docs/decisions", []
    for path in folder.glob("*.md") if folder.is_dir() and not folder.is_symlink() else ():
        if path.is_symlink() or not path.is_file() or path.stem.lower() in {"readme", "index", "template"}:
            continue
        title = heading(path.read_text(encoding="utf-8", errors="replace")) or path.stem
        date = re.match(r"\d{4}-\d{2}-\d{2}(?!\d)", path.name)
        decisions.append((date[0] if date else "", title, "docs/decisions/" + path.name))
    if decisions:
        lines += ["", "## Decisions", ""]
        lines += [f"- {date + ': ' if date else ''}{page(title, path)}" for date, title, path in sorted(decisions, reverse=True)]

    index = next((path for path in (root / "docs").glob("*.[mM][dD]") if path.stem.lower() == "index" and path.is_file()), None)
    if index or documents:
        lines += ["", "## Documentation", ""]
        if index:
            lines.append("- " + page("Documentation index", "docs/" + index.name))
        for item in documents:
            source = item.get("source") or ""
            # Component folders are separate repositories: a link into them works only on this computer.
            local = source and not source.startswith("repos/") and item.get("state") != "missing_source"
            state = {"stale": "the published page is older than its source",
                     "missing_source": "its source file is missing"}.get(item.get("state"))
            changed = item.get("review_needed") or []
            notes = [state] if state else []
            if changed:
                notes.append("review needed: " + ", ".join(map(markdown, changed)))
            title, url = item.get("title") or item["id"], item.get("page_url")
            lines.append("- " + (page(title, source) if local and not url else linked(title, url))
                         + (": " + "; ".join(notes) if notes else ""))
    lines += ["", "_Generated from the project's Git history and task records with `python3 scripts/project.py report`. "
              "Work that other people have not committed and pushed does not appear here._"]
    if tracker := (overview.get("tracker") or {}).get("url"):
        lines += ["", "To report a mistake in the project or in this page, or to ask for something, open a task: " + quote(tracker, safe=":/?#@!$&+,;=%~-")]
    return "\n".join([*lines, ""])
