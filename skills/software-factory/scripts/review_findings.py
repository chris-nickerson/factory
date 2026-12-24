"""Collect review findings and verify them before deciding the review gate."""

import json
from pathlib import Path


PROMPTS = Path(__file__).resolve().parent.parent / "references" / "review-prompts"
LENSES = {
    "completeness": "Feature scope, missing sibling changes and requirements",
    "quality": "Code structure, API design and maintainability",
    "security": "Security, performance and operational risks",
    "reuse": "Duplication and simplification",
    "compliance": "Applicable repository rules",
}
FINDING_FIELDS = ("title", "location", "trigger", "fix")
CLASSIFICATIONS = ("Blocking", "Suggestion")
BLOCKING_RULE = (
    "A finding is Blocking if the change breaks a stated requirement or a reachable caller, "
    "removes a guarantee the requirements still need, or stops a required check from enforcing "
    "its rule. When the change adds a test, lint rule or build check, a violation it misses is "
    "Blocking only if the violation is already in the code or is the main mistake the check was "
    "written to catch. Other wordings, formats or inputs it misses are Suggestions, even when the "
    "requirement is worded broadly enough to include them. When the change edits an existing check, "
    "missing a violation it used to catch is Blocking. So is rejecting valid input the project uses "
    "today. None of this narrows what code that runs in the product must handle. "
    "Other findings are Suggestions. Specialist severity does not decide this classification."
)


def read_prompt(name):
    return (PROMPTS / f"{name}.md").read_text(encoding="utf-8")


def object_response(text):
    text = text.strip()
    if text.startswith("```json\n") and text.endswith("\n```"):
        text = text[len("```json\n") : -len("\n```")]
    try:
        result = json.loads(text)
    except json.JSONDecodeError as error:
        raise RuntimeError("Expected a JSON object in the model response") from error
    if not isinstance(result, dict):
        raise RuntimeError("Expected a JSON object in the model response")
    return result


def has_text(row, fields):
    return all(isinstance(row.get(key), str) and row[key].strip() for key in fields)


def select_lenses(turn):
    result = turn(
        "select",
        "Choose zero to two review lenses based on the supplied task and scoped diff. "
        "Correctness always runs. Choose additional lenses only where the change gives them "
        "specific work. Inspect the diff as needed. Select lenses only. Do not propose findings "
        "or direct reviewers toward specific conclusions.\n"
        + json.dumps(LENSES)
        + '\nReturn JSON only: {"lenses": ["lens-name"]}. An empty list is valid.',
    )
    lenses = result.get("lenses")
    if (
        not isinstance(lenses, list)
        or len(lenses) > 2
        or not all(isinstance(lens, str) and lens in LENSES for lens in lenses)
        or len(set(lenses)) != len(lenses)
    ):
        raise RuntimeError("Expected at most two distinct optional review lenses")
    return ["correctness", *lenses]


def collect_findings(turn, lens, standards):
    required = ""
    if lens == "correctness":
        required = (
            "\nCheck changed comments for workarounds and dropped public contracts or external "
            "constraints. If a change affects a required check, confirm that the check still "
            "accepts valid input and rejects a known violation."
        )
    result = turn(
        lens,
        standards + "\n" + read_prompt(lens) + required + "\n" + BLOCKING_RULE
        + '\nThe Factory response format replaces the specialist output format above. '
        'Return JSON only: {"findings": [{"classification": "Blocking or Suggestion", '
        '"title": "...", "location": "path:line", "trigger": "...", "fix": "..."}]}. '
        'Return an empty list for a clean review. If you cannot inspect the full scope for '
        'your lens, return {"blocked": "reason"} instead.',
    )
    if has_text(result, ("blocked",)):
        raise RuntimeError(result["blocked"])
    findings = result.get("findings")
    if not isinstance(findings, list) or not all(
        isinstance(row, dict)
        and row.get("classification") in CLASSIFICATIONS
        and has_text(row, FINDING_FIELDS)
        for row in findings
    ):
        raise RuntimeError("Invalid specialist findings")
    return [
        {key: row[key] for key in ("classification", *FINDING_FIELDS)}
        for row in findings
    ]


