"""Human progress for a local delivery, derived from published Factory records."""

import fcntl
import json
import re
import time
import uuid
from datetime import datetime
from pathlib import Path

from supervision import _gone
from workspace import check_state_location, repo_root, snapshot, state_root, write_json


def read(path):
    return json.loads(path.read_text())


def brief(text, size=230):
    line = " ".join("".join(c if c.isprintable() else " " for c in str(text)).split())
    return line if len(line) <= size else line[: size - 1].rstrip() + "…"


def excerpt(text):
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    for line in lines:
        if line.lstrip("*# ").lower().startswith("tradeoff"):
            return brief(line)
    return brief(" ".join(lines))


def row(path, work, detail, *, at=None, attention="", context=""):
    return dict(
        at=path.stat().st_mtime if at is None else at,
        work=work,
        detail=detail,
        evidence=str(path),
        attention=attention,
        context=context,
    )


def call(path, work, *, opening=False, summary=False):
    if path.exists():
        record = read(path)
        status = record["status"]
        detail = {
            "starting": "Launch recorded",
            "running": "Last recorded running",
            "success": "Returned",
        }.get(status, status)
        attention = ""
        if status in {"starting", "running"} and _gone(record.get("coordinator_pid")):
            detail = "Coordinator gone · termination unconfirmed"
            attention = "Inspect the interrupted call"
        error = record.get("error", "")
        yield row(
            path,
            work,
            f"{detail} · {record['provider']} {error}".strip(),
            attention=attention,
        )
        if status == "success" and (opening or summary) and record.get("text"):
            yield row(
                path,
                work,
                excerpt(record["text"]),
                context="Position" if opening else "",
            )


def consensus(folder, data):
    import dialogue

    yield row(
        folder / "run.json",
        "Design question" if data["mode"] == "design" else "Diagnosis question",
        data["task"],
        context="Question",
    )
    for receipt in folder.glob("*/attempt-*/call/receipt.json"):
        attempt = receipt.parents[1]
        yield from call(
            receipt,
            f"{attempt.parent.name} · {attempt.name}",
            opening=attempt.parent.name.startswith("opening-"),
        )
    turns = dialogue._turns(folder)
    for turn in turns:
        path = folder / turn["id"]
        if turn["accept"]:
            detail = f"Accepted {turn['accept']}"
            if turn["actor"] == "b":
                detail += " · awaiting A’s acknowledgment"
        else:
            detail = f"{turn['status']} · {excerpt(turn['text'])}"
        yield row(
            path,
            f"Participant {turn['actor'].upper()}",
            detail,
            context="" if turn["accept"] else "Position",
        )
    # A peer can accept a proposal one turn before the run reaches agreement.
    view = dialogue._view(folder, turns=turns)
    if view["status"] == "confirmed":
        yield row(
            folder / view["proposal"],
            "Confirmed decision",
            brief(view["decision"]),
            context="Decision",
            at=(folder / turns[-1]["id"]).stat().st_mtime,
        )
    elif view["status"] == "unresolved":
        yield row(
            folder / turns[-1]["id"],
            "Consensus stopped",
            view["reason"],
            attention="Coordinator must settle the unresolved choice",
        )
    elif (folder / "blocker.json").exists():
        path = folder / "blocker.json"
        yield row(
            path,
            "Consensus blocked",
            read(path)["reason"],
            attention="Inspect the blocker before resuming",
        )


def evidence(folder, data):
    path = folder / "state.json"
    latest = {item["id"]: index for index, item in enumerate(data["attempts"], 1)}
    for index, item in enumerate(data["attempts"], 1):
        log = folder / item["log"]
        claim = item["id"]
        detail = f"{item['status']} · {data['claims'][claim]['expect']}"
        if item.get("reason"):
            detail += " · " + item["reason"]
        yield row(
            log if log.exists() else path,
            f"Check {index} · {claim}",
            detail,
            at=item.get("finished", item["started"]),
            attention=f"Inspect {claim}"
            if item["status"] in {"FAIL", "BLOCKED"} and latest[claim] == index
            else "",
        )
        process = log.with_name(log.name + ".process.json")
        if item["status"] == "PENDING" and process.exists():
            worker = read(process)
            detail = worker.get("reason") or f"Last recorded {worker['status']}"
            yield row(
                process,
                f"Check {index} · {claim}",
                detail,
                attention=f"Inspect {claim}"
                if latest[claim] == index and worker["status"] in {"BLOCKED", "FAIL"}
                else "",
            )
    for index, item in enumerate(data["reviews"], 1):
        report = folder / item["report"] if item.get("report") else path
        detail = item.get("reason") or (
            excerpt(report.read_text())
            if report != path and report.exists()
            else ", ".join(data["paths"]) or "full checkout"
        )
        if item.get("call"):
            yield from call(folder / item["call"] / "receipt.json", f"Reviewer {index}")
        yield row(
            report if report.exists() else path,
            f"Review {index} · {item['status']}",
            detail,
            at=item.get(
                "finished",
                item.get(
                    "started",
                    report.stat().st_mtime if report.exists() else path.stat().st_mtime,
                ),
            ),
            attention="Inspect the review"
            if index == len(data["reviews"])
            and item["status"] in {"FINDINGS", "BLOCKED"}
            else "",
        )


