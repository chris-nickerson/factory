import base64
from difflib import SequenceMatcher
from functools import cached_property
import hashlib
from html import escape
from itertools import count, cycle, islice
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
INLINE_CODE = re.compile(r"`([^`\n]+)`")
CODE_FENCE = re.compile(r"^```[^\n]*\n(.*?)^```[ \t]*$", re.M | re.S)
TOKEN = re.compile(r"\w+|\s+|[^\w\s]")
DEFINITION = re.compile(
    r"\s*(?:(?:export|default|pub(?:\([^)]*\))?|public|private|protected|internal|static|async|abstract|final|override|unsafe)\s+)*"
    r"(def|class|function|func|fn|struct|interface|enum|trait|impl|module|type)\s+(?:\([^)]*\)\s*)?([A-Za-z_$][\w$.]*)"
)
CALLABLE = {"def", "function", "func", "fn"}
PROSE_SUFFIXES = (".md", ".markdown", ".mdx")
METADATA = (
    "new file mode", "deleted file mode", "old mode", "new mode", "rename from", "rename to",
    "copy from", "copy to", "similarity index", "dissimilarity index", "Binary files",
)
STATUS = {"A": "Added", "C": "Copied", "D": "Deleted", "M": "Modified", "R": "Renamed", "T": "Type changed"}
HUE_COUNT = 8
EXCERPT_CONTEXT = 3
MAX_EXCERPT_ROWS = 40
OPEN_FILES_UP_TO = 400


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


def optional_field(obj, name):
    return field(obj, name) if name in obj else None


def optional_list(obj, name):
    value = obj.get(name, [])
    if not isinstance(value, list):
        raise ValueError(f"Expected a list for {name!r}.")
    return value


def html(value):
    return escape(value.encode("utf-8", "backslashreplace").decode())


def file_label(file):
    if file["old_path"] != file["path"]:
        return f'{file["old_path"]} → {file["path"]}'
    return file["path"]


def path_html(path):
    folder, _, name = path.rpartition("/")
    folder = f'<span class="dir">{html(folder)}/</span>' if folder else ""
    return f'<span class="path">{folder}<b>{html(name)}</b></span>'


class Glossary:
    """Marks the first use of each guide term in a passage with its meaning."""

    def __init__(self, terms):
        self.entries = [(field(entry, "term").strip(), field(entry, "meaning")) for entry in terms]
        self.meanings = {term.casefold(): meaning for term, meaning in self.entries}
        names = sorted(self.meanings, key=len, reverse=True)
        self.pattern = names and re.compile(r"(?<![\w-])(" + "|".join(map(re.escape, names)) + r")(?![\w-])", re.I)
        self.tips = count(1)

    def mark(self, text, seen):
        if not self.pattern:
            return html(text)
        parts, last = [], 0
        for match in self.pattern.finditer(text):
            key = match[1].casefold()
            if key in seen:
                continue
            seen.add(key)
            tip = f"term-{next(self.tips)}"
            parts += [
                html(text[last:match.start()]),
                f'<span class="term" tabindex="0" aria-describedby="{tip}">{html(match[1])}'
                f'<span class="tip" id="{tip}" role="tooltip">{html(self.meanings[key])}</span></span>',
            ]
            last = match.end()
        return "".join(parts) + html(text[last:])


def inline(text, glossary=None, seen=None):
    """Plain guide text, with `backticks` shown as code and glossary terms explained on hover."""
    seen = set() if seen is None else seen
    return "".join(
        f"<code>{html(part)}</code>" if odd else (glossary.mark(part, seen) if glossary else html(part))
        for odd, part in zip(cycle((False, True)), INLINE_CODE.split(text))
    )


def prose(text, glossary=None):
    """Paragraphs separated by blank lines, with ``` fences kept as code blocks."""
    seen, out = set(), []
    for odd, part in zip(cycle((False, True)), CODE_FENCE.split(text)):
        if odd:
            out.append(f"<pre><code>{html(part.rstrip(chr(10)))}</code></pre>")
        else:
            out.extend(f"<p>{inline(block, glossary, seen)}</p>" for block in re.split(r"\n\s*\n", part.strip()) if block)
    return "".join(out)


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


def is_prose(file):
    return file["path"].lower().endswith(PROSE_SUFFIXES)


def definition(text, prose_file):
    if prose_file:
        heading = re.match(r"#{1,6}\s+(.+)", text)
        return heading and "§ " + shorten(heading[1].strip(), 48)
    found = DEFINITION.match(text)
    return found and found[2] + ("()" if found[1] in CALLABLE else "")


