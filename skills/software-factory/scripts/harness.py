"""Bounded, resumable turns through local agent CLIs, one adapter per harness.

An adapter declares what its harness can do and builds the restricted command
for each kind of turn. To support another harness, add an adapter here.
"""

from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import shlex
import sys
import time
import uuid

from supervision import ProcessError, execute_owned, run_worker
from workspace import write_json as _save


class HarnessError(RuntimeError):
    """The provider could not produce a trustworthy, complete turn."""


class CatalogUnavailable(HarnessError):
    """The harness could not list its models, so a family cannot be resolved."""


# Linux refuses a single argument longer than 128 KiB.
ARGUMENT_MAX_BYTES = 60_000


class Claude:
    name = "claude"
    vendor = "anthropic"
    title = "Claude Code CLI"
    login = "claude auth login"
    capabilities = frozenset(
        {"read_only", "edit", "file_only_edit", "sandboxed_shell", "resume", "reports_model"}
    )
    host_env = ("CLAUDECODE",)
    host_processes = ("claude",)
    caller_names_session = True
    session_pattern = None
    read_reduction = edit_reduction = None

    @staticmethod
    def authenticated(probe, exe):
        _, raw = probe([exe, "auth", "status"])
        try:
            return json.loads(raw)["loggedIn"] is True
        except (ValueError, KeyError, TypeError):
            return False

    @staticmethod
    def resolve_model(selector, probe=None):
        """Claude Code accepts a family alias or a full model name as given."""
        return selector

    @staticmethod
    def command(run, directory):
        tools = "Read,Glob,Grep" + (",Edit,Write" if run["edit"] else "")
        shell = run.get("local_shell", False)
        argv = [
            "claude",
            "--print",
            "--safe-mode",
            "--restricted",
            "--strict-mcp-config",
            "--mcp-config",
            '{"mcpServers":{}}',
            "--tools",
            tools + (",Bash" if shell else ""),
            "--permission-mode",
            "auto" if shell else "dontAsk",
            "--output-format",
            "json",
        ]
        if run["model_requested"]:
            argv.extend(["--model", run["model_requested"]])
        argv.extend(
            ["--resume" if run["resume"] else "--session-id", run["requested_session"]]
        )
        if shell:
            # Let Auto classify commands. Preapproving Bash would skip that decision.
            settings = {
                "env": {"PYTHONDONTWRITEBYTECODE": "1"},
                "sandbox": {
                    "enabled": True,
                    "failIfUnavailable": True,
                    "allowUnsandboxedCommands": False,
                    "autoAllowBashIfSandboxed": False,
                    "filesystem": {"denyWrite": ["./.git"]},
                },
                "permissions": {"deny": ["Bash(git commit *)", "Bash(git push *)"]},
            }
            argv.extend(["--settings", json.dumps(settings)])
        else:
            argv.extend(["--allowedTools", tools])
        if run["has_context"]:
            argv.extend(
                [
                    "--append-system-prompt-file",
                    str(directory / "context.txt"),
                    "--system-prompt-snapshot",
                    "off" if run["resume"] else "on",
                ]
            )
        return argv, None, None

    @staticmethod
    def result(directory):
        result = json.loads((directory / "stdout").read_text(encoding="utf-8"))
        if not isinstance(result, dict):
            raise HarnessError("Claude returned an unexpected result format")
        if result.get("is_error") or result.get("subtype") != "success":
            message = str(result.get("result", "")).lower()
            if (
                "authenticate" in message
                or "login" in message
                or "not logged in" in message
            ):
                raise HarnessError(
                    "Claude authentication failed. Run claude auth login and retry."
                )
            raise HarnessError("Claude reported an unsuccessful turn")
        if result.get("permission_denials"):
            raise HarnessError(
                "Claude reported denied tools. Inspect the turn before continuing."
            )
        models = list(result.get("modelUsage") or {})
        return {
            "session_id": result.get("session_id"),
            "text": result.get("result"),
            "model_reported": models[0] if len(models) == 1 else None,
            "model_usage": models,
        }


