---
title: ADR-NNN <short description>
status: Proposed         # Proposed | Accepted | Deprecated | Superseded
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

<!-- Save as docs/development/adr/ADR-NNN-<title>.md, continuing the existing sequence (see .adr-dir).
     This template is ADR-000; real ADRs start at ADR-001.
     Never delete or renumber an ADR. To change a decision, write a new ADR, set this one's status to
     Superseded, and link the two with `supersedes` and `superseded-by`. -->

# ADR-NNN <Short title phrased as the decision, e.g. "Use PostgreSQL for primary storage">

## Context and problem
<The forces at play and the question being decided. 2–5 sentences.>

## Decision drivers
- <Requirement, constraint or quality attribute that matters most>
- <…>

## Options considered
1. <Option A>
2. <Option B>
3. <Option C>

## Decision
**Deciders:** <names>. **Consulted:** <names, optional>. **Informed:** <names, optional>.

Chosen: **<Option A>**, because <the reason, tied to the drivers>.

## Consequences
- Good: <benefit>
- Bad: <cost or new constraint we accept>
- Neutral: <follow-up work, things to watch>

## Confirmation
<How we'll know the decision is being followed or still holds: a test, lint rule, review check or metric.
Also when to revisit it, if relevant.>

## Options in detail (optional)
### <Option B>
- Pro: <…>
- Con: <…>
