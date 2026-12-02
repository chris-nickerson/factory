from collections import deque
import hashlib
from html import escape
from itertools import count, islice
import json
import os
from pathlib import Path
import re
from shutil import copy2
import stat
from string import Template
from tempfile import NamedTemporaryFile, TemporaryDirectory
from uuid import uuid4

from workspace import ensure_visible_index, git, repo_root, state_root, workspace_lock


MAX_CAPTURE_BYTES = 12 * 1024 * 1024
MAX_GUIDE_BYTES = 128 * 1024
DIFF_FLAGS = (
    "--no-color", "--no-ext-diff", "--no-textconv", "--find-renames",
    "--ignore-submodules=none", "--submodule=short", "--unified=3", "--word-diff=none",
    "--output-indicator-new=+", "--output-indicator-old=-", "--output-indicator-context= ",
)
HUNK = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@", re.MULTILINE)
FILE_PATCH = re.compile(r"(?m)^diff --git ")
CHANGE_ID = re.compile(r"change-[1-9][0-9]*")


def read_git(repo, *args, check=True, index_file=None):
    env = {**os.environ, "GIT_NO_LAZY_FETCH": "1"}
    if index_file is not None:
        env["GIT_INDEX_FILE"] = str(index_file)
    return git(
        repo, "--no-pager", "--no-optional-locks", "--no-replace-objects",
        "--literal-pathspecs", "-c", "core.fsmonitor=false", "-c", "diff.suppressBlankEmpty=false", *args,
        check=check, env=env,
    )


def commit(repo, ref):
    return read_git(repo, "rev-parse", "--verify", "--end-of-options", ref + "^{commit}").stdout.decode().strip()


def hunks(patch):
    starts = [match.start() for match in HUNK.finditer(patch)] or [0]
    parts = [patch[a:b] for a, b in zip(starts, starts[1:] + [len(patch)])]
    return [dict(header="" if i else patch[:starts[0]], patch=part) for i, part in enumerate(parts)]


def diff_files(repo, refs, paths, *, overrides=(), index_file=None):
    raw = read_git(
        repo, *overrides, "-c", "diff.autoRefreshIndex=true", "-c", "core.splitIndex=false",
        "diff", "--raw", "-z", "--patch", *DIFF_FLAGS, *refs, "--", *paths,
        index_file=index_file,
    ).stdout
    if len(raw) > MAX_CAPTURE_BYTES:
        raise ValueError("The diff is too large for one walkthrough. Narrow it with --path.")
    if not raw:
        return []
    records, delimiter, patch = raw.partition(b"\0\0")
    if not delimiter:
        raise ValueError("Git did not return the expected diff inventory and patch.")
    chunks = iter(FILE_PATCH.split(os.fsdecode(patch))[1:])
    fields = iter(records.split(b"\0"))
    files = []
    for metadata in fields:
        status = metadata.split()[-1][:1].decode()
        old_path = os.fsdecode(next(fields))
        path = os.fsdecode(next(fields)) if status in ("R", "C") else old_path
        expected = 2 if status == "T" else 1
        patches = ["diff --git " + chunk for chunk in islice(chunks, expected)]
        if len(patches) != expected:
            raise ValueError("Git's diff inventory did not match its patches.")
        entries = [hunk for patch in patches for hunk in hunks(patch)]
        files.append(dict(path=path, old_path=old_path, status=status, hunks=entries))
    if next(chunks, None) is not None:
        raise ValueError("Git's diff inventory did not match its patches.")
    return files


def untracked_files(repo, paths, selected, overrides, index_file):
    candidates = read_git(
        repo, "ls-files", "-z", "--others", "--exclude-standard", "--", *paths, index_file=index_file,
    ).stdout
    omitted = [os.fsdecode(path) for path in candidates.split(b"\0") if path]
    unknown = set(selected) - set(omitted)
    if unknown:
        raise ValueError(f"Expected unignored, untracked files in scope: {sorted(unknown)!r}")
    files = []
    for name in dict.fromkeys(selected):
        source = repo / name
        mode = source.lstat().st_mode
        if source.parent.resolve() != source.parent or not (stat.S_ISREG(mode) or stat.S_ISLNK(mode)):
            raise ValueError(f"Cannot capture untracked path {name!r} as a regular file or link.")
        result = read_git(
            repo, *overrides, "diff", "--no-index", *DIFF_FLAGS, "--", "/dev/null", "./" + name,
            check=False, index_file=index_file,
        )
        if result.returncode != 1 or not result.stdout.startswith(b"diff --git "):
            raise ValueError(f"Git could not capture untracked file {name!r}.")
        files.append(dict(path=name, old_path=name, status="A", hunks=hunks(os.fsdecode(result.stdout))))
        omitted.remove(name)
    return files, omitted


