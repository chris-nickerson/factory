"""Decide from logged evidence whether an architecture swarm has finished."""

from collections import Counter, defaultdict
from functools import cache
import hashlib
import json
import os
import re
from pathlib import Path, PurePosixPath
from typing import NamedTuple

from workspace import check_state_location, git, repo_root, state_root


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


class Merged(NamedTuple):
    """A commit on the judged branch."""

    tree: str
    parents: list
    contains: frozenset  # The commits named in the log that it includes, itself among them.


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
        if len(set(values)) < len(values):
            raise ValueError(f"{name} can't list the same thing twice")
    for path in entry.get("paths", []):
        if path.startswith("/") or ".." in PurePosixPath(path).parts:
            raise ValueError(f"Expected a path inside the repository: {path}")
    # A branch name or HEAD would move old evidence onto code nobody read.
    if "commit" in needed and not re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", entry["commit"]):
        raise ValueError(f"Expected a full commit ID, not {entry['commit']}")


def read_log(path, repo, commit):
    """Return the log's entries and the history of the commit being judged."""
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
        named = {e["commit"] for e in entries.values() if "commit" in e}
        known = existing(repo, named | {commit})
        history = merged_history(repo, commit, named)
        reopened = defaultdict(set)
        for entry in entries.values():
            if entry["kind"] == "reopen" and entry["commit"] in history:
                reopened[entry["commit"]].update(entry["paths"])
        held = {cause: present(repo, cause, paths) for cause, paths in reopened.items()}
        findings = {e["id"]: e for e in entries.values() if e["kind"] == "finding"}
        for number, entry in entries.items():
            if "commit" in entry and entry["commit"] not in known:
                raise ValueError(f"Commit {entry['commit']} isn't in {repo}")
            if entry["kind"] == "reopen":
                # No reader of the branch could ever have a commit that isn't on it.
                if entry["commit"] not in history:
                    raise ValueError(f"Commit {entry['commit']} isn't merged into {commit}")
                # A misspelled path would reopen nothing, and nobody would notice.
                if missing := [p for p in entry["paths"] if p not in held[entry["commit"]]]:
                    raise ValueError(f"Commit {entry['commit']} has no {', '.join(missing)}")
            # Another finding's ID would hide this reviewer's until it is logged.
            for key in entry["findings"] if entry["kind"] == "pass" else ():
                found = findings.get(key, entry)
                if found["by"] != entry["by"] or found["commit"] != entry["commit"]:
                    raise ValueError(
                        f"Finding {key} is logged for another reviewer or another commit"
                    )
    except (TypeError, ValueError) as error:
        raise ValueError(f"{path}, line {number}: {error}") from error
    return list(entries.values()), history


def existing(repo, commits):
    """Return the commits that the repository has."""
    return set(git(
        repo, "log", "--no-walk=unsorted", "--ignore-missing", "--no-show-signature",
        "--format=%H", *commits, "--",
    ).stdout.decode().split())


def tree(repo, commit):
    """Map each file in a commit to its mode and the object ID of its contents."""
    files = {}
    for row in git(repo, "ls-tree", "-r", "-z", "--full-tree", commit).stdout.split(b"\0"):
        if row:
            metadata, path = row.split(b"\t", 1)
            files[os.fsdecode(path)] = metadata.decode()
    return files


def present(repo, commit, paths):
    """Return the files and directories that a commit holds among or on the way to these."""
    listing = git(
        repo, "--literal-pathspecs", "ls-tree", "-t", "-z", "--name-only", "--full-tree",
        commit, "--", *paths,
    ).stdout
    return {os.fsdecode(name) for name in listing.split(b"\0")} | {"."}


def merged_history(repo, commit, named):
    """Map a commit and each of its ancestors to a Merged record, oldest first."""
    history = {}
    rows = git(
        repo, "log", "--topo-order", "--reverse", "--no-show-signature",
        "--format=%H %T %P", commit, "--",
    )
    for row in rows.stdout.decode().splitlines():
        name, tree_id, *before = row.split()
        inherited = [history[parent].contains for parent in before]
        contained = inherited[0] if len(inherited) == 1 else frozenset().union(*inherited)
        if name in named:
            contained |= {name}
        history[name] = Merged(tree_id, before, contained)
    return history


def changed_paths(repo, pairs):
    """Map each pair of tree IDs to the files whose contents or mode differ."""
    pairs = list(dict.fromkeys(pairs))
    output = git(
        repo, "diff-tree", "--stdin", "-r", "-z", "--name-only", "--no-renames",
        "--ignore-submodules=none",
        input="".join(f"{old} {new}\n" for old, new in pairs).encode(),
    ).stdout
    # Git prints each pair ahead of its paths, in the order given.
    paths, end = {}, len(output)
    for old, new in reversed(pairs):
        header = f"{old} {new}\n".encode()
        start = output.rindex(header, 0, end)
        listing = output[start + len(header):end].split(b"\0")
        paths[old, new] = {os.fsdecode(path) for path in listing if path}
        end = start
    return paths


def changed_since(repo, history, evidence):
    """Map each merged commit in evidence to the files touched by commits it lacks.

    Contents can't answer this. Work that undoes a fix, or a merge that discards
    one, leaves an older version, and evidence for that version would count again.
    """
    changed = {name: set() for name in evidence if name in history}
    holders = defaultdict(frozenset)  # The evidence commits that include each commit.
    steps = []
    for name, commit in reversed(history.items()):
        if name in changed:
            holders[name] |= {name}
        lacking = changed.keys() - holders[name]
        for parent in commit.parents:
            holders[parent] = holders[parent] | holders[name] if holders[parent] else holders[name]
            # A merge also differs from a parent by work that the evidence has already.
            stale = lacking if len(commit.parents) == 1 else lacking & history[parent].contains
            if stale:
                steps.append((history[parent].tree, commit.tree, stale))
    paths = changed_paths(repo, [(old, new) for old, new, _ in steps])
    for old, new, stale in steps:
        for name in stale:
            changed[name] |= paths[old, new]
    return changed