def simplification(folder, data):
    path = folder / "state.json"
    for item in data["rounds"]:
        work = f"Simplify {item['number']}/{data.get('target_rounds', 3)}"
        for entry in item["calls"]:
            receipt = folder / entry["name"] / "receipt.json"
            yield from call(
                receipt,
                f"{work} · {entry['kind']} · {entry['name']}",
                summary=entry["kind"] != "assess",
            )
        for attempt in item.get("check_history", []):
            for check in attempt["checks"]:
                log = folder / check["log"]
                yield row(
                    log if log.exists() else path,
                    work,
                    f"{check['outcome']} · {' '.join(check['argv'])}",
                )
        if "output" in item:
            yield row(
                path, work, f"Checkpoint {item['output']}", at=item.get("finished")
            )
    phase = data["rounds"][-1]["phase"] if data["rounds"] else "created"
    yield row(
        path,
        "Simplification",
        f"{data['status']} · {phase} · {', '.join(data['allow'])}",
    )
    stop = folder / "blocker.json"
    if stop.exists():
        yield row(
            stop,
            "Simplification stopped",
            read(stop)["reason"],
            attention="Inspect the stopped round",
        )


SOURCES = {
    "consensus": ("consensus", "run.json", consensus),
    "checks": ("runs", "state.json", evidence),
    "simplify": ("simplify", "state.json", simplification),
}


def folder_for(name):
    if not re.fullmatch("[a-f0-9]{32}", name):
        raise ValueError("Expected a delivery ID")
    return state_root() / "deliveries" / name