def disabled_filters(repo):
    result = read_git(
        repo, "config", "--null", "--name-only", "--get-regexp",
        r"^filter\..*\.(clean|process|required)$", check=False,
    )
    if result.returncode not in (0, 1):
        raise ValueError("Git could not list configured content filters.")
    flags = []
    for entry in sorted(set(result.stdout.split(b"\0")) - {b""}):
        key = os.fsdecode(entry)
        if "=" in key:
            raise ValueError(f"Cannot disable Git config key {key!r}. Use a commit comparison.")
        value = "false" if key.endswith(".required") else ""
        flags.extend(("-c", f"{key}={value}"))
    return flags


def working_tree(repo, base, paths, selected):
    overrides = disabled_filters(repo)
    source = repo / os.fsdecode(read_git(repo, "rev-parse", "--git-path", "index").stdout.rstrip(b"\n"))
    with TemporaryDirectory(dir=walkthrough_state(repo)) as folder:
        index_file = Path(folder) / "index"
        if source.exists():
            copy2(source, index_file)
        added, omitted = untracked_files(repo, paths, selected, overrides, index_file)
        tracked = diff_files(repo, [base], paths, overrides=overrides, index_file=index_file)
    return tracked + added, omitted


def json_bytes(value):
    return json.dumps(value, ensure_ascii=True, sort_keys=True).encode()


def digest(capture):
    return hashlib.sha256(json_bytes(capture)).hexdigest()


def checkout_relative(path, repo):
    if path.is_relative_to(repo):
        return path.relative_to(repo)
    if repo.is_dir():
        for ancestor in (path, *path.parents):
            if ancestor.is_dir() and ancestor.samefile(repo):
                return path.relative_to(ancestor)
    return None


def walkthrough_state(repo):
    state = state_root()
    if checkout_relative(state, repo) is not None:
        raise ValueError("FACTORY_STATE_DIR must be outside the source checkout")
    return state


def managed_file(repo, name):
    directory = walkthrough_state(repo) / "walkthroughs"
    if directory.is_symlink():
        raise ValueError("Use a real directory for managed walkthrough storage.")
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    return directory / name


def write_new(path, data, *, temporary_directory=None):
    with NamedTemporaryFile(dir=temporary_directory or path.parent) as temporary:
        temporary.write(data)
        temporary.flush()
        try:
            os.link(temporary.name, path)
        except FileExistsError:
            raise ValueError(f"Choose a new output path. Already exists: {path}") from None


def capture(args):
    repo = repo_root(args.repo)
    walkthrough_state(repo)
    base = commit(repo, args.base or "HEAD")
    if args.head:
        if args.include_untracked:
            raise ValueError("--include-untracked applies only to working-tree captures.")
        head = commit(repo, args.head)
        result = read_git(repo, "merge-base", base, head, check=False)
        if result.returncode == 1:
            raise ValueError("The base and head have no common Git ancestor.")
        if result.returncode:
            raise ValueError(os.fsdecode(result.stderr).strip() or "Git could not find the merge base.")
        merge_base = result.stdout.decode().strip()
        files, omitted = diff_files(repo, [merge_base, head], args.path), []
    else:
        head, merge_base = None, base
        with workspace_lock(repo):
            ensure_visible_index(repo)
            if read_git(repo, "ls-files", "-u", "-z").stdout:
                raise ValueError("Resolve unmerged paths before capturing a working-tree walkthrough.")
            files, omitted = working_tree(repo, base, args.path, args.include_untracked)
            if (files, omitted) != working_tree(repo, base, args.path, args.include_untracked):
                raise ValueError("The working diff changed during capture. Retry on a stable checkout.")
    if not files:
        raise ValueError("No changes in this comparison. Check the refs and paths, or select untracked files.")
    ids = count(1)
    for file in files:
        for hunk in file["hunks"]:
            hunk["id"] = f"change-{next(ids)}"
    result = dict(
        version=1, repo=str(repo), base=base, compared_base=merge_base, head=head,
        paths=args.path, files=files, omitted_untracked=omitted,
    )
    result["id"] = digest(result)
    data = json_bytes(result)
    if len(data) > MAX_CAPTURE_BYTES:
        raise ValueError("The diff is too large for one walkthrough. Narrow it with --path.")
    path = managed_file(repo, f"capture-{uuid4().hex}.json")
    write_new(path, data)
    return dict(capture=str(path), id=result["id"], files=len(files), omitted_untracked=omitted), 0