def contains(directory, path):
    return directory in {".", path} or path.startswith(directory + "/")


@cache
def parents(path):
    return frozenset(map(str, PurePosixPath(path).parents))


def directories(paths):
    return set().union(*map(parents, paths))


def unread(entries, repo, commit, history, changed, in_scope):
    """List the files and directories that changed since they were read, or never were."""
    current = in_scope(tree(repo, commit))
    expected = dict(code=sorted(current), design=sorted(directories(current)))
    seen = dict(code=set(), design=set())

    inside = dict(code=defaultdict(set), design=defaultdict(set))
    for level, names in expected.items():
        for name in names:
            for folder in {name} | parents(name):
                inside[level][folder].add(name)

    reopened = defaultdict(lambda: dict(code=set(), design=set()))
    for entry in entries:
        if entry["kind"] == "reopen":
            names = reopened[entry["commit"]]
            names["design"] |= directories(entry["paths"])
            for path in entry["paths"]:
                for level in names:
                    names[level] |= inside[level][path]

    @cache
    def outdated(read):
        """Files and directories that need a reader of a later commit."""
        files = in_scope(changed[read])
        names = dict(code=files, design=directories(files))
        for cause, affected in reopened.items():
            if cause not in history[read].contains:
                for level in names:
                    names[level] |= affected[level]
        return names

    for entry in entries:
        # An unmerged branch can hold other versions of what a file depends on.
        if entry["kind"] != "read" or entry["commit"] not in history:
            continue
        level, read = entry["level"], set(entry["paths"])
        if level == "code":
            for folder in read - current:
                read |= inside[level][folder]
        seen[level] |= read - outdated(entry["commit"])[level]
    report = {}
    for level, names in expected.items():
        missing = [name for name in names if name not in seen[level]]
        report[level] = dict(total=len(names), unread=len(missing), next=missing[:LISTED])
    return report


def judge_findings(entries, history):
    states, seen_in = {}, {}

    def fixed(key, fix):
        """Say whether a merged commit changed something after the finding was seen."""
        return (
            fix in history
            and fix != seen_in[key]
            and seen_in[key] in history[fix].contains
            and history[fix].tree != history[history[fix].parents[0]].tree
        )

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
            closed = entry["outcome"] == "refuted" or fixed(key, entry["commit"])
            states[key] = entry["outcome"] if closed else "open"
    return states


def last(entries, matches):
    return max((i for i, e in enumerate(entries) if matches(e)), default=-1)


def judge_gates(entries, repo, commit, current, findings):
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
        fresh = entry["commit"] in current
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


def judge_passes(entries, current, findings):
    """Judge each final reading that no later change has made stale."""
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
        if entry["kind"] != "pass" or entry["commit"] not in current:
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


def folders(repo):
    """Say where a repository's swarms go and list the logs it already has."""
    check_state_location(repo)
    shared = Path(os.fsdecode(git(
        repo, "rev-parse", "--path-format=absolute", "--git-common-dir"
    ).stdout.rstrip(b"\n"))).resolve()
    # Every worktree shares this directory, and other repositories can share its name.
    name = shared.parent.name if shared.name == ".git" else shared.name
    folder = state_root() / "swarms" / f"{name}-{hashlib.sha256(os.fsencode(shared)).hexdigest()[:8]}"
    # The first swarms kept their logs in the Git directory.
    logs = [log for home in (folder, shared / "swarm") for log in sorted(home.glob("*/log.jsonl"))]
    return dict(folder=str(folder), logs=list(map(str, logs)))


def swarm(args):
    repo = repo_root(args.repo)
    if args.log is None:
        # Exit code 0 would otherwise tell a caller who forgot the log that the swarm is finished.
        if args.commit is not None:
            raise ValueError("--commit needs the log to judge it by")
        return folders(repo), 0
    commit = git(
        repo, "rev-parse", "--verify", "--end-of-options", f"{args.commit or 'HEAD'}^{{commit}}"
    ).stdout.decode().strip()
    entries, history = read_log(args.log, repo, commit)
    exclusions = [e for e in entries if e["kind"] == "exclude"]
    left_out = [path for e in exclusions for path in e["paths"]]

    def in_scope(paths):
        return {p for p in paths if not any(contains(excluded, p) for excluded in left_out)}

    evidence = {e["commit"] for e in entries if e["kind"] in {"read", "gate", "pass"}}
    changed = changed_since(repo, history, evidence)
    current = {name for name, files in changed.items() if not files}
    coverage = unread(entries, repo, commit, history, changed, in_scope)
    if not coverage["code"]["total"]:
        raise ValueError("The exclusions leave no files for the swarm to read")
    findings = judge_findings(entries, history)
    gates = judge_gates(entries, repo, commit, current, findings)
    passes = judge_passes(entries, current, findings)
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
    parser.add_argument(
        "log", type=Path, nargs="?",
        help="JSON Lines log of the swarm's evidence. Leave it out to see where this "
        "repository's swarms are kept and which logs exist",
    )
    parser.add_argument(
        "--repo", default=".", help="checkout or path inside it (default current directory)"
    )
    parser.add_argument(
        "--commit", help="commit to judge (default HEAD)"
    )
    parser.set_defaults(action=swarm)
