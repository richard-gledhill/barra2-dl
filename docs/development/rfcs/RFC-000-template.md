---
title: RFC-NNN <short description>
status: Draft            # Draft | In review | Accepted | Rejected | Withdrawn | Implemented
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

<!-- A proposal starts as a GitHub issue. Write a file only when the design is too large to settle in an issue, or
     the owner asks (see rfcs/README.md). Save it as docs/development/rfcs/RFC-NNN-<title>.md, with the next free
     number, link it and the issue to each other, and open a pull request to review it. This template is RFC-000. -->

# RFC-NNN <short description>

**Reviewers:** <names>. **Decision by:** YYYY-MM-DD.

## Summary
<One paragraph: what you propose and why. A reader who stops here should still get the point.>

## Context
<Current state, the problem or requirement being solved (cite `<feature>-prd FR2`), and constraints.>

## Proposal
<The design: components, data flow, interfaces, data model changes. Add a diagram if it helps.
Include enough detail that someone else could build it.>

## Alternatives considered
| Option | Pros | Cons | Why not |
|--------|------|------|---------|
| <A (proposed)> | | | — |
| <B> | | | |
| Do nothing | | | |

## Risks and trade-offs
- <Risk>: likelihood/impact, then mitigation

## Security, privacy and cost
<Threats introduced, data handled, running cost. Write "No change" if that's the case.>

## Testing and rollout
- **Test plan:** <unit/integration/e2e; what proves it works. Reference testing/ rather than restating it.>
- **Rollout:** <feature flag, staged rollout, migration steps>
- **Rollback:** <how to undo it, and what triggers a rollback>
- **Observability:** <metrics, logs, alerts>

## Open questions
- [ ] <Question> (owner: <name>, due: <date>)

## Decision
<Filled in at close: Accepted / Rejected, date, by whom, and the ADR(s) that record it (linked both ways).>
