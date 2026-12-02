"""Human progress for a local delivery, derived from published Factory records."""

import fcntl
import json
import re
import subprocess
import time
import uuid
from datetime import datetime
from pathlib import Path

import dialogue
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


def call(path, work, *, active, opening=False, summary=False):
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
            if active:
                attention = "Inspect the interrupted call"
        if active and status == "failed":
            attention = "Inspect the failed call before resuming"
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
    yield row(
        folder / "run.json",
        "Design question" if data["mode"] == "design" else "Diagnosis question",
        data["task"],
        context="Question",
    )
    turns = dialogue._turns(folder)
    for step in sorted(folder.iterdir()):
        receipts = (
            sorted(step.glob("attempt-*/call/receipt.json")) if step.is_dir() else []
        )
        for receipt in receipts:
            opening = step.name.startswith("opening-")
            number = step.name.rsplit("-", 1)[-1]
            pending = (
                not turns if opening else number.isdigit() and int(number) > len(turns)
            )
            yield from call(
                receipt,
                f"{step.name} · {receipt.parents[1].name}",
                active=pending and receipt == receipts[-1],
                opening=opening,
            )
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


FAILED = {"FAIL", "BLOCKED"}


def evidence(folder, data):
    path = folder / "state.json"
    latest = {item["id"]: index for index, item in enumerate(data["attempts"], 1)}
    for index, item in enumerate(data["attempts"], 1):
        claim = item["id"]
        work = f"Check {index} · {claim}"
        inspect = f"Inspect {claim}" if latest[claim] == index else ""
        log = folder / item["log"]
        detail = f"{item['status']} · {data['claims'][claim]['expect']}"
        if item.get("reason"):
            detail += " · " + item["reason"]
        yield row(
            log if log.exists() else path,
            work,
            detail,
            at=item.get("finished", item["started"]),
            attention=inspect if item["status"] in FAILED else "",
        )
        # A cancelled coordinator leaves the attempt PENDING after its supervisor records the outcome.
        process = log.with_name(log.name + ".process.json")
        if item["status"] == "PENDING" and process.exists():
            worker = read(process)
            yield row(
                process,
                work,
                worker.get("reason") or f"Last recorded {worker['status']}",
                attention=inspect if worker["status"] in FAILED else "",
            )
    for index, item in enumerate(data["reviews"], 1):
        if item.get("call"):
            yield from call(
                folder / item["call"] / "receipt.json",
                f"Reviewer {index}",
                active=index == len(data["reviews"]) and item["status"] == "PENDING",
            )
        report = folder / item["report"] if item.get("report") else None
        source = report if report and report.exists() else path
        detail = item.get("reason") or (
            excerpt(report.read_text())
            if source is report
            else ", ".join(data["paths"]) or "full checkout"
        )
        yield row(
            source,
            f"Review {index} · {item['status']}",
            detail,
            at=item.get("finished", item.get("started")),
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
                active=item is data["rounds"][-1]
                and item["phase"] == "calling"
                and entry is item["calls"][-1]
                and data["status"] == "active",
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
        if item["phase"] == "checks" and data["status"] == "active":
            recorded = {
                check["log"]
                for attempt in item.get("check_history", [])
                for check in attempt["checks"]
            }
            receipts = sorted(
                folder.glob(f"r{item['number']}-*-check-*.log.process.json"),
                key=lambda path: path.stat().st_mtime,
            )
            for receipt in receipts:
                if receipt.name.removesuffix(".process.json") not in recorded:
                    worker = read(receipt)
                    yield row(
                        receipt,
                        work,
                        f"Last recorded {worker['status']} · {' '.join(worker['argv'])} {worker.get('reason', '')}".strip(),
                        attention="Inspect the stopped check before resuming"
                        if worker["status"] in FAILED and receipt == receipts[-1]
                        else "",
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
    if data["status"] == "active" and stop.exists():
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


def check_repo(name, repo):
    if name and read(folder_for(name) / "delivery.json")["repo"] != str(repo):
        raise ValueError("Run belongs to another worktree")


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
    parsed = uuid.UUID(run)
    if run not in {str(parsed), parsed.hex}:
        raise ValueError("Expected a Factory run ID")
    return state_root() / SOURCES[kind][0] / run


def entries(path, data, verify):
    yield row(path, "Delivery opened", data["task"], at=data["started"])
    subject = None
    if verify and data["notes"] and Path(data["repo"]).is_dir():
        try:
            subject = snapshot(data["repo"])
        except (ValueError, OSError, subprocess.CalledProcessError):
            pass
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
            attention=note["attention"] if note is data["notes"][-1] else "",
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


def render(rows, changes):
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
    for r in changes:
        print(
            f"  {stamp(r['at'])}  {brief(r['work'])} · {brief(r['detail'])}\n    {brief(r['evidence'], 1024)}"
        )
    print(flush=True)


def open_delivery(args):
    repo = repo_root(args.repo)
    check_state_location(repo)
    folder = folder_for(uuid.uuid4().hex)
    folder.mkdir(mode=0o700, parents=True)
    write_json(
        folder / "delivery.json",
        dict(task=args.task, repo=str(repo), started=time.time(), runs=[], notes=[]),
    )
    print(folder.name)
    return 0


def note(args):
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


def link_run(args):
    link(args.id, args.kind, source_path(args.kind, args.run))
    return 0


def status(args):
    if not args.id:
        root = state_root() / "deliveries"
        print(f"Deliveries in {root}")
        for path in sorted(
            root.glob("*/delivery.json"), key=lambda p: p.stat().st_mtime, reverse=True
        ):
            data = read(path)
            print(f"{path.parent.name}  {brief(data['task'])}  {brief(data['repo'])}")
        return 0
    since = datetime.fromisoformat(args.since).timestamp() if args.since else None
    path = folder_for(args.id) / "delivery.json"
    verify = not (args.follow or args.recorded)
    previous = None
    try:
        while True:
            data = read(path)
            rows = sorted(entries(path, data, verify), key=lambda r: r["at"])
            if previous is None:
                print(f"{brief(data['task'])} · {brief(data['repo'])}")
                changes = rows
                if since is not None:
                    changes = [r for r in rows if r["at"] >= since]
                elif not args.history:
                    changes = rows[-4:]
                render(rows, changes)
            elif rows != previous:
                render(rows, [r for r in rows if r not in previous])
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
    start.set_defaults(func=open_delivery)
    record = actions.add_parser(
        "note", help="Record a coordinator observation and its source"
    )
    record.add_argument("id")
    for key in ("work", "detail", "evidence"):
        record.add_argument("--" + key, required=True)
    record.add_argument("--attention", default="")
    record.set_defaults(func=note)
    attach = actions.add_parser(
        "link", help="Attach an existing run from this worktree"
    )
    attach.add_argument("id")
    attach.add_argument("kind", choices=SOURCES)
    attach.add_argument("run")
    attach.set_defaults(func=link_run)
    view = actions.add_parser(
        "status", help="List deliveries or show recorded progress"
    )
    view.add_argument("id", nargs="?")
    window = view.add_mutually_exclusive_group()
    window.add_argument(
        "--since", help="Show changes since an ISO date/time (local time by default)"
    )
    window.add_argument(
        "--history", action="store_true", help="Show all recorded changes"
    )
    view.add_argument(
        "--recorded", action="store_true", help="Read saved progress without fingerprinting the worktree"
    )
    view.add_argument(
        "--follow", action="store_true", help="Print new observations until interrupted"
    )
    view.add_argument(
        "--unlinked",
        action="store_true",
        help="Also list candidate runs from this worktree",
    )
    view.set_defaults(func=status)
