# Requirements

What the product should do and why: PRDs, product briefs and user stories. Written and owned by people, and
long-lived: a requirement outlasts the plans that build it.

- Name each doc `<feature>-prd.md`, for example `gridded-download-prd.md`, and start it from
  [`PRD-template.md`](PRD-template.md).
- Keep the doc's status in the `status:` field of its front matter: `Draft`, `Accepted`, `Done` or `Superseded`.
  Older docs have a `Status:` line instead. Update it when the work ships (`Done`) or a newer doc replaces it
  (`Superseded`, linking the replacement).
- The docs here titled `RFC-NNN` keep their numbers and stay here; see [`../rfcs/`](../rfcs/README.md).

The technical spec for the work goes in [`../plan/SPEC.md`](../plan/README.md), which links back to its requirement
here. Agents don't edit an existing doc here without asking, and create a new one only when asked.
