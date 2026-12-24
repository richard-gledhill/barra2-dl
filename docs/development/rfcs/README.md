# Requests for change

A request for change (RFC) is a design question or proposed change that is discussed before it is built.

**A proposal starts as a GitHub issue.** Write a file in this folder only when the design is too large to settle in an
issue, or the owner asks. Link the issue from the RFC (`issue:` in its front matter) and the RFC from the issue. The
design text lives in one of the two, not both.

## Writing an RFC file

- Copy [`RFC-000-template.md`](RFC-000-template.md) to `RFC-NNN-title.md`, for example `RFC-008-export-formats.md`.
  Its front matter lists the allowed statuses. RFCs are never deleted; a rejected or withdrawn one keeps its file and
  status.
- Open a pull request that adds the file in status `Draft`, and set it to `In review` when it is ready for comments.
  Discussion happens on the pull request; fold what is agreed back into the file.
- Once decided, fill in the Decision section and set the status, merge the pull request, record the outcome as an ADR
  in [`../adr/`](../adr/README.md), and link the ADR and the RFC to each other.

## Numbering

RFC-001 to RFC-007 were written before this folder existed and stay where they are, as requirements documents in
[`../requirements/`](../requirements/README.md). RFC-004 was dropped and its number retired, and RFC-006 (export to
wind software) is planned in the
[roadmap](../requirements/wind-engineering-roadmap-prd.md). New files continue from the next free number, which is
RFC-008. `RFC-000-template.md` is the template, not an RFC.
