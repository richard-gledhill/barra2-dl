---
title: <Feature or product area>
status: Draft            # Draft | Accepted | Done | Superseded
owner: <name>
created: YYYY-MM-DD
updated: YYYY-MM-DD
links:                   # leave blank any that don't apply
  issue: <#issue or URL>
  prd: <requirements/<feature>-prd.md>
  rfcs: <RFC-NNN>
  adrs: <ADR-NNN>
  supersedes: <document this one replaces>
  superseded-by: <document that replaces this one>
---

<!-- Product requirements document (PRD). Save as docs/development/requirements/<feature>-prd.md.
     Human-owned. Agents: don't edit an existing PRD without asking. -->

# <Feature or product area>

## Problem
<What is wrong or missing today, for whom, and how we know (data, feedback, incidents). 2–4 sentences.>

## Users and use cases
- <User type>: <what they need to do and why>
- <User type>: <…>

## Goals
- <Outcome we want, phrased as a user or business result>

## Non-goals
- <Explicitly out of scope>

## Requirements
Functional (FR) and non-functional (NFR) requirements are numbered within this PRD. Cite them as `<feature>-prd FR2`.
Never reuse or renumber them.

| ID | Requirement | Priority |
|----|-------------|----------|
| FR1 | <The system must …> | Must |
| FR2 | <The system should …> | Should |
| FR2.1 | <A detail of FR2 …> | Should |
| NFR1 | <Performance, security, accessibility, cost or compliance limit for this feature only> | Must |

Project-wide non-functional limits live in `docs/development/constraints.md`; don't repeat them here.

## Success metrics
- <Metric>: <baseline> → <target> by <date>

## Constraints and assumptions
- <Deadline, budget, platform, dependency, or an assumption that could prove false>

## Open questions
- [ ] QU-1 <Question> (owner: <name>, needed by: <date>, default if unanswered: <answer>)

## Delivery
<Filled in as work ships: SPEC/plan archive folder(s) (`plan/archive/YYYY-MM-<feature>/`), release version, and anything deferred.>
