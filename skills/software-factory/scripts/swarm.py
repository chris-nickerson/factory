"""Decide from logged evidence whether an architecture swarm has finished."""

from collections import Counter, defaultdict
from functools import cache
import json
import os
import re
from pathlib import Path, PurePosixPath

from workspace import git, repo_root


REQUIRED_PASSES = 3
LISTED = 50
FIELDS = {
    "exclude": {"paths", "reason"},
    "read": {"by", "commit", "level", "paths"},
    "reopen": {"commit", "paths", "reason"},
    "finding": {"by", "commit", "id", "paths", "cost", "better"},
    "resolution": {"by", "confirmed_by", "finding", "outcome"},
    "pass": {"by", "brief", "model", "commit", "findings"},
    "gate": {"by", "gate", "commit", "passed", "evidence"},
}
LIST_FIELDS = {"paths", "models", "findings"}
# Each gate with the fields it needs beyond those of every gate.
GATES = {
    "target": {"path"},
    "rules": set(),
    "behavior": set(),
    "redesign": set(),
    "change-trial": set(),
    "planted-flaws": {"brief", "models"},
    "owner": set(),
}


def check_entry(entry):
    kind = entry.get("kind") if isinstance(entry, dict) else None
    if kind not in FIELDS:
        raise ValueError(f"kind must be one of {', '.join(FIELDS)}")
    needed = set(FIELDS[kind])
    if kind == "resolution":
        if entry.get("outcome") not in {"fixed", "refuted"}:
            raise ValueError(
                "outcome must be fixed or refuted. Leave any other finding open"
            )
        needed.add("commit" if entry["outcome"] == "fixed" else "reason")
    if kind == "gate":
        if entry.get("gate") not in GATES:
            raise ValueError(f"gate must be one of {', '.join(GATES)}")
        needed |= GATES[entry["gate"]]
        if not isinstance(entry.get("passed"), bool):
            raise ValueError("passed must be true or false")
    if kind == "read" and entry.get("level") not in {"code", "design"}:
        raise ValueError("level must be code or design")
    if missing := needed - entry.keys():
        raise ValueError(f"{kind} needs {', '.join(sorted(missing))}")
    if unexpected := entry.keys() - needed - {"kind", "note"}:
        raise ValueError(f"{kind} doesn't take {', '.join(sorted(unexpected))}")
    for name in needed - LIST_FIELDS - {"passed"}:
        if not isinstance(entry[name], str) or not entry[name].strip():
            raise ValueError(f"{name} must be nonempty text")
        # "reader" and "reader " would count as two workers.
        if entry[name] != entry[name].strip():
            raise ValueError(f"{name} can't begin or end with a space")
    for name in needed & LIST_FIELDS:
        values = entry[name]
        if not isinstance(values, list) or not all(
            isinstance(value, str) and value for value in values
        ):
            raise ValueError(f"{name} must be an array of text")
        # A reviewer who found nothing says so with an empty list.
        if not values and name != "findings":
            raise ValueError(f"{name} can't be empty")
    for path in entry.get("paths", []):
        if path.startswith("/") or ".." in PurePosixPath(path).parts:
            raise ValueError(f"Expected a path inside the repository: {path}")
    # A branch name or HEAD would move old evidence onto code nobody read.
    if "commit" in needed and not re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", entry["commit"]):
        raise ValueError(f"Expected a full commit ID, not {entry['commit']}")


def read_log(path, repo):
    """Return the log's entries and the ID of the file tree in each commit they name."""
    entries, reporters = {}, {}
    number = 0
    try:
        for number, line in enumerate(path.read_text().splitlines(), 1):
            if not line.strip():
                continue
            entry = json.loads(line)
            check_entry(entry)
            if entry["kind"] == "finding":
                if entry["id"] in reporters:
                    raise ValueError(f"Finding {entry['id']} is already logged")
                reporters[entry["id"]] = entry["by"]
            if entry["kind"] == "resolution":
                if entry["finding"] not in reporters:
                    raise ValueError(f"No earlier finding has the ID {entry['finding']}")
                people = {reporters[entry["finding"]], entry["by"], entry["confirmed_by"]}
                if len(people) < 3:
                    raise ValueError(
                        "A finding's reporter, by and confirmed_by must be three different workers"
                    )
            if "paths" in entry:
                entry["paths"] = [str(PurePosixPath(p)) for p in entry["paths"]]
            entries[number] = entry
        trees = tree_ids(repo, {e["commit"] for e in entries.values() if "commit" in e})
        for number, entry in entries.items():
            if "commit" in entry and entry["commit"] not in trees:
                raise ValueError(f"Commit {entry['commit']} isn't in {repo}")
    except (TypeError, ValueError) as error:
        raise ValueError(f"{path}, line {number}: {error}") from error
    return list(entries.values()), trees