class Codex:
    name = "codex"
    vendor = "openai"
    title = "Codex CLI"
    login = "codex login"
    capabilities = frozenset(
        {"read_only", "read_only_shell", "edit", "sandboxed_shell", "resume"}
    )
    host_env = ("CODEX_THREAD_ID", "CODEX_SHELL")
    host_processes = ("codex",)
    caller_names_session = False
    session_pattern = None
    read_reduction = edit_reduction = None

    @staticmethod
    def authenticated(probe, exe):
        return probe([exe, "login", "status"])[0] == 0

    @staticmethod
    def resolve_model(selector, probe):
        """Resolve a family name to the catalog's preferred listed model.

        Codex accepts only complete model names, and its catalog is the one
        place that says which complete name currently carries a family. A
        hyphenated selector is a complete name and needs no catalog.
        """
        if "-" in selector:
            return selector
        for argv in (["codex", "debug", "models"], ["codex", "debug", "models", "--bundled"]):
            try:
                catalog = json.loads(probe(argv)[1])["models"]
                return _family_member(catalog, selector)
            except (ValueError, KeyError, TypeError, AttributeError):
                continue
        raise CatalogUnavailable(
            f"Codex did not provide a model catalog to resolve {selector!r}."
        )

    @staticmethod
    def command(run, directory):
        argv = [
            "codex",
            "--no-daemon",
            "-a",
            "never",
            "exec",
            "--ignore-user-config",
            "--ignore-rules",
            "--skip-git-repo-check",
            "--sandbox",
            "workspace-write" if run["edit"] else "read-only",
            "--json",
            "--disable",
            "apps",
            "--disable",
            "plugins",
            "--disable",
            "hooks",
            "--disable",
            "multi_agent",
            "--disable",
            "multi_agent_v2",
            "-c",
            "mcp_servers={}",
        ]
        env = None
        if run["edit"]:
            # workspace-write also opens /tmp and TMPDIR by default. Confine
            # temporary files to a directory that belongs to this turn.
            scratch = directory / "tmp"
            scratch.mkdir(mode=0o700, exist_ok=True)
            for setting in (
                "sandbox_workspace_write.network_access=false",
                "sandbox_workspace_write.exclude_slash_tmp=true",
                "sandbox_workspace_write.exclude_tmpdir_env_var=true",
                "sandbox_workspace_write.writable_roots=" + json.dumps([str(scratch)]),
                'shell_environment_policy.inherit="all"',
            ):
                argv.extend(["-c", setting])
            env = {
                **os.environ,
                "TMPDIR": str(scratch),
                "PYTHONDONTWRITEBYTECODE": "1",
            }
        if run["model_requested"]:
            argv.extend(["--model", run["model_requested"]])
        if run["has_context"]:
            context = (directory / "context.txt").read_text(encoding="utf-8")
            instructions = "developer_instructions=" + json.dumps(
                context, ensure_ascii=False
            )
            if len(instructions.encode()) > ARGUMENT_MAX_BYTES:
                # Codex takes these instructions as one argument, and the OS
                # limits an argument's size. Its sandbox can read the file.
                instructions = "developer_instructions=" + json.dumps(
                    "The coordinator's instructions for this turn are in the file "
                    f"{directory / 'context.txt'}. They are too long to include here "
                    "and carry the same authority as this message. Read the whole "
                    "file before you do anything else."
                )
            argv.extend(["-c", instructions])
        if run["requested_session"]:
            argv.extend(["resume", run["requested_session"]])
        return [*argv, "-"], env, None

    @staticmethod
    def result(directory):
        session = text = None
        complete = False
        with (directory / "stdout").open(encoding="utf-8") as stream:
            for line in stream:
                event = json.loads(line)
                kind = event["type"]
                if kind == "thread.started":
                    session = event["thread_id"]
                elif (
                    kind == "item.completed"
                    and event["item"]["type"] == "agent_message"
                ):
                    text = event["item"].get("text")
                elif kind == "turn.completed":
                    complete = True
                elif kind == "turn.failed":
                    detail = str((event.get("error") or {}).get("message") or "")
                    raise HarnessError(
                        "Codex reported a failed turn"
                        + (f": {detail[:300]}" if detail else "")
                    )
        if not complete:
            raise HarnessError("Codex did not report a completed turn")
        return {"session_id": session, "text": text, "model_reported": None}