def shorten(text, limit):
    return text if len(text) <= limit else text[:limit - 1].rstrip() + "…"


def enclosing(prose_file, rows, index, column):
    """Name the definition or heading around a row, using lines in the hunk and then Git's hunk context."""
    text = rows[index][0][1:]
    indent = len(text) - len(text.lstrip())
    for position in range(index, 0, -1):
        line = rows[position][0][1:]
        if rows[position][column] is None:
            continue
        name = definition(line, prose_file)
        if name and (position == index or prose_file or len(line) - len(line.lstrip()) < indent):
            return name
    return definition(rows[0][0].split("@@", 2)[-1].strip(), prose_file)


def word_changes(rows):
    """Highlight the changed words in a removed line and the added line that replaces it."""
    marked = {}
    index = 1
    while index < len(rows):
        if not rows[index][0].startswith("-"):
            index += 1
            continue
        removed = index
        while index < len(rows) and rows[index][0].startswith("-"):
            index += 1
        added = index
        while index < len(rows) and rows[index][0].startswith("+"):
            index += 1
        for before, after in zip(range(removed, added), range(added, index)):
            old, new = (TOKEN.findall(rows[row][0][1:]) for row in (before, after))
            if len(old) + len(new) > 600:
                continue
            matcher = SequenceMatcher(None, old, new, autojunk=False)
            if matcher.ratio() < .5:
                continue
            spans = {before: [], after: []}
            for tag, a, b, c, d in matcher.get_opcodes():
                for row, words, kind in ((before, old[a:b], "del"), (after, new[c:d], "ins")):
                    if words:
                        text = html("".join(words))
                        spans[row].append(text if tag == "equal" else f'<span class="{kind}">{text}</span>')
            marked.update((row, "".join(parts)) for row, parts in spans.items())
    return marked


def line_span(start, end, side):
    lines = f"line {start}" if start == end else f"lines {start}–{end}"
    return f"{lines} {'before' if side == 'old' else 'after'} the change"


def counts_html(added, removed):
    return f'<span class="gain">+{added}</span> <span class="loss">−{removed}</span>'


class Hunk:
    """One captured diff entry, parsed once for the excerpts, labels and full diff that show it."""

    def __init__(self, file, hunk):
        self.file, self.hunk, self.key = file, hunk, hunk["id"]
        self.match = HUNK.match(hunk["patch"])
        self.rows = list(diff_rows(hunk["patch"]))
        self.prose = is_prose(file)
        self.added = sum(new is not None and line.startswith("+") for line, _, new in self.rows)
        self.removed = sum(old is not None and line.startswith("-") for line, old, _ in self.rows)
        self.changed = [index for index, row in enumerate(self.rows) if index and row[0][:1] in "+-"]
        self.cited_lines = set()

    @cached_property
    def words(self):
        return word_changes(self.rows) if self.match else {}

    def side_range(self, side):
        first, length = self.match.groups()[:2] if side == "old" else self.match.groups()[2:]
        first = int(first)
        return first, first + int(length if length is not None else 1) - 1

    def name(self, index, column=None):
        if column is None:
            column = 2 if self.rows[index][2] is not None else 1
        return enclosing(self.prose, self.rows, index, column)

    def where(self):
        if not self.match:
            return "file metadata"
        side = "new" if self.match[4] != "0" else "old"
        name = self.changed and self.name(self.changed[0])
        return (f"<code>{html(name)}</code> · " if name else "") + line_span(*self.side_range(side), side)

    def metadata(self):
        lines = [line for line in self.hunk["header"].split("\n") if line.startswith(METADATA)]
        renamed = self.file["old_path"] != self.file["path"] and self.hunk is self.file["hunks"][0]
        if renamed and not any(line.startswith("rename") for line in lines):
            lines.append(f'rename {self.file["old_path"]} → {self.file["path"]}')
        if not self.match and not lines:
            lines.append(self.hunk["patch"].strip())
        return f'<ul class="metadata">{"".join(f"<li>{html(line)}</li>" for line in lines)}</ul>' if lines else ""

    def code(self, indices, *, focus=frozenset(), anchors=False):
        lines = []
        for index in indices:
            line, old, new = self.rows[index]
            marker = line[:1]
            if old is None and new is None:
                kind, marker, text = "meta", "", html(line)
            else:
                kind = {"+": "add", "-": "remove"}.get(marker, "context")
                text = self.words.get(index) or html(line[1:])
            if focus:
                kind += " focus" if index in focus else " dim"
            before = after = ""
            if anchors and ("old", old) in self.cited_lines:
                before = f'<span id="{self.key}-old-{old}"></span>'
            if anchors and ("new", new) in self.cited_lines:
                after = f'<span id="{self.key}-new-{new}"></span>'
            lines.append(
                f'<span class="row {kind}"><span class="ln">{before}{old or ""}</span><span class="ln">{after}{new or ""}</span>'
                f'<span class="mk">{html(marker)}</span><span class="tx">{text}</span></span>'
            )
        return f'<pre tabindex="0"><code>{"".join(lines)}</code></pre>'