def tree_ids(repo, commits):
    """Map each commit that exists to the ID of its root tree."""
    if not commits:
        return {}
    listing = git(
        repo, "log", "--no-walk=unsorted", "--ignore-missing", "--no-show-signature",
        "--format=%H %T", *commits, "--",
    ).stdout.decode()
    return dict(line.split() for line in listing.splitlines())


def tree(repo, commit):
    """Map each file in a commit to its mode and the object ID of its contents."""
    files = {}
    for row in git(repo, "ls-tree", "-r", "-z", "--full-tree", commit).stdout.split(b"\0"):
        if row:
            metadata, path = row.split(b"\t", 1)
            files[os.fsdecode(path)] = metadata.decode()
    return files


def rev_list(repo, *revisions):
    return set(git(repo, "rev-list", *revisions).stdout.decode().split())


def contains(directory, path):
    return directory in {".", path} or path.startswith(directory + "/")


def directories(paths):
    return {str(parent) for path in paths for parent in PurePosixPath(path).parents}


def unread(entries, trees, repo, commit, merged, in_scope):
    """List the files and directories no reader has seen as the commit holds them."""
    current = in_scope(commit)
    expected = dict(code=sorted(current), design=sorted(directories(current)))
    seen = dict(code=set(), design=set())

    @cache
    def inside(folder, level):
        return {name for name in expected[level] if contains(folder, name)}

    reopened = defaultdict(lambda: dict(code=set(), design=set()))
    for entry in entries:
        if entry["kind"] == "reopen":
            names = reopened[entry["commit"]]
            names["design"] |= directories(entry["paths"])
            for path in entry["paths"]:
                for level in names:
                    names[level] |= inside(path, level)
    readers_since = {
        cause: {cause} | rev_list(repo, "--ancestry-path", f"{cause}..{commit}")
        for cause in reopened
    }

    @cache
    def outdated(read):
        """Files and directories that a reader of an earlier commit saw differently."""
        files = set()
        if trees[read] != trees[commit]:
            files = {path for path, _ in in_scope(read).items() ^ current.items()}
        names = dict(code=files, design=directories(files))
        for cause, affected in reopened.items():
            if read not in readers_since[cause]:
                for level in names:
                    names[level] |= affected[level]
        return names

    for entry in entries:
        # An unmerged branch can hold other versions of what the file depends on.
        if entry["kind"] != "read" or entry["commit"] not in merged:
            continue
        level, read = entry["level"], set(entry["paths"])
        if level == "code":
            for folder in read - current.keys():
                read |= inside(folder, level)
        seen[level] |= read - outdated(entry["commit"])[level]
    report = {}
    for level, names in expected.items():
        missing = [name for name in names if name not in seen[level]]
        report[level] = dict(total=len(names), unread=len(missing), next=missing[:LISTED])
    return report


def judge_findings(entries, trees, commit, merged):
    states, seen_in = {}, {}
    for entry in entries:
        if entry["kind"] == "pass":
            # A finding that a reviewer listed is open even before it is logged.
            for key in entry["findings"]:
                states.setdefault(key, "open")
        elif entry["kind"] == "finding":
            states.setdefault(entry["id"], "open")
            seen_in[entry["id"]] = entry["commit"]
        elif entry["kind"] == "resolution":
            key = entry["finding"]
            # Files identical to the ones the finding describes hold no fix, or lost it.
            closed = entry["outcome"] == "refuted" or (
                entry["commit"] in merged and trees[seen_in[key]] != trees[commit]
            )
            states[key] = entry["outcome"] if closed else "open"
    return states


def last(entries, matches):
    return max((i for i, e in enumerate(entries) if matches(e)), default=-1)


def judge_gates(entries, trees, repo, commit, findings):
    last_exclusion = last(entries, lambda e: e["kind"] == "exclude")
    # What a final reviewer or the owner had to find, the readers missed.
    last_readers = {
        e["by"] for e in entries if e["kind"] == "pass" or e.get("gate") in {"target", "owner"}
    }
    last_miss = last(
        entries,
        lambda e: e["kind"] == "finding"
        and e["by"] in last_readers
        and findings[e["id"]] != "refuted",
    )
    latest = {e["gate"]: (i, e) for i, e in enumerate(entries) if e["kind"] == "gate"}
    approver = latest["target"][1]["by"] if "target" in latest else None
    report = {}
    for name in GATES:
        if name not in latest:
            report[name] = dict(state="MISSING")
            continue
        index, entry = latest[name]
        fresh = trees[entry["commit"]] == trees[commit]
        if name == "target":
            page = str(PurePosixPath(entry["path"]))
            approved = tree(repo, entry["commit"]).get(page, "")
            # A symlink would stay the same while the page it points to changed.
            if not approved.startswith("100"):
                raise ValueError(
                    f"The target gate's {page} isn't a regular file in commit {entry['commit']}"
                )
            fresh = approved == tree(repo, commit).get(page) and index > last_exclusion
        elif name == "planted-flaws":
            fresh = index > last_miss
        elif name == "owner":
            # The owner reads the finished result, so nothing may follow the reading.
            fresh = fresh and index == len(entries) - 1
        state = "FAILED" if not entry["passed"] else "HELD" if fresh else "STALE"
        if name == "owner" and entry["by"] != approver:
            state = "NOT_THE_APPROVER"
        report[name] = dict(state=state, by=entry["by"], evidence=entry["evidence"])
    return report


