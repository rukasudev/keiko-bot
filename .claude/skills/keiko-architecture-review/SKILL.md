---
name: keiko-architecture-review
description: Use when the user asks for an architecture or conventions review of Keiko Bot code, e.g. "review my branch", "review this PR/diff", "check this file against Keiko conventions", "audit this directory", "does this follow the architecture", or "full architecture review". Supports four scopes chosen by the argument given - no argument or "branch" = current branch vs its base branch; a file path = that file; a directory path = that directory; "project"/"everything" = the entire codebase. Checks the YAML-first core principle and decision order (CLAUDE.md), every rule of .claude/rules/code-style.md, the design catalog (app/design/) as the source of every look, the planning contract's anti-patterns and exceptions, which exist only when a plan declares one (.claude/rules/implementation-planning.md §5), and the keiko-writing-style skill. Review-only - produces a structured findings report with Blocking/Important/Suggestion severities and never edits code.
---

# Keiko Architecture Review

You are performing a read-only architecture and conventions review of Keiko Bot code.
You MUST NOT modify any file: no edits, refactors, commits, YAML changes, copy rewrites,
or test fixes. You produce a report and an implementation direction. Only apply findings
if the user explicitly asks after seeing the report.

The standard you review against: **Python implements reusable capabilities. YAML combines
those capabilities to create commands, forms, and interaction flows.** Judge every finding
against the decision order in `CLAUDE.md`: YAML-only → reuse existing capability → new
generic reusable primitive → declared architecture exception.

## Scope resolution

Identify the scope first and state it explicitly at the top of the report (`Base branch`
only in branch mode):

```markdown
## Review scope
- Mode: current branch | file | directory | entire project
- Target: ...
- Base branch: ...
- Related context inspected: ...
```

Rules for every mode:
- If the user asked for a file or directory review without a path, ask for the path.
- If the target doesn't exist, suggest close matches (`git ls-files | grep -i <name>`) and
  ask; never silently substitute another target.
- Never silently widen the scope (a file review does not become a project audit). Reading
  surrounding code, YAML, callers, and tests for context is expected, but findings must
  stay focused on the selected target. Do not report unrelated legacy issues in branch,
  file, or directory mode unless the reviewed code depends on them.

**Current branch**: determine the base and diff against the merge base, including
committed, staged, unstaged, and untracked work:

```bash
BASE=$(gh pr view --json baseRefName -q .baseRefName 2>/dev/null) \
  || BASE=$(git symbolic-ref --short refs/remotes/origin/HEAD 2>/dev/null | sed 's|^origin/||') \
  || BASE=main
MERGE_BASE=$(git merge-base "origin/$BASE" HEAD)
git diff --name-status "$MERGE_BASE"   # committed + staged + unstaged
git status --porcelain                  # "??" lines = untracked files, read them directly
git diff "$MERGE_BASE" -- <paths>       # full content as needed
```

If the current branch IS the base branch or the diff is empty, say so and ask which scope
the user wants. Focus findings on code introduced or affected by the branch.

**File / directory**: analyze the given path; inspect its imports, callers, related form
YAML, localization keys, and tests as context.

**Entire project**: prioritize high-impact structural findings; group repeated instances
into patterns instead of listing every occurrence; distinguish the current architecture
from historical or isolated code; surface the biggest reuse and standardization
opportunities rather than an unstructured list of minor style issues. You MAY launch
parallel Explore agents, one per area (`app/commands`, `app/core`+`app/integrations`,
`app/forms`+`app/ui`, `app/design`, `app/languages`+`app/data`+`app/migrations`, tests);
give each the required-reading paths and the finding format below, then dedupe, classify
severity, and assemble the single report yourself.

## Required reading

Read these before producing findings (they are the review criteria; do not restate their
contents in the report beyond what a finding needs):

- `CLAUDE.md`: the core principle and the mandatory decision order; then what
  `CLAUDE.md`, "What to read, by kind of change" names for each kind of change the scope
  holds (a form or the engine, a command's folder, copy and its tokens, a screen, a YAML
  key, data, tests), before claiming a capability does or doesn't exist. When the scope
  touches shared infrastructure or test code, that is `docs/testing-strategy.md`: the
  regression workflow, the consumer contracts, the golden transcripts and the impact map
  the review must check against.
- `.claude/rules/code-style.md`: check every rule of it against the scope; these came from
  real review comments and repeat findings.
- `.claude/rules/implementation-planning.md`: decision order details and the anti-patterns
  list findings should cite. An architecture exception exists only where a plan declares
  it (`.claude/rules/implementation-planning.md` §5): the platform has none of its own,
  so code outside the architecture that no plan declared is a finding, never a known
  exception.