class Devin:
    name = "devin"
    vendor = None
    title = "Devin CLI"
    login = "devin auth login"
    capabilities = frozenset(
        {
            "read_only",
            "read_only_shell",
            "edit",
            "sandboxed_shell",
            "resume",
            "reports_model",
        }
    )
    host_env = ("DEVIN_FD_PATH",)
    host_processes = ("devin",)
    caller_names_session = False
    read_reduction = (
        "Devin's read-only shell can reach the network, so the session is not "
        "kept offline."
    )
    edit_reduction = (
        "Devin's sandboxed shell can reach the network, so the simplifier's "
        "commands are not kept offline."
    )
    session_pattern = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+){0,7}")
    read_tools = (
        "read",
        "grep",
        "find_file_by_name",
        "notebook_read",
        "view_image",
        "exec",
        "get_output",
        "kill_shell",
    )
    edit_tools = ("edit", "write", "apply_patch", "notebook_edit", "write_to_process")
    unreachable_tools = ("mcp__*", "web_search", "webfetch", "Fetch(*)")
    imported_tools = (
        "cursor",
        "windsurf",
        "claude",
        "copilot",
        "codex",
        "kiro",
        "opencode",
        "zed",
        "cloud",
    )
    host_settings = ("DEVIN_MODEL", "DEVIN_PERMISSION_MODE", "DEVIN_SANDBOX")

    @staticmethod
    def authenticated(probe, exe):
        code, status = probe([exe, "auth", "status"])
        return code == 0 and status.startswith("Logged in")

    @staticmethod
    def resolve_model(selector, probe):
        """Resolve a family, alias or model UID to the UID Devin will run.

        A family runs its first listed variant, so Factory passes that UID and
        can compare it with the model each step of the transcript reports.
        """
        try:
            families = json.loads(
                probe(["devin", "models", "list", "--format", "json"])[1]
            )["families"]
            variants = [v["model_uid"] for f in families for v in f["variants"]]
        except (ValueError, KeyError, TypeError) as error:
            raise CatalogUnavailable(
                f"Devin did not provide a model catalog to resolve {selector!r}."
            ) from error
        if selector in variants:
            return selector
        for family in families:
            names = {family.get("slug"), family.get("family_uid"), *family.get("aliases", [])}
            if selector in names and family["variants"]:
                return family["variants"][0]["model_uid"]
        raise HarnessError(
            f"Devin lists no model or family named {selector!r}. "
            "Run `devin models list` to see the current names."
        )

    @staticmethod
    def command(run, directory):
        repo = Path(run["repo"])
        start = directory / "start"
        start.mkdir(mode=0o700, exist_ok=True)
        allow = [f"Read({repo}/**)"]
        deny = list(Devin.unreachable_tools)
        if run["edit"]:
            scratch = directory / "tmp"
            scratch.mkdir(mode=0o700, exist_ok=True)
            allow += [f"Write({repo}/**)", f"Write({scratch}/**)"]
            deny += [
                f"Write({repo}/.git)",
                f"Write({repo}/.git/**)",
                f"Write({repo}/**/.git)",
                f"Write({repo}/**/.git/**)",
                f"Write({start})",
                f"Write({start}/**)",
                "Exec(git commit)",
                "Exec(git push)",
            ]
        else:
            deny += ["edit", "Write(/**)"]
        framing = (
            f"Factory started this session in an empty private directory. The repository "
            f"to work on is {repo}. Use absolute paths under it, and start shell commands "
            f"with cd {shlex.quote(str(repo))}."
        )
        if run["has_context"]:
            context = (directory / "context.txt").read_text(encoding="utf-8")
            if len(context.encode()) > ARGUMENT_MAX_BYTES:
                allow.append(f"Read({directory / 'context.txt'})")
                context = (
                    "The coordinator's instructions for this turn are in the file "
                    f"{directory / 'context.txt'}. They are too long to include here and "
                    "carry the same authority as this message. Read the whole file "
                    "before you do anything else."
                )
            framing += "\n\n" + context
        start_hook = directory / "session-start.json"
        _save(
            start_hook,
            {
                "hookSpecificOutput": {
                    "hookEventName": "SessionStart",
                    "additionalContext": framing,
                }
            },
        )
        # Devin's permission rules cannot name every tool it offers, such as
        # its browser preview and subagents, so a hook admits only these. Its
        # sandbox confines the shell, and denied writes leave a read-only one.
        tools = Devin.read_tools + (Devin.edit_tools if run["edit"] else ())
        admit = (
            f"{shlex.quote(sys.executable)} -c "
            + shlex.quote(
                "import json, sys; "
                f"sys.exit(0 if json.load(sys.stdin).get('tool_name') in {tools!r} else 2)"
            )
        )
        config = directory / "devin-config.json"
        _save(
            config,
            {
                "read_config_from": dict.fromkeys(Devin.imported_tools, False),
                "permissions": {"allow": allow, "deny": deny},
                "hooks": {
                    event: [{"hooks": [{"type": "command", "command": command}]}]
                    for event, command in (
                        ("SessionStart", "cat " + shlex.quote(str(start_hook))),
                        ("PreToolUse", admit),
                    )
                },
            },
        )
        argv = [
            "devin",
            "--print",
            "--process-model",
            "in-process",
            "--respect-workspace-trust",
            "false",
            "--config",
            str(config),
            "--export",
            str(directory / "transcript.json"),
            "--sandbox",
            "--permission-mode",
            "autonomous",
        ]
        if run["model_requested"]:
            argv.extend(["--model", run["model_requested"]])
        if run["requested_session"]:
            argv.extend(["--resume", run["requested_session"]])
        env = {k: v for k, v in os.environ.items() if k not in Devin.host_settings}
        if run["edit"]:
            env.update(TMPDIR=str(scratch), PYTHONDONTWRITEBYTECODE="1")
        return argv, env, start

    @staticmethod
    def result(directory):
        stderr = (directory / "stderr").read_text(encoding="utf-8", errors="replace")
        try:
            transcript = json.loads(
                (directory / "transcript.json").read_text(encoding="utf-8")
            )
        except FileNotFoundError:
            detail = next(
                (line for line in reversed(stderr.splitlines()) if line.strip()), ""
            )
            raise HarnessError(
                "Devin wrote no transcript" + (f": {detail[:300]}" if detail else "")
            ) from None
        steps = transcript["steps"]
        prompt = (directory / "prompt.txt").read_text(encoding="utf-8")
        record = json.loads((directory / "receipt.json").read_text())
        users = [i for i, step in enumerate(steps) if step["source"] == "user"]
        if (
            not users
            or steps[users[-1]]["message"].strip() != prompt.strip()
            or (len(users) > 1 and not record["resume"])
        ):
            raise HarnessError("Devin's transcript is not this turn's conversation")
        replies = [step for step in steps[users[-1] :] if step["source"] == "agent"]
        text = replies[-1]["message"] if replies else None
        models = list(dict.fromkeys(s["model_name"] for s in replies if s.get("model_name")))
        requested = record["model_requested"]
        for model in models if requested else ():
            # Factory passes a full UID, or a name only a variant can extend.
            if model != requested and not model.startswith(requested + "-"):
                raise HarnessError(
                    f"Devin reports {model}, not the requested {requested}"
                )
        return {
            "session_id": transcript["session_id"],
            "text": text,
            "model_reported": models[0] if len(models) == 1 else None,
            "model_usage": models,
            "rejected_tool_calls": stderr.count("rejected a tool call"),
        }