class Reference:
    """A guide citation: a whole diff entry, or an inclusive line range on one side of a text hunk."""

    def __init__(self, reference, hunk, hue):
        self.hunk, self.hue = hunk, hue
        self.side = self.start = self.end = None
        if isinstance(reference, dict):
            side, start, end = reference.get("side"), reference.get("start"), reference.get("end")
            if not hunk.match or side not in ("old", "new"):
                raise ValueError(f"{hunk.key}: select the old or new side of a text hunk.")
            first, last = hunk.side_range(side)
            if type(start) is not int or type(end) is not int or not first <= start <= end <= last:
                raise ValueError(f"{hunk.key}: range must be within the {side} side of this hunk.")
            self.side, self.start, self.end = side, start, end
            hunk.cited_lines.add((side, start))
        self.target = f"{hunk.key}-{self.side}-{self.start}" if self.side else hunk.key
        file = hunk.file
        self.path = file["old_path"] if self.side == "old" else file["path"]
        if self.side:
            column = 1 if self.side == "old" else 2
            self.focus = [i for i, row in enumerate(hunk.rows) if row[column] is not None and start <= row[column] <= end]
        else:
            self.focus = hunk.changed
        self.name = None
        if hunk.match and self.focus:
            self.name = hunk.name(self.focus[0], {"old": 1, "new": 2}.get(self.side))

    def location(self):
        if not self.side:
            return self.hunk.where()
        return (f"<code>{html(self.name)}</code> · " if self.name else "") + line_span(self.start, self.end, self.side)

    def excerpt(self):
        """The cited lines with a few lines of context, or the metadata of a binary or mode change."""
        rows = self.hunk.rows
        if not self.hunk.match:
            return self.hunk.metadata()
        first, last = (self.focus[0], self.focus[-1]) if self.focus else (1, len(rows) - 1)
        clipped = last - first + 1 > MAX_EXCERPT_ROWS
        if clipped:
            last = first + MAX_EXCERPT_ROWS - 1
        window = range(max(1, first - EXCERPT_CONTEXT), min(len(rows), last + EXCERPT_CONTEXT + 1))
        focus = frozenset(range(first, last + 1)) if self.focus else frozenset()
        more = '<p class="clipped">The full diff shows the rest of this range.</p>' if clipped else ""
        return self.hunk.code(window, focus=focus) + more

    def panel(self, *, open_by_default=True):
        jump = f'<a class="jump" href="#{self.target}">Open in the full diff</a>'
        caption = f'{path_html(self.path)}<span class="where">{self.location()}</span>'
        classes = f'hue-{self.hue}{" prose" if self.hunk.prose else ""}'
        if open_by_default:
            return f'<figure class="panel {classes}"><figcaption>{caption}</figcaption>{self.excerpt()}{jump}</figure>'
        return f'<details class="peek {classes}"><summary>{caption}</summary>{self.excerpt()}{jump}</details>'


class Citations:
    """Resolves guide references and records which part of the guide cites each diff entry."""

    def __init__(self, capture):
        self.hunks = {hunk["id"]: Hunk(file, hunk) for file in capture["files"] for hunk in file["hunks"]}
        if any(not CHANGE_ID.fullmatch(key) for key in self.hunks):
            raise ValueError("The capture contains an invalid change ID.")
        self.file_rank = {}
        self.cited = {}

    def hue(self, path):
        return self.file_rank[path] % HUE_COUNT if path in self.file_rank else "none"

    def resolve(self, item, origin, *, required=True):
        references = item.get("references", None if required else [])
        if not isinstance(references, list) or (required and not references):
            raise ValueError("Each step and prediction needs at least one source reference.")
        resolved = []
        for reference in references:
            key = reference if isinstance(reference, str) else field(reference, "id")
            if key not in self.hunks:
                raise ValueError(f"Unknown source reference {key!r}. Use an ID from this capture.")
            hunk = self.hunks[key]
            self.file_rank.setdefault(hunk.file["path"], len(self.file_rank))
            resolved.append(Reference(reference, hunk, self.hue(hunk.file["path"])))
            sources = self.cited.setdefault(key, [])
            if origin not in sources:
                sources.append(origin)
        return resolved