def load_object(path, limit):
    with Path(path).open("rb") as stream:
        data = stream.read(limit + 1)
    if len(data) > limit:
        raise ValueError(f"{path} exceeds the walkthrough input size limit.")
    value = json.loads(data)
    if not isinstance(value, dict):
        raise ValueError(f"Expected a JSON object in {path}.")
    return value


def field(obj, name):
    value = obj.get(name) if isinstance(obj, dict) else None
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"Expected nonempty guide text for {name!r}.")
    return value


def html(value):
    return escape(value.encode("utf-8", "backslashreplace").decode())


def inline(value):
    """Escape guide text and show each `name` in backticks as code."""
    return re.sub(r"`([^`\n]+)`", r"<code>\1</code>", html(value))


def blocks(value):
    """Turn a step's text into paragraphs, with ``` fences kept as code blocks."""
    parts = re.split(r"^```[^\n]*\n(.*?)^```[ \t]*$", value, flags=re.M | re.S)
    out = []
    for index, part in enumerate(parts):
        if index % 2:
            out.append(f"<pre><code>{html(part.rstrip(chr(10)))}</code></pre>")
            continue
        out.extend(f"<p>{inline(text.strip())}</p>" for text in re.split(r"\n\s*\n", part) if text.strip())
    return "".join(out)


def file_label(file):
    if file["old_path"] != file["path"]:
        return f'{file["old_path"]} → {file["path"]}'
    return file["path"]


def source_links(item, available, covered, section, *, preview=False):
    references = item.get("references")
    if not isinstance(references, list) or not references:
        raise ValueError("Each step and prediction needs at least one source reference.")
    links = []
    excerpt = ""
    for reference in references:
        key = reference if isinstance(reference, str) else field(reference, "id")
        if key not in available:
            raise ValueError(f"Unknown source reference {key!r}. Use an ID from this capture.")
        file, hunk = available[key]
        label = file_label(file)
        target = key
        side, start = None, None
        match = HUNK.match(hunk["patch"])
        if isinstance(reference, dict):
            side = reference.get("side")
            start, end = reference.get("start"), reference.get("end")
            if not match or side not in ("old", "new"):
                raise ValueError(f"{key}: select the old or new side of a text hunk.")
            first, length = match.groups()[:2] if side == "old" else match.groups()[2:]
            first = int(first)
            last = first + int(length if length is not None else 1) - 1
            if type(start) is not int or type(end) is not int or not first <= start <= end <= last:
                raise ValueError(f"{key}: range must be within the {side} side of this hunk.")
            label = f'{file["old_path"] if side == "old" else file["path"]}:{start}–{end} ({side})'
            target = f"{key}-{side}-{start}"
        elif match:
            label = f"{label} · {match.group(0)}"
        covered.setdefault(key, section)
        if preview and match and not excerpt:
            rows = excerpt_rows(hunk["patch"], side, start)
            excerpt = (
                f'<details class="excerpt"><summary>Show source <code>{html(label)}</code></summary>'
                f'<pre tabindex="0"><code>{diff_lines(rows, numbers=True)}</code></pre>'
                f'<a href="#{target}">Open in full diff</a></details>'
            )
        else:
            links.append(f'<li><a href="#{target}">{html(label)}</a></li>')
    if links:
        excerpt += '<ul class="source-links">' + "".join(links) + "</ul>"
    return excerpt


def diff_rows(patch):
    match = HUNK.match(patch)
    old, new = (int(match[1]), int(match[3])) if match else (0, 0)
    for index, line in enumerate(patch.split("\n")):
        marker = line[:1]
        before = old if match and index and marker in (" ", "-") else None
        after = new if match and index and marker in (" ", "+") else None
        yield line, before, after
        if before is not None:
            old += 1
        if after is not None:
            new += 1