def judge_passes(entries, trees, commit, findings):
    """Judge each final reading of exactly the files this commit holds."""
    raised, readings = defaultdict(set), Counter()
    worked, tested = set(), set()
    for entry in entries:
        if entry["kind"] == "finding":
            raised[entry["by"]].add(entry["id"])
        elif entry["kind"] == "pass":
            readings[entry["by"]] += 1
        else:
            worked.update({entry.get("by"), entry.get("confirmed_by")})
            if entry["kind"] == "gate" and entry["gate"] == "planted-flaws":
                tested = {(entry["brief"], model) for model in entry["models"]}
    report = []
    for entry in entries:
        if entry["kind"] != "pass" or trees[entry["commit"]] != trees[commit]:
            continue
        by, declared = entry["by"], set(entry["findings"])
        refuted = all(findings[key] == "refuted" for key in declared)
        if by in worked or readings[by] > 1 or raised[by] - declared:
            state = "NOT_INDEPENDENT"
        elif (entry["brief"], entry["model"]) not in tested:
            state = "UNTESTED"
        else:
            state = "CLEAN" if refuted and declared <= raised[by] else "PENDING"
        report.append(dict(by=by, model=entry["model"], state=state))
    return report


def swarm(args):
    repo = repo_root(args.repo)
    commit = git(
        repo, "rev-parse", "--verify", "--end-of-options", f"{args.commit}^{{commit}}"
    ).stdout.decode().strip()
    entries, trees = read_log(args.log, repo)
    trees |= tree_ids(repo, {commit})
    exclusions = [e for e in entries if e["kind"] == "exclude"]
    left_out = [path for e in exclusions for path in e["paths"]]

    def in_scope(name):
        return {
            path: blob
            for path, blob in tree(repo, name).items()
            if not any(contains(excluded, path) for excluded in left_out)
        }

    merged = rev_list(repo, commit)
    coverage = unread(entries, trees, repo, commit, merged, in_scope)
    if not coverage["code"]["total"]:
        raise ValueError("The exclusions leave no files for the swarm to read")
    findings = judge_findings(entries, trees, commit, merged)
    gates = judge_gates(entries, trees, repo, commit, findings)
    passes = judge_passes(entries, trees, commit, findings)
    open_findings = [key for key, state in findings.items() if state == "open"]
    clean_passes = sum(p["state"] == "CLEAN" for p in passes)
    unmet = [f"unread {level}" for level, row in coverage.items() if row["unread"]]
    if open_findings:
        unmet.append("open findings")
    unmet += [f"{name} gate" for name, gate in gates.items() if gate["state"] != "HELD"]
    if clean_passes < REQUIRED_PASSES or any(p["state"] == "PENDING" for p in passes):
        unmet.append("clean passes")
    status = "UNFINISHED"
    if not unmet:
        status = "FINISHED"
    elif unmet == ["owner gate"]:
        status = "READY_FOR_OWNER"
    return dict(
        status=status,
        commit=commit,
        unmet=unmet,
        excluded=[dict(paths=e["paths"], reason=e["reason"]) for e in exclusions],
        coverage=coverage,
        findings=dict(
            open=len(open_findings),
            fixed=sum(state == "fixed" for state in findings.values()),
            refuted=sum(state == "refuted" for state in findings.values()),
            next=open_findings[:LISTED],
        ),
        gates=gates,
        passes=dict(clean=clean_passes, required=REQUIRED_PASSES, current=passes),
    ), 0 if status == "FINISHED" else 2


def register(sub):
    parser = sub.add_parser(
        "swarm", help="Report what an architecture swarm still has to read, fix or prove"
    )
    parser.add_argument("log", type=Path, help="JSON Lines log of the swarm's evidence")
    parser.add_argument(
        "--repo", default=".", help="checkout or path inside it (default current directory)"
    )
    parser.add_argument(
        "--commit", default="HEAD", help="commit to judge (default HEAD)"
    )
    parser.set_defaults(action=swarm)
