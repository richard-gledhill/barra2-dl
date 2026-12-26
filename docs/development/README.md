# Development docs

Everything about *building* this project lives here. This folder is excluded from the docs site
(`exclude_docs` in `zensical.toml`), so nothing in it is published. Anything users should read belongs in
the published part of `docs/`, one level up.

| Path | What goes there |
|---|---|
| [`constraints.md`](constraints.md) | The measured, tool-enforced quality bar. Project-wide and long-lived. Read before writing code; never weaken it to make a change pass. Only the owner changes it. |
| [`conventions.md`](conventions.md) | The judgement-based style guide. Read before writing code. Only the owner changes it. |
| [`backlog.md`](backlog.md) | Deferred work and known bugs, not yet scheduled. |
| [`requirements/`](requirements/README.md) | PRDs, product briefs and user stories. Human-owned and long-lived. |
| [`plan/`](plan/README.md) | The current piece of work: `SPEC.md`, `plan.md` and `todo.md`, plus an `archive/` of finished work. |
| [`rfcs/`](rfcs/README.md) | Requests for change too large for a GitHub issue, `RFC-NNN-title.md`. |
| [`adr/`](adr/README.md) | Architecture decision records, `ADR-NNN-title.md`, sequential, never deleted. |
| [`architecture/`](architecture/README.md) | Overview, diagrams, data model. |
| [`testing/`](testing/README.md) | Test strategy and known gaps. |
| [`references/`](references/README.md) | External material the project relies on. |
| [`research/`](research/README.md) | Time-boxed research notes that inform a decision, with sources and recommendations. |

`requirements/`, `rfcs/` and `adr/` each hold a template to copy: `PRD-template.md`, `RFC-000-template.md` and
`ADR-000-template.md`.

A proposal starts as a GitHub issue. Write a file in [`rfcs/`](rfcs/README.md) only when the design is too large to
settle in an issue, or the owner asks, and link the issue and the file to each other.

## From backlog to shipped work

1. **Backlog**: an item in [`backlog.md`](backlog.md) is picked up when it is next in line.
2. **Requirement** (if the item is a feature): a person writes `requirements/<feature>-prd.md` with `Status: Draft`,
   and marks it `Accepted` when it is ready to build.
3. **Proposal**: a design question that needs discussion is raised as a GitHub issue, or, if it is too large for one,
   as a file in `rfcs/` linked from the issue.
4. **ADR**: a decision that outlives the work is recorded in `adr/`.
5. **Plan**: write `plan/SPEC.md`, linking its requirement, then `plan.md` and `todo.md`. Build against them.
6. **Archive**: when the work ships, move the spec, plan and todo together into `plan/archive/YYYY-MM-<feature>/`,
   set the requirement's status to `Done`, and remove the item from the backlog.

See [AGENTS.md](../../AGENTS.md) for the paths agents must use.