def peeks(references):
    return "".join(reference.panel(open_by_default=False) for reference in references)


def step_article(number, total, step, citations, glossary):
    section = f"step-{number}"
    title = field(step, "title")
    references = citations.resolve(step, (section, f"Step {number}"))
    example = optional_field(step, "example")
    note = f'<div class="in-example"><p class="label">In the example</p>{prose(example, glossary)}</div>' if example else ""
    also = ""
    if references[1:]:
        also = f'<div class="also"><p class="label">Related code in this step</p>{peeks(references[1:])}</div>'
    first = references[0]
    article = (
        f'<article class="step" id="{section}" tabindex="-1">'
        f'<header><span class="number" aria-hidden="true">{number}</span><div>'
        f'<p class="eyebrow">Step {number} of {total}</p><h3>{inline(title)}</h3></div></header>'
        f'<div class="step-body"><div class="step-text">{prose(field(step, "explanation"), glossary)}{note}</div>'
        f"{first.panel()}{also}</div></article>"
    )
    place = html(first.path.rpartition("/")[2]) + (f" · <code>{html(first.name)}</code>" if first.name else "")
    stop = (
        f'<li><a href="#{section}"><span class="stop hue-{first.hue}">{number}</span>'
        f'<span class="stop-text"><b>{inline(title)}</b><small>{place}</small></span></a></li>'
    )
    rail = f'<li><a href="#{section}"><span aria-hidden="true">{number}</span>{inline(title)}</a></li>'
    return article, stop, rail


def change_bar(added, removed):
    total = added + removed
    if not total:
        return '<span class="bar" aria-hidden="true"></span>'
    green = round(5 * added / total)
    cells = "".join(f'<i class="{"g" if cell < green else "r"}"></i>' for cell in range(5))
    return f'<span class="bar" aria-hidden="true">{cells}</span>'


def diff_section(files, citations, compact):
    rows, cards, unexplained = [], [], []
    ranked = sorted(files, key=lambda item: citations.file_rank.get(item[1]["path"], len(citations.file_rank)))
    for file_id, file in ranked:
        hunks = [citations.hunks[hunk["id"]] for hunk in file["hunks"]]
        added, removed = sum(hunk.added for hunk in hunks), sum(hunk.removed for hunk in hunks)
        explained = sum(hunk.key in citations.cited for hunk in hunks)
        hue = f'hue-{citations.hue(file["path"])}'
        status = html(STATUS.get(file["status"], file["status"]))
        coverage = f"{explained} of {len(hunks)} explained"
        rows.append(
            f'<tr class="{hue}"><td><a href="#{file_id}"><span class="dot"></span>{path_html(file_label(file))}</a></td>'
            f'<td>{status}</td><td class="num">{counts_html(added, removed)}{change_bar(added, removed)}</td>'
            f'<td class="{"done" if explained == len(hunks) else "open"}">{coverage}</td></tr>'
        )
        changes = []
        for hunk in hunks:
            sources = citations.cited.get(hunk.key)
            if sources:
                note = "Explained in " + ", ".join(f'<a href="#{section}">{html(label)}</a>' for section, label in sources)
            else:
                note = '<span class="flag">Not explained in the walkthrough</span>'
                unexplained.append(
                    f'<li><a href="#{hunk.key}"><span class="dot"></span>{path_html(file["path"])}</a> '
                    f"<span>{hunk.where()}</span></li>"
                )
            body = hunk.code(range(1, len(hunk.rows)), anchors=True) if hunk.match else ""
            changes.append(
                f'<div id="{hunk.key}" class="hunk{"" if sources else " unexplained"}"><p class="hunk-bar">'
                f"<span>{hunk.where()}</span><span>{note}</span></p>{hunk.metadata()}{body}</div>"
            )
        cards.append(
            f'<div class="file-card {hue}"><details id="{file_id}" class="file{" prose" if is_prose(file) else ""}"'
            f'{"" if compact else " open"}><summary>{path_html(file_label(file))}<span class="badge">{status}</span>'
            f'<span class="num">{counts_html(added, removed)}</span><span class="coverage">{coverage}</span></summary>'
            f'<div class="file-body">{"".join(changes)}</div></details>'
            f'<label class="viewed" hidden><input type="checkbox" data-file="{file_id}"> Viewed</label></div>'
        )
    table = (
        '<table class="files"><thead><tr><th scope="col">File</th><th scope="col">Change</th>'
        '<th scope="col">Lines</th><th scope="col">Walkthrough</th></tr></thead>'
        f'<tbody>{"".join(rows)}</tbody></table>'
    )
    if unexplained:
        heading = (
            "1 change the walkthrough does not explain" if len(unexplained) == 1
            else f"{len(unexplained)} changes the walkthrough does not explain"
        )
        table += (
            f'<div class="unexplained-list"><h3>{heading}</h3>'
            "<p>Review these yourself. The guide does not cover them.</p>"
            f'<ul>{"".join(unexplained)}</ul></div>'
        )
    return table, "".join(cards)


