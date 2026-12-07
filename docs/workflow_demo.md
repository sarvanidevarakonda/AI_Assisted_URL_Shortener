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

Run the workflow tool with the requirement you want to analyze:

    python tools/requirement_workflow.py --template "Add OAuth support" > spec.json
    python tools/requirement_workflow.py --check spec.json
    python tools/requirement_workflow.py --render spec.json

The tool classifies the requirement as greenfield, brownfield, or
ambiguous based on keyword markers. This is a hint, not a decision --
the engineer confirms or overrides.

## Three worked examples

### 1. Greenfield -- URL shortener

Source: tools/specs/url_shortener_example.json

The full requirement the app was built for. Includes:

- The eventual-consistency assumption (clicks land via worker, not synchronously)
- Failure-mode assumptions (Redis down -> DB fallback, never 5xx redirect)
- Eight sequenced tasks with dependencies
- Six acceptance checks, each with a runnable pytest command
- Four risks, including the multi-instance consumer-name trap

    python tools/requirement_workflow.py --render tools/specs/url_shortener_example.json

### 2. Brownfield -- OAuth on top of existing API-key auth

Source: tools/specs/brownfield_example.json

Shows how the workflow handles extend-existing-system requirements:

- Backward-compat is the first ambiguity
- The regression suite is its own sequenced task (T7), not an afterthought
- The migration risk is marked high with a test-on-a-dump mitigation
- The proposed artifacts include a regression test that proves the extension didn't break anything

    python tools/requirement_workflow.py --render tools/specs/brownfield_example.json

### 3. Ambiguous -- Make the service faster

Source: tools/specs/ambiguous_example.json

Shows how the workflow refuses to guess when a requirement is not actionable:

- The interpreted problem is this is not actionable as stated
- Tasks T1-T3 are measurement and alignment, not code
- T4 (the only code task) explicitly says cannot be planned before measurement
- The acceptance checks require a signed-off numeric target before T4 starts

This is the key demonstration that the workflow is engineer-led, not autonomous:
when the requirement is ambiguous, the workflow produces questions, not code.

    python tools/requirement_workflow.py --render tools/specs/ambiguous_example.json

## What this workflow is not

- Not an autonomous agent. It never decides what to build.
- Not a code generator. Proposed artifacts are described in the spec, not emitted by the tool.
- Not a replacement for design review.