def mutate(name, change):
    folder = folder_for(name)
    with (folder / "lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        path = folder / "delivery.json"
        data = read(path)
        change(data)
        write_json(path, data)


def link(name, kind, folder):
    if not name:
        return
    meta = read(folder / SOURCES[kind][1])

    def add(data):
        if meta["repo"] != data["repo"]:
            raise ValueError("Run belongs to another worktree")
        entry = [kind, folder.name]
        if entry not in data["runs"]:
            data["runs"].append(entry)

    mutate(name, add)


def source_path(kind, run):
    if str(uuid.UUID(run)) != run and uuid.UUID(run).hex != run:
        raise ValueError("Expected a Factory run ID")
    return state_root() / SOURCES[kind][0] / run


def entries(path, data, verify):
    yield row(path, "Delivery opened", data["task"], at=data["started"])
    subject = None
    if verify and data["notes"] and Path(data["repo"]).is_dir():
        subject = snapshot(data["repo"])
    for note in data["notes"]:
        freshness = (
            "subject unchecked"
            if subject is None
            else (
                "subject matches" if subject == note["subject"] else "earlier workspace"
            )
        )
        yield dict(
            at=note["at"],
            work=note["work"],
            detail=f"Coordinator · {note['detail']} ({freshness})",
            evidence=note["evidence"],
            attention=note["attention"] if note == data["notes"][-1] else "",
        )
    for kind, run in data["runs"]:
        folder = source_path(kind, run)
        _, filename, reader = SOURCES[kind]
        try:
            yield from reader(folder, read(folder / filename))
        except (OSError, ValueError, RuntimeError, KeyError) as exc:
            yield row(
                path,
                kind,
                f"Evidence unavailable · {exc}",
                at=path.stat().st_mtime,
                attention="Inspect the linked run",
            )


def stamp(seconds):
    return datetime.fromtimestamp(seconds).astimezone().strftime("%Y-%m-%d %H:%M:%S %Z")


def render(rows, history):
    last = rows[-1]
    print(f"Last observation · {brief(last['work'])} · {brief(last['detail'])}")
    print(
        f"{stamp(last['at'])} · {max(0, int(time.time() - last['at']))}s since recorded"
    )
    attention = list(
        dict.fromkeys(brief(r["attention"]) for r in rows if r["attention"])
    )
    print(
        "Attention · " + (" / ".join(attention) if attention else "No action recorded")
    )
    context = {r["context"]: r for r in rows if r.get("context")}
    for label, r in context.items():
        print(f"{label} · {brief(r['work'])} · {brief(r['detail'])}")
    print("Changes")
    for r in history:
        print(
            f"  {stamp(r['at'])}  {brief(r['work'])} · {brief(r['detail'])}\n    {brief(r['evidence'], 1024)}"
        )
    print(flush=True)


def handle(args):
    root = state_root() / "deliveries"
    action = args.delivery_action
    if action == "open":
        repo = repo_root(args.repo)
        check_state_location(repo)
        folder = folder_for(uuid.uuid4().hex)
        folder.mkdir(mode=0o700, parents=True)
        write_json(
            folder / "delivery.json",
            dict(
                task=args.task, repo=str(repo), started=time.time(), runs=[], notes=[]
            ),
        )
        print(folder.name)
        return 0
    if action == "note":

        def append(data):
            data["notes"].append(
                dict(
                    work=args.work,
                    detail=args.detail,
                    evidence=args.evidence,
                    attention=args.attention,
                    at=time.time(),
                    subject=snapshot(data["repo"]),
                )
            )

        mutate(args.id, append)
        return 0
    if action == "link":
        link(args.id, args.kind, source_path(args.kind, args.run))
        return 0
    if not args.id:
        print(f"Deliveries in {root}")
        for path in sorted(
            root.glob("*/delivery.json"), key=lambda p: p.stat().st_mtime, reverse=True
        ):
            data = read(path)
            print(f"{path.parent.name}  {brief(data['task'])}  {brief(data['repo'])}")
        return 0
    if args.since and args.history:
        raise ValueError("Choose --since or --history")
    since = datetime.fromisoformat(args.since).timestamp() if args.since else None
    path = folder_for(args.id) / "delivery.json"
    previous = []
    try:
        while True:
            data = read(path)
            rows = sorted(entries(path, data, not args.follow), key=lambda r: r["at"])
            if not previous:
                print(f"{brief(data['task'])} · {brief(data['repo'])}")
            if rows != previous:
                changes = [r for r in rows if r not in previous] if previous else rows
                if not previous:
                    if since is not None:
                        changes = [r for r in changes if r["at"] >= since]
                    elif not args.history:
                        changes = changes[-4:]
                render(rows, changes)
            if not args.follow:
                break
            previous = rows
            time.sleep(2)
    except KeyboardInterrupt:
        return 0
    if args.unlinked:
        for kind, (directory, filename, _) in SOURCES.items():
            for candidate in (state_root() / directory).glob(f"*/{filename}"):
                if [kind, candidate.parent.name] not in data["runs"] and read(
                    candidate
                ).get("repo") == data["repo"]:
                    print(f"Unlinked candidate · {kind} {candidate.parent.name}")
    return 0


def register(sub):
    p = sub.add_parser("delivery", help="Follow work across linked Factory runs")
    actions = p.add_subparsers(dest="delivery_action", required=True)
    start = actions.add_parser("open", help="Create a local delivery and print its ID")
    start.add_argument("--repo", default=".")
    start.add_argument("--task", required=True)
    note = actions.add_parser(
        "note", help="Record a coordinator observation and its source"
    )
    note.add_argument("id")
    for key in ("work", "detail", "evidence"):
        note.add_argument("--" + key, required=True)
    note.add_argument("--attention", default="")
    attach = actions.add_parser(
        "link", help="Attach an existing run from this worktree"
    )
    attach.add_argument("id")
    attach.add_argument("kind", choices=SOURCES)
    attach.add_argument("run")
    status = actions.add_parser(
        "status", help="List deliveries or show recorded progress"
    )
    status.add_argument("id", nargs="?")
    status.add_argument(
        "--since", help="Show changes since an ISO date/time (local time by default)"
    )
    status.add_argument(
        "--follow", action="store_true", help="Print new observations until interrupted"
    )
    status.add_argument(
        "--history", action="store_true", help="Show all recorded changes"
    )
    status.add_argument(
        "--unlinked",
        action="store_true",
        help="Also list candidate runs from this worktree",
    )
    p.set_defaults(func=handle)