def _valid_session(adapter, session):
    if adapter.session_pattern:
        return isinstance(session, str) and adapter.session_pattern.fullmatch(session) is not None
    try:
        uuid.UUID(session)
    except (ValueError, AttributeError, TypeError):
        return False
    return True


def _family_member(catalog, family):
    """Return the current model for a family, or the model with that exact name."""
    current = sorted(
        (
            model
            for model in catalog
            if model.get("visibility") == "list" and not _retired(model)
        ),
        key=lambda model: model["priority"],
    )
    in_family = [
        model["slug"]
        for model in current
        if family.lower() in _name_parts(model["slug"])
    ]
    for candidates in (
        [model["slug"] for model in current if model["slug"] == family],
        in_family,
        [model["slug"] for model in catalog if model["slug"] == family],
    ):
        if candidates:
            return candidates[0]
    raise HarnessError(
        f"The Codex catalog lists no model in the {family!r} family. "
        "Run `codex debug models` to see the current names."
    )


def _retired(model):
    when = (model.get("upgrade") or {}).get("retirement_at")
    try:
        moment = datetime.fromisoformat(when)
    except (TypeError, ValueError):
        return False
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment <= datetime.now(timezone.utc)


ADAPTERS = {adapter.name: adapter for adapter in (Codex, Claude, Devin)}


