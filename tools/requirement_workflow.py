#!/usr/bin/env python3
"""Requirement-to-engineering workflow.

Engineer-led, not autonomous. The tool accepts a requirement, produces a
structured worksheet with all seven required sections (see SCHEMA below),
and renders a filled-in spec as reviewable Markdown. It never invents
engineering decisions — the engineer fills the spec; the tool enforces
structure so review is repeatable across requirements.

Usage:
    # Generate a blank worksheet for a new requirement
    python tools/requirement_workflow.py --template "Add OAuth support" > spec.json

    # Render a filled spec as Markdown
    python tools/requirement_workflow.py --render tools/specs/url_shortener_example.json

    # Validate a spec has every required section filled in
    python tools/requirement_workflow.py --check tools/specs/url_shortener_example.json
"""
from __future__ import annotations

import argparse
import json
import re
import sys
# Force UTF-8 output so the tool works on Windows consoles (cp1252 can't
# render em-dashes / arrows that may appear in user-supplied specs).
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")
from datetime import date
from pathlib import Path

SCHEMA = {
    "requirement": str,
    "category": str,           # greenfield | brownfield | ambiguous
    "author": str,
    "date": str,               # ISO 8601
    "interpreted_problem": str,
    "ambiguities_and_assumptions": list,   # [{question, assumption}]
    "sequenced_tasks": list,               # [{id, title, description, depends_on}]
    "ai_prompts": list,                    # [{task_id, prompt, purpose}]
    "proposed_artifacts": dict,            # {code: [..], api: [..], tests: [..]}
    "acceptance_checks": list,             # [{id, check, how_to_verify}]
    "risks": list,                         # [{risk, mitigation, severity}]
}

BROWNFIELD_MARKERS = ("existing", "extend", "add to", "migrate", "refactor", "legacy")
AMBIGUOUS_MARKERS = ("faster", "better", "improve", "modernize", "clean up", "scale")


def classify(requirement: str) -> str:
    text = requirement.lower()
    if any(m in text for m in BROWNFIELD_MARKERS):
        return "brownfield"
    if any(m in text for m in AMBIGUOUS_MARKERS):
        return "ambiguous"
    return "greenfield"


def extract_keywords(requirement: str) -> list[str]:
    stop = {
        "the", "a", "an", "and", "or", "to", "for", "of", "in", "on", "with",
        "add", "make", "build", "create", "support", "need", "needs", "must",
        "should", "will", "can", "we", "i", "it", "is", "are", "be", "our",
    }
    words = re.findall(r"[a-zA-Z][a-zA-Z0-9_-]+", requirement.lower())
    seen = []
    for w in words:
        if w not in stop and w not in seen:
            seen.append(w)
    return seen[:12]


def template(requirement: str) -> dict:
    return {
        "requirement": requirement,
        "category": classify(requirement),
        "author": "<engineer name>",
        "date": date.today().isoformat(),
        "interpreted_problem": (
            "TODO: restate the requirement in one paragraph. Include the "
            "actor, the action, and the outcome the actor expects. Keywords "
            f"extracted: {', '.join(extract_keywords(requirement))}"
        ),
        "ambiguities_and_assumptions": [
            {"question": "TODO: list an open question", "assumption": "TODO: state the working assumption"}
        ],
        "sequenced_tasks": [
            {"id": "T1", "title": "TODO", "description": "TODO", "depends_on": []}
        ],
        "ai_prompts": [
            {"task_id": "T1", "prompt": "TODO: the exact prompt sent to the AI", "purpose": "TODO: what you wanted"}
        ],
        "proposed_artifacts": {
            "code": ["TODO: path/to/file.py — what it does"],
            "api": ["TODO: METHOD /path — request/response contract"],
            "tests": ["TODO: tests/test_x.py::test_y — what it proves"],
        },
        "acceptance_checks": [
            {"id": "A1", "check": "TODO", "how_to_verify": "TODO: command or manual step"}
        ],
        "risks": [
            {"risk": "TODO", "mitigation": "TODO", "severity": "medium"}
        ],
    }