def verify_findings(turn, name, findings, standards):
    result = turn(
        name,
        standards + "\n" + read_prompt("verification") + "\n" + BLOCKING_RULE
        + '\nThe Factory response format replaces the verification output format above. '
        'Decide each supplied finding independently. Return JSON only: {"findings": ['
        '{"id": "B1", "verdict": "VALID, FALSE POSITIVE, PARTIALLY VALID or UNRESOLVED", '
        '"case_for": "source-backed argument", "case_against": "source-backed argument", '
        '"reasoning": "why and what source supports it"}]}. For VALID or PARTIALLY VALID, '
        'also return classification, title, location, trigger and fix for the finding as '
        'verified. Keep a Suggestion advisory. Use UNRESOLVED when available evidence '
        'cannot settle the claim. Return exactly one entry for each supplied id.\n'
        + json.dumps(findings),
    ).get("findings")
    expected = {finding["id"]: finding for finding in findings}
    if not isinstance(result, list) or len(result) != len(expected):
        raise RuntimeError("Expected exactly one verification result per finding")
    verified = {}
    for row in result:
        if not isinstance(row, dict) or not has_text(
            row, ("id", "reasoning", "case_for", "case_against")
        ):
            raise RuntimeError("Invalid finding verification")
        key = row["id"]
        if key not in expected or key in verified:
            raise RuntimeError(f"Unexpected or duplicate finding id {key}")
        verdict = row.get("verdict")
        if verdict in ("FALSE POSITIVE", "UNRESOLVED"):
            verified[key] = dict(verdict=verdict, reasoning=row["reasoning"])
        elif (
            verdict in ("VALID", "PARTIALLY VALID")
            and row.get("classification") in CLASSIFICATIONS
            and has_text(row, FINDING_FIELDS)
        ):
            classification = row["classification"]
            if expected[key]["classification"] == "Suggestion":
                classification = "Suggestion"
            verified[key] = dict(
                classification=classification,
                verdict=verdict,
                reasoning=row["reasoning"],
                **{field: row[field] for field in FINDING_FIELDS},
            )
        else:
            raise RuntimeError(f"Invalid finding verification for {key}")
    return verified


def specialist_review(run, receipt, output_name, *, select_optional):
    def turn(name, instructions):
        receipt["turns"].append(
            dict(name=name, receipt=f"{output_name}/{name}/receipt.json")
        )
        return object_response(run(name, instructions)["text"])

    receipt.update(mode="specialists", turns=[])
    standards = read_prompt("analysis-standards")
    candidates = {classification: [] for classification in CLASSIFICATIONS}
    seen = set()
    try:
        receipt["lenses"] = select_lenses(turn) if select_optional else ["correctness"]
        for lens in receipt["lenses"]:
            for finding in collect_findings(turn, lens, standards):
                signature = tuple(finding.values())
                if signature in seen:
                    continue
                seen.add(signature)
                classification = finding["classification"]
                group = candidates[classification]
                group.append(dict(id=f"{classification[0]}{len(group) + 1}", **finding))
    except RuntimeError as error:
        reason = f"{receipt['turns'][-1]['name']}: {error}"
        receipt["reason"] = reason
        return "BLOCKED", f"Review incomplete. {reason}\n"

    unresolved = []
    notes = []

    verified = {classification: [] for classification in CLASSIFICATIONS}
    batches = [[finding] for finding in candidates["Blocking"]]
    if candidates["Suggestion"]:
        batches.append(candidates["Suggestion"])
    for batch in batches:
        first = batch[0]
        blocking = first["classification"] == "Blocking"
        name = f"verify-{first['id']}" if blocking else "verify-suggestions"
        target = unresolved if blocking else notes
        try:
            results = verify_findings(turn, name, batch, standards)
        except RuntimeError as error:
            target.append(f"{name}: {error}")
            continue
        for finding in batch:
            row = results[finding["id"]]
            if row["verdict"] == "UNRESOLVED":
                target.append(f"{finding['title']}: {row['reasoning']}")
            elif row["verdict"] != "FALSE POSITIVE":
                group = verified[row["classification"]]
                entry = {field: row[field] for field in (*FINDING_FIELDS, "reasoning")}
                group.append(entry)

    lines = ["# Code review", "", "Lenses: " + ", ".join(receipt["lenses"])]
    for classification, heading in (("Blocking", "Blockers"), ("Suggestion", "Suggestions")):
        if verified[classification]:
            lines.extend(["", f"## {heading}"])
        by_fix = {}
        for row in verified[classification]:
            key = (row["location"], row["fix"])
            by_fix.setdefault(key, []).append(row)
        for (location, fix), rows in by_fix.items():
            lines.extend(["", f"### {rows[0]['title']}", location])
            for trigger, reasoning in dict.fromkeys(
                (row["trigger"], row["reasoning"]) for row in rows
            ):
                lines.extend(["", trigger, "", f"Verification: {reasoning}"])
            lines.extend(["", f"Fix: {fix}"])
    if unresolved:
        lines.extend(["", "## Unresolved blockers", "", *(f"- {note}" for note in unresolved)])
    if notes:
        lines.extend(["", "## Unresolved suggestions", "", *(f"- {note}" for note in notes)])
    if verified["Blocking"]:
        status = "FINDINGS"
    elif unresolved:
        status = "BLOCKED"
        receipt["reason"] = "One or more proposed blockers could not be verified"
    else:
        status = "CLEAR"
    return status, "\n".join(lines) + "\n"