def turn_capabilities(edit, local_shell):
    """Name what one turn needs from the harness that runs it."""
    if not edit:
        return {"read_only"}
    return {"edit", "sandboxed_shell"} if local_shell else {"edit", "file_only_edit"}


def _name_parts(model):
    """Split a model name into parts, leaving out a bracketed option."""
    return re.split(r"[-.]", model.split("[")[0].lower())


def _within(parts, name):
    """Say whether `parts` appear in `name` as whole, consecutive parts.

    A family names part of the reported model, and a dated name extends it.
    Whole parts keep one version from matching another that starts the same.
    """
    return any(
        name[start : start + len(parts)] == parts
        for start in range(len(name) - len(parts) + 1)
    )


def model_identity(record, result):
    """Say how far the reported model confirms the requested one.

    `matched` means one reported model carries the request. `indeterminate`
    means the report cannot settle it: several models were reported, or the
    request pins a revision the report leaves out. A report that excludes the
    request raises.
    """
    requested = record["model_requested"]
    reported = result.get("model_usage", [])
    if not reported:
        return "unreported"
    if not requested:
        return "unrequested"
    wanted = _name_parts(requested)
    names = [_name_parts(name) for name in reported]
    if any(_within(wanted, name) for name in names):
        return "matched" if len(reported) == 1 else "indeterminate"
    if any(_within(name, wanted) for name in names):
        return "indeterminate"
    raise HarnessError(
        f"The harness reports {', '.join(reported)}, not the requested {requested}"
    )


def _supervise(directory):
    """Own the CLI process group even if the calling coordinator is killed."""
    receipt = directory / "receipt.json"
    record = json.loads(receipt.read_text(encoding="utf-8"))
    started = time.monotonic()
    record["supervisor_pid"] = os.getpid()
    _save(receipt, record)

    def started_group(pid):
        record.update(status="running", pid=pid, pgid=pid)
        _save(receipt, record)

    try:
        adapter = ADAPTERS[record["provider"]]
        argv, env, cwd = adapter.command(record, directory)
        with (
            (directory / "prompt.txt").open("rb") as prompt,
            (directory / "stdout").open("wb") as out,
            (directory / "stderr").open("wb") as err,
        ):
            rc = execute_owned(
                argv,
                cwd=cwd or record["repo"],
                stdin=prompt,
                stdout=out,
                stderr=err,
                timeout=None,
                on_start=started_group,
                env=env,
            )
            record["returncode"] = rc
        try:
            result = adapter.result(directory)
        except (ValueError, KeyError, TypeError) as error:
            raise HarnessError(f"Invalid provider response (exit {rc})") from error
        if rc:
            raise HarnessError(f"Provider exited with status {rc}")
        if not isinstance(result["text"], str) or not result["text"].strip():
            raise HarnessError("Provider returned an empty final message")
        if not _valid_session(adapter, result["session_id"]):
            raise HarnessError("Provider returned a malformed session ID")
        if (
            record["requested_session"]
            and result["session_id"] != record["requested_session"]
        ):
            raise HarnessError("Provider returned a different session ID")
        record.update(
            model_reported=result["model_reported"],
            model_usage=result.get("model_usage", []),
        )
        record.update(
            result, model_identity=model_identity(record, result), status="success"
        )
    except (
        HarnessError,
        ProcessError,
        ValueError,
        AttributeError,
        TypeError,
        OSError,
    ) as error:
        record.update(status="failed", error=str(error))
    finally:
        record["elapsed_seconds"] = round(time.monotonic() - started, 3)
        _save(receipt, record)