def excerpt_rows(patch, side, start):
    rows = diff_rows(patch)
    lead = deque(maxlen=2)
    for line, old, new in rows:
        if old is None and new is None:
            continue
        if side:
            focus = (old if side == "old" else new) == start
        else:
            focus = line.startswith(("+", "-"))
        if focus:
            return [*lead, (line, old, new), *islice(rows, 9)]
        lead.append((line, old, new))
    return lead


def diff_lines(rows, *, key=None, numbers=False):
    lines = []
    for line, old, new in rows:
        kind = {"+": "add", "-": "remove", "@": "range"}.get(line[:1], "context")
        prefix = ""
        if key and old is not None:
            prefix += f'<span id="{key}-old-{old}"></span>'
        if key and new is not None:
            prefix += f'<span id="{key}-new-{new}"></span>'
        if numbers:
            prefix = (
                f'<span class="line-numbers" aria-hidden="true">{old or ""!s:>5} {new or ""!s:>5} </span>'
            )
        lines.append(f'<span class="{kind}">{prefix}{html(line)}</span>')
    return "\n".join(lines)


def change_map(files, covered):
    folders = {}
    added = removed = 0
    for file_id, file in files:
        folder = file["path"].rpartition("/")[0] or "Repository root"
        hunks = file["hunks"]
        linked = sum(hunk["id"] in covered for hunk in hunks)
        label = file_label(file) if file["old_path"] != file["path"] else file["path"].rpartition("/")[2]
        folders.setdefault(folder, []).append(
            f'<li><a href="#{file_id}-content"><code>{html(label)}</code></a> '
            f'<span>{linked} of {len(hunks)} linked</span></li>'
        )
        for hunk in hunks:
            for line, old, new in diff_rows(hunk["patch"]):
                added += new is not None and line.startswith("+")
                removed += old is not None and line.startswith("-")
    groups = "".join(
        f'<h4><code>{html(folder)}</code></h4><ul>{"".join(items)}</ul>'
        for folder, items in folders.items()
    )
    return added, removed, groups


def diff_cards(files, covered):
    cards = []
    for file_id, file in files:
        changes = []
        for hunk in file["hunks"]:
            key = hunk["id"]
            note = f'<a href="#{covered[key]}">Go to guide</a>' if key in covered else "Additional change"
            header = html(hunk["header"])
            changes.append(
                f'<div id="{key}" class="hunk"><p>{note} · {key}</p>'
                f'<pre tabindex="0"><code>{header}{diff_lines(diff_rows(hunk["patch"]), key=key)}</code></pre></div>'
            )
        status = file["status"]
        label = {
            "A": "Added", "C": "Copied", "D": "Deleted", "M": "Modified",
            "R": "Renamed", "T": "Type changed",
        }.get(status, status)
        cards.append(
            f'<details id="{file_id}" class="file"><summary><code>{html(file_label(file))}</code> '
            f'<span>{html(label)}</span></summary>'
            f'<div id="{file_id}-content" class="file-body">{"".join(changes)}</div></details>'
        )
    return "".join(cards)