def validate(spec: dict) -> list[str]:
    errors: list[str] = []
    for key, kind in SCHEMA.items():
        if key not in spec:
            errors.append(f"missing key: {key}")
            continue
        if not isinstance(spec[key], kind):
            errors.append(f"{key}: expected {kind.__name__}, got {type(spec[key]).__name__}")
    if spec.get("category") not in ("greenfield", "brownfield", "ambiguous"):
        errors.append("category must be greenfield | brownfield | ambiguous")

    # Empty-section checks (a filled spec has at least one real entry per list)
    for list_key in ("ambiguities_and_assumptions", "sequenced_tasks",
                     "ai_prompts", "acceptance_checks", "risks"):
        if isinstance(spec.get(list_key), list) and not spec[list_key]:
            errors.append(f"{list_key}: must have at least one entry")

    arts = spec.get("proposed_artifacts") or {}
    for a in ("code", "api", "tests"):
        if not arts.get(a):
            errors.append(f"proposed_artifacts.{a}: must have at least one entry")

    # Detect unedited TODO markers
    rendered = json.dumps(spec)
    if "TODO" in rendered:
        errors.append("spec still contains TODO markers — fill them in before --render")

    return errors


def render_markdown(spec: dict) -> str:
    lines: list[str] = []
    add = lines.append

    add(f"# Requirement: {spec['requirement']}")
    add("")
    add(f"- **Category:** {spec['category']}")
    add(f"- **Author:** {spec['author']}")
    add(f"- **Date:** {spec['date']}")
    add("")

    add("## 1. Interpreted problem")
    add("")
    add(spec["interpreted_problem"])
    add("")

    add("## 2. Ambiguities & assumptions")
    add("")
    add("| Question | Assumption |")
    add("|---|---|")
    for item in spec["ambiguities_and_assumptions"]:
        add(f"| {item.get('question', '')} | {item.get('assumption', '')} |")
    add("")

    add("## 3. Sequenced tasks")
    add("")
    add("| ID | Title | Depends on | Description |")
    add("|---|---|---|---|")
    for t in spec["sequenced_tasks"]:
        deps = ", ".join(t.get("depends_on") or []) or "—"
        add(f"| {t.get('id','')} | {t.get('title','')} | {deps} | {t.get('description','')} |")
    add("")

    add("## 4. AI prompts / assistance points")
    add("")
    for p in spec["ai_prompts"]:
        add(f"- **{p.get('task_id','')}** — _{p.get('purpose','')}_")
        add(f"  > {p.get('prompt','')}")
    add("")

    add("## 5. Proposed artifacts")
    add("")
    for kind in ("code", "api", "tests"):
        add(f"### {kind.capitalize()}")
        add("")
        for item in spec["proposed_artifacts"].get(kind, []):
            add(f"- {item}")
        add("")

    add("## 6. Acceptance checks")
    add("")
    add("| ID | Check | How to verify |")
    add("|---|---|---|")
    for a in spec["acceptance_checks"]:
        add(f"| {a.get('id','')} | {a.get('check','')} | {a.get('how_to_verify','')} |")
    add("")

    add("## 7. Risks")
    add("")
    add("| Risk | Mitigation | Severity |")
    add("|---|---|---|")
    for r in spec["risks"]:
        add(f"| {r.get('risk','')} | {r.get('mitigation','')} | {r.get('severity','medium')} |")
    add("")

    return "\n".join(lines)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--template", metavar="REQUIREMENT", help="Emit a blank spec JSON for this requirement")
    ap.add_argument("--render", metavar="SPEC_JSON", help="Render a filled spec as Markdown")
    ap.add_argument("--check", metavar="SPEC_JSON", help="Validate a spec has every required section")
    args = ap.parse_args()

    if args.template:
        print(json.dumps(template(args.template), indent=2))
        return 0

    if args.render or args.check:
        path = Path(args.render or args.check)
        if not path.exists():
            print(f"error: {path} not found", file=sys.stderr)
            return 2
        spec = json.loads(path.read_text(encoding="utf-8"))

        if args.check:
            errors = validate(spec)
            if errors:
                print(f"INVALID spec: {path}")
                for e in errors:
                    print(f"  - {e}")
                return 1
            print(f"OK: {path} has all required sections")
            return 0

        errors = validate(spec)
        if errors:
            print(f"warning: rendering despite issues in {path}:", file=sys.stderr)
            for e in errors:
                print(f"  - {e}", file=sys.stderr)
        print(render_markdown(spec))
        return 0

    ap.print_help()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())