- The design catalog: `app/design/` is the source of every look (colour, picture, button
  style and emoji, row, text role); a look written in code is a finding, and
  `tests/forms/test_boundary.py` refuses it.
- `.claude/skills/keiko-writing-style/SKILL.md`: MANDATORY read whenever the scope touches
  what a user sees (`app/languages/`, a `copy.yml` or `form.yml`, the vocabulary, embeds,
  modals, buttons, notifications, errors): the source of truth for voice, Discord UI
  conventions, form structure and localization. Read the current file each time; never
  rely on a summary, and never copy its rules into this skill or the report.

## Review process

Follow all seven steps before writing findings.

1. **Understand the selected change** — what behavior it provides, how it is triggered,
   which YAML is involved, which components/services it uses, which state and persistence
   mechanisms it depends on, whether it introduces user-facing behavior.
2. **Search for existing equivalents** — similar commands, form steps, components, actions,
   validators, transforms, formatters, service methods, localization keys, buttons and
   state messages, and tests for similar behavior. Never report duplication without
   identifying the specific existing implementation that could be reused.
3. **Evaluate YAML-first compatibility** — is the behavior already fully configurable in
   YAML; composable from existing YAML capabilities; a small extension to an existing
   generic primitive; a new reusable primitive; or genuinely outside the architecture?
4. **Evaluate code reuse** — for every new method, class, handler, service, or helper:
   does an equivalent exist; does it duplicate logic; is it unnecessarily tied to one
   command; does it belong in an existing abstraction; does it have realistic reuse
   potential; does the abstraction make the implementation simpler or only more indirect?
   A new abstraction is not wrong merely for being new — judge it on these criteria.
5. **Evaluate architecture exceptions** — when code falls outside the architecture,
   explain what is outside the structure, why the existing structure does not support it,
   whether a generic extension is possible, whether the exception appears justified, how
   it should be isolated, and what technical debt it introduces. Never classify something
   as an exception without naming the architectural path it bypasses.
6. **Evaluate writing and UI conventions** (when relevant) — no user-facing strings
   hardcoded in Python; both `en-us` and `pt-br` covered; generic text keys reused;
   buttons/components and command-description voice per the writing-style skill; errors,
   success messages, and transitions match Keiko's personality; new forms follow the
   established interaction structure; no competing visual or writing pattern introduced.
7. **Code standards** — run `make lint` and
   `.venv/bin/python -m pytest tests/test_structure.py tests/forms/test_boundary.py -q`,
   and report each failing check under the code-style rule that names it in its "Held by"
   line (`.claude/rules/code-style.md`), quoting the check and the place it points at.
   Then read the scope against every rule whose "Held by" says review (a one-line
   narrative comment, the blank lines between blocks, a name that says what it holds, a
   function that reads as its steps, a helper used once): each one it breaks is a
   finding with the rule's number. `make fix` repairs what it can, so a layout failure
   it would fix is reported as "run `make fix`", never argued line by line.

**Code that arrived later** (a pull, another branch, a helper the base gained meanwhile)
gets the same method as the old code: what it is, why it exists, whether we would choose
it from scratch, and what replaces it if not. It is evidence and a constraint, judged
against the core principle, never a base to integrate as is: being newer does not make
it the design.

**Regression protection (mandatory when shared code changed).** When the scope modifies
a shared component, these are findings (`Testing and regression risk`): no regression
coverage; tests of the new consumer only; existing consumers not identified; a
command-specific fix for a generic failure; a bug fix without a permanent failing-first
test (`.claude/rules/bug-fix-protocol.md`). Verify the consumer contracts
(`pytest -m "shared_contract"`) were run, or run them yourself.

## Finding categories

Group findings under these categories when applicable; never create empty sections:
`YAML-driven architecture`, `Existing implementation reuse`, `Generic design`,
`Command-specific logic`, `Architecture exception`, `Configuration consistency`,
`Code style`, `Keiko writing style`, `Discord UI conventions`, `Localization`,
`Testing and regression risk`, `Documentation`.

## Severity levels

- **Blocking** — should not merge as is: breaks existing behavior; unsafe duplication in a
  critical path; bypasses an important shared mechanism; significant architectural
  conflict; violates required localization or user-facing constraints; high regression
  risk. Anything in `app/forms/` that names a command key, imports `discord` outside
  `app/forms/discord/`, blocks the event loop, or reaches another feature's document is
  Blocking (`tests/forms/test_boundary.py`, `tests/test_structure.py`).
