# Requirement-to-engineering workflow

A small, demonstrable tool that lets a reviewer enter a requirement and see
structured output. This is **engineer-led**, not an autonomous agent: the
tool enforces structure, the engineer fills the analysis.

## What it produces

Every requirement is rendered with seven sections:

1. **Interpreted problem** -- restated in one paragraph with extracted keywords
2. **Ambiguities & assumptions** -- open questions and the working assumption for each
3. **Sequenced tasks** -- with explicit dependencies (what blocks what)
4. **AI prompts / assistance points** -- the exact prompts used, tied to tasks
5. **Proposed artifacts** -- code paths, API contracts, tests
6. **Acceptance checks** -- each with a verification command
7. **Risks** -- each with a mitigation and a severity

## How to run it

```bash
# Generate a worksheet for a new requirement
python tools/requirement_workflow.py --template "Add OAuth support" > spec.json

# Fill in the spec (engineer's job)
# ... edit spec.json ...

# Validate it has every section filled in
python tools/requirement_workflow.py --check spec.json

# Render as Markdown for review
python tools/requirement_workflow.py --render spec.json