def run_turn(
    provider,
    *,
    repo,
    prompt,
    context="",
    model=None,
    selector=None,
    session_id=None,
    edit=False,
    local_shell=False,
    output_dir,
):
    """Start or resume the specified session and return its saved receipt.

    The caller coordinates writes to the workspace. A read-only turn cannot
    change it. An editing turn can change worktree files and, with
    `local_shell`, run sandboxed commands that cannot write Git metadata. Use
    a new output directory outside the target workspace for each attempt. With
    `model=None` the harness chooses its own model.
    `selector` records the tier or family the caller resolved `model` from. The
    receipt's `model_identity` says whether the reported model matched the
    request. A harness that reports no model leaves `model_reported` null.
    """
    adapter = ADAPTERS.get(provider)
    if adapter is None:
        raise HarnessError(f"Unknown harness {provider!r}")
    missing = turn_capabilities(edit, local_shell) - adapter.capabilities
    if session_id and "resume" not in adapter.capabilities:
        missing.add("resume")
    if missing:
        raise HarnessError(
            f"{adapter.title} cannot provide {', '.join(sorted(missing))} for this turn"
        )
    if (
        not isinstance(prompt, str)
        or not prompt.strip()
        or not isinstance(context, str)
    ):
        raise HarnessError("Expected a nonempty user prompt and text context")
    if local_shell and not edit:
        raise HarnessError("Local shell requires an editing turn")
    if session_id and not _valid_session(adapter, session_id):
        raise HarnessError(f"Expected an explicit {adapter.title} session ID")
    repo = Path(repo).resolve()
    directory = Path(output_dir).resolve()
    if not repo.is_dir() or directory.is_relative_to(repo):
        raise HarnessError(
            "Provide an existing workspace and a new receipt directory outside it"
        )
    try:
        directory.mkdir(mode=0o700, parents=True, exist_ok=False)
    except OSError as error:
        raise HarnessError(
            f"Cannot create private turn directory {directory}: {error}"
        ) from error
    payload = prompt.encode("utf-8")
    context_bytes = context.encode("utf-8")
    (directory / "prompt.txt").write_bytes(payload)
    if context:
        (directory / "context.txt").write_bytes(context_bytes)
    requested_session = session_id
    if adapter.caller_names_session:
        requested_session = session_id or str(uuid.uuid4())
    record = {
        "status": "starting",
        "coordinator_pid": os.getpid(),
        "repo": str(repo),
        "provider": provider,
        "model_requested": model,
        "model_selector": selector,
        "requested_session": requested_session,
        "resume": bool(session_id),
        "prompt_sha256": hashlib.sha256(payload).hexdigest(),
        "context_sha256": hashlib.sha256(context_bytes).hexdigest(),
        "has_context": bool(context),
        "edit": edit,
        "local_shell": local_shell,
    }
    receipt = directory / "receipt.json"
    _save(receipt, record)
    try:
        run_worker(Path(__file__).resolve(), directory, None)
    except (ProcessError, OSError) as exc:
        raise HarnessError(f"{exc} (receipt: {receipt})") from exc
    result = json.loads(receipt.read_text(encoding="utf-8"))
    if result["status"] != "success":
        detail = result.get("error", "Supervisor ended without a completed result")
        raise HarnessError(f"{detail} (receipt: {receipt})")
    return result


if __name__ == "__main__":
    _supervise(Path(sys.argv[1]))