def document(capture, guide):
    citations = Citations(capture)
    steps = guide.get("steps")
    if not isinstance(steps, list) or not steps:
        raise ValueError("The guide needs at least one walkthrough step.")
    glossary = Glossary(optional_list(guide, "terms"))
    articles, stops, rail_steps = [], [], []
    for number, step in enumerate(steps, 1):
        article, stop, rail = step_article(number, len(steps), step, citations, glossary)
        articles.append(article)
        stops.append(stop)
        rail_steps.append(rail)

    example = guide.get("example")
    context = optional_field(guide, "context")
    orientation = f'<div class="orientation">{prose(context, glossary)}</div>' if context else ""
    if glossary.entries:
        terms = "".join(f"<div><dt>{html(term)}</dt><dd>{inline(meaning)}</dd></div>" for term, meaning in glossary.entries)
        orientation += f'<h3 class="kicker">Words used in this guide</h3><dl class="terms">{terms}</dl>'

    prediction = guide.get("prediction")
    question, answer = field(prediction, "question"), field(prediction, "answer")
    answer_references = citations.resolve(prediction, ("prediction", "Check yourself"))

    implications, implication_link = "", ""
    entries = optional_list(guide, "implications")
    if entries:
        cards = []
        for number, entry in enumerate(entries, 1):
            section = f"implication-{number}"
            references = citations.resolve(entry, (section, "What this changes"), required=False)
            cards.append(
                f'<article class="implication" id="{section}"><h3>{inline(field(entry, "title"))}</h3>'
                f'{prose(field(entry, "explanation"), glossary)}{peeks(references)}</article>'
            )
        implications = (
            '<section id="implications"><h2>What this changes</h2>'
            '<p class="lead">Effects beyond the example: callers, compatibility, risks and what stays the same.</p>'
            f'<div class="implications">{"".join(cards)}</div></section>'
        )
        implication_link = '<li><a href="#implications">What this changes</a></li>'

    files = [(f"file-{number}", file) for number, file in enumerate(capture["files"], 1)]
    added = sum(hunk.added for hunk in citations.hunks.values())
    removed = sum(hunk.removed for hunk in citations.hunks.values())
    total, covered = len(citations.hunks), len(citations.cited)
    table, cards = diff_section(files, citations, added + removed > OPEN_FILES_UP_TO)
    head = capture["head"]
    revision = f'{capture["compared_base"]} → {head or "working tree"}'
    if capture["base"] != capture["compared_base"]:
        revision += f' (requested base {capture["base"]})'
    short = f'{capture["compared_base"][:7]} → {head[:7] if head else "working tree"}'
    scope = "Merge base to commit" if head else "Net diff to working tree"
    if capture["paths"]:
        scope += " · Selected paths: " + ", ".join(capture["paths"])
    script = Path(__file__).with_name("walkthrough.js").read_text(encoding="utf-8")
    script_hash = base64.b64encode(hashlib.sha256(script.encode()).digest()).decode()
    title = field(guide, "title")
    template = Template(Path(__file__).with_name("walkthrough.html").read_text(encoding="utf-8"))
    return template.substitute(
        page_title=html(INLINE_CODE.sub(r"\1", title)), title=inline(title), summary=inline(field(guide, "summary"), glossary),
        orientation=orientation,
        scenario=prose(field(example, "scenario"), glossary), before=prose(field(example, "before"), glossary),
        after=prose(field(example, "after"), glossary), basis=inline(field(example, "basis")),
        steps="".join(articles), stops="".join(stops), rail_steps="".join(rail_steps), step_count=len(steps),
        question=prose(question, glossary), answer=prose(answer, glossary), answer_links=peeks(answer_references),
        implications=implications, implication_link=implication_link,
        file_count=len(files), total=total, covered=covered, percent=round(100 * covered / total),
        added=added, removed=removed, table=table, files=cards,
        scope=html(scope), revision=html(revision), short_revision=html(short),
        capture_id=capture["id"], omitted=len(capture["omitted_untracked"]),
        script=script, script_hash=script_hash,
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