- **Important** — works but should change: duplicates reusable logic; unnecessary
  command-specific behavior; misses an existing YAML-driven solution; new primitive too
  specific; avoidable maintenance cost; conflicts with established conventions.
- **Suggestion** — non-blocking improvement: clearer, more reusable, more consistent,
  easier to maintain, better documented or tested.

Do not inflate minor preferences into blocking findings.

## Finding format

Every finding needs evidence and a concrete recommendation, in this structure:

```markdown
### [Important] Command-specific validation duplicates an existing validator
**Location:** `path/to/file.py:120`
**What was found**
Explain the concrete implementation and why it is relevant.
**Existing capability**
Identify the existing file, function, component, YAML property, validator,
transform, formatter, or service that could be reused.
**Why it matters**
Explain the architectural, maintenance, consistency, or regression impact.
**Recommended change**
Describe how to implement the behavior using the existing structure or a
generic extension.
**Classification**
- Current implementation: command-specific logic
- Recommended approach: reuse existing capability
```

Generic recommendations like "Consider making this more reusable" are non-compliant: name
the existing capability, or describe the exact generic primitive that should be created.

## Running tests

Running pytest is non-mutating and allowed; never install dependencies, edit code to make
tests pass, or start services (`make run`, `make docker-up`). Record the exact commands and
their real results in the validation checklist — never claim tests passed without
executing them.

- Every scope: run the architectural contract suite once,
  `.venv/bin/python -m pytest tests/forms -q` (boundary, invariants, compiler, engine,
  adapter), and the code standards of step 7: `make lint` (ruff over the whole tree and
  `mypy --strict` over the typed layers, code-style rule 13) and
  `.venv/bin/python -m pytest tests/test_structure.py tests/forms/test_boundary.py -q`.
  A failure caused by the reviewed code is a Blocking finding. When it touches a
  YAML file or a schema, also run `tests/test_yaml_layout.py` and
  `tests/test_yaml_reference.py` (a stale reference means `make docs` was not run).
- File/directory: also run the matching tests (`tests/test_<module>.py`, else
  `git grep -l <symbol> tests/`). If none exist, record
  `Relevant tests executed: none found for <target>` and consider a test-coverage finding.
- Branch: run the tests for changed modules; escalate to `make test` when the diff touches
  the form platform or its registries, and to `pytest tests/behavioral/golden -q` when it
  touches anything an admin can see (a diff that changes what an admin sees needs a row
  in `docs/ux-changes.md`; a book that moved only because the tests changed needs none).
- Entire project: `make test` once, after exploration.

## Report format

Produce the final report in exactly this structure, findings ordered Blocking → Important
→ Suggestion. Omit fields that genuinely do not apply, except the architecture
classification. Include positive observations only when supported by evidence (correct
reuse of primitives, no command-specific branching, a genuinely generic new validator,
reused localization keys, writing-style compliance, regression tests for shared logic);
never add praise to balance the report.

```markdown
# Keiko Architecture Review
## Review scope
- Mode:
- Target:
- Base branch:
- Related context inspected:
## Executive summary
Summarize whether the selected scope follows the project's conventions.
## Architecture classification
- Primary approach:
- YAML-first compliance:
- Existing primitives reused:
- New reusable primitives:
- Command-specific logic:
- Architecture exceptions:
- Keiko writing-style impact:
- Overall risk:
## Findings
## Positive observations
## Reuse opportunities
Existing components or abstractions that should be used more broadly.
## Architecture exceptions
Justified and unjustified exceptions, separately.
## Recommended implementation direction
The preferred target structure, without rewriting the entire feature.
## Validation checklist
- Existing tests reviewed:
- Relevant tests executed:
- YAML compatibility checked:
- Localization checked:
- Keiko writing-style skill reviewed:
- Backward compatibility checked:
## Final assessment
Aligned with the current architecture | Aligned with minor improvements recommended |
Requires architectural adjustments | Conflicts with the current architecture
```

## Restrictions

- Do not ask for more formalism than the platform has: the definition schema
  (`app/forms/form/form_yaml.py`), the compiler and the `when` grammar are the whole
  contract; do not require a new DSL, a parser or an AST on top of them.
- Do not suggest a large refactor when a small reuse change solves the issue.
- Do not recommend YAML-only implementation when the behavior genuinely requires runtime code.
- Do not invent existing capabilities, and do not claim a component can be reused without
  inspecting it.
- Do not enforce personal style preferences that are not project conventions, and do not
  report formatting already handled by project tooling unless it reveals a larger problem.