def document(capture, guide):
    available = {hunk["id"]: (file, hunk) for file in capture["files"] for hunk in file["hunks"]}
    if any(not CHANGE_ID.fullmatch(key) for key in available):
        raise ValueError("The capture contains an invalid change ID.")
    steps = guide.get("steps")
    if not isinstance(steps, list) or not steps:
        raise ValueError("The guide needs at least one walkthrough step.")
    covered = {}
    sections = []
    step_links = []
    for number, step in enumerate(steps, 1):
        section = f"step-{number}"
        title, explanation = inline(field(step, "title")), blocks(field(step, "explanation"))
        links = source_links(step, available, covered, section, preview=True)
        sections.append(f'<article id="{section}"><h3>{title}</h3>{explanation}{links}</article>')
        step_links.append(f'<li><a href="#{section}">{title}</a></li>')
    example = guide.get("example")
    prediction = guide.get("prediction")
    question, answer = inline(field(prediction, "question")), inline(field(prediction, "answer"))
    answer_links = source_links(prediction, available, covered, "prediction")
    files = [(f"file-{number}", file) for number, file in enumerate(capture["files"], 1)]
    added, removed, file_groups = change_map(files, covered)
    omitted = capture["omitted_untracked"]
    extra = [
        f'<li><a href="#{key}">{html(file_label(file))} · {key}</a></li>'
        for key, (file, _) in available.items() if key not in covered
    ]
    extra_links = ""
    if extra:
        count = len(extra)
        label = "1 entry outside the guide" if count == 1 else f"{count} entries outside the guide"
        extra_links = (
            f'<details class="additional"><summary>{label}</summary>'
            '<ul class="source-links">' + "".join(extra) + "</ul></details>"
        )
    head = capture["head"]
    revision = f'{capture["compared_base"]} → {head or "working tree"}'
    if capture["base"] != capture["compared_base"]:
        revision += f' (requested base {capture["base"]})'
    scope = "Merge base to commit" if head else "Net diff to working tree"
    if capture["paths"]:
        scope += " · Selected paths: " + ", ".join(capture["paths"])
    template = Template(Path(__file__).with_name("walkthrough.html").read_text(encoding="utf-8"))
    return template.substitute(
        title=inline(field(guide, "title")), tab_title=html(re.sub(r"`([^`\n]+)`", r"\1", field(guide, "title"))),
        summary=inline(field(guide, "summary")),
        scenario=inline(field(example, "scenario")), before=inline(field(example, "before")),
        after=inline(field(example, "after")), basis=inline(field(example, "basis")),
        steps="".join(sections), question=question, answer=answer, answer_links=answer_links,
        file_count=len(files), total=len(available), covered=len(covered),
        added=added, removed=removed, file_groups=file_groups, step_links="".join(step_links),
        files=diff_cards(files, covered), scope=html(scope), revision=html(revision),
        capture_id=capture["id"], omitted=len(omitted),
        extra=extra_links,
    )


def render(args):
    saved = load_object(args.capture, MAX_CAPTURE_BYTES)
    capture_id = saved.pop("id", None)
    if saved.get("version") != 1 or capture_id != digest(saved):
        raise ValueError("Capture identity or format is invalid. Capture the comparison again.")
    saved["id"] = capture_id
    guide = load_object(args.guide, MAX_GUIDE_BYTES)
    if guide.get("capture") != capture_id:
        raise ValueError("The guide belongs to a different capture. Use that capture or rewrite the guide.")
    repo = Path(saved["repo"])
    data = document(saved, guide).encode("utf-8")
    if args.output:
        requested = Path(args.output).expanduser()
        path = requested.parent.resolve(strict=True) / requested.name
        export(repo, path, data)
    else:
        path = managed_file(repo, f"walkthrough-{uuid4().hex}.html")
        write_new(path, data)
    return dict(html=str(path), capture=capture_id), 0


def export(repo, path, data):
    relative = checkout_relative(path, repo)
    if relative is None:
        write_new(path, data)
        return
    walkthrough_state(repo)
    with workspace_lock(repo):
        result = git(repo, "-c", "core.fsmonitor=false", "check-ignore", "-q", "--", "./" + relative.as_posix(), check=False)
        if result.returncode or relative == Path(".") or relative.parts[0].lower() == ".git":
            raise ValueError("Export outside the source checkout or to a Git-ignored destination.")
        git_directory = read_git(repo, "rev-parse", "--absolute-git-dir").stdout
        write_new(path, data, temporary_directory=Path(os.fsdecode(git_directory.rstrip(b"\n"))))


def register(subparsers):
    parser = subparsers.add_parser("walkthrough", help="Capture a Git diff and render an offline HTML explanation")
    actions = parser.add_subparsers(dest="walkthrough_action", required=True)
    source = actions.add_parser("capture", help="Freeze a comparison and assign IDs to its changes")
    source.add_argument("--repo", default=".", help="target checkout (default current directory)")
    source.add_argument("--base", help="base ref (default HEAD)")
    source.add_argument("--head", help="compare the merge base to this commit instead of reading the working tree")
    source.add_argument("--path", action="append", default=[], help="literal repository-relative path to include; repeat for more")
    source.add_argument(
        "--include-untracked", action="append", default=[], metavar="PATH",
        help="untracked file to include; repeat for more",
    )
    source.set_defaults(action=capture)

    page = actions.add_parser("render", help="Check guide references and write a standalone HTML file")
    page.add_argument("--capture", required=True, help="captured comparison JSON")
    page.add_argument("--guide", required=True, help="guide JSON bound to the capture")
    page.add_argument("--output", help="export to a new file outside the checkout or in an ignored path")
    page.set_defaults(action=render)
