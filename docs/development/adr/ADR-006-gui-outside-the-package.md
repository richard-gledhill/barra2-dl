# ADR-006: The GUI lives in scripts/gui, outside the published package

Status: Accepted (the owner chose this on 2026-12-24, issue #196). Supersedes the GUI layout, extra and command in
[ADR-004](ADR-004-library-first-layering.md) and [ADR-005](ADR-005-gui-toolkit.md).

## Context

The GUI was a subpackage, `barra2_dl.gui`, installed with the `gui` extra and started with the `barra2-dl-gui` command.
The first PyPI release (issue #187) would make both public, and removing them later would break installs. A separate
wind-analysis app may use barra2-dl as a headless downloader, which would reduce the need for this GUI.

## Decision

- The GUI moves to `scripts/gui/`: `launch.py`, `gui_app.py`, and the notebook with its jupytext source. The wheel and
  the sdist contain only the library.
- barra2-dl stays a single package: no uv workspace and no separate GUI distribution (owner, 2026-12-23, issue #194).
- The toolkit is a uv dependency group, `gui`, which is not published. The GUI runs from a clone:
  `uv run --group gui python scripts/gui/launch.py`.
- The launcher still copies the notebook to a folder of the analyst's, so running it does not change the tracked one. It
  sets `PYTHONPATH` so that the copy's kernel finds `gui_app`.
- The rules of ADR-004 still apply and are still tested: the GUI imports only `__all__` names and `globals` constants,
  and the library never imports the GUI or a toolkit. Lint, types, tests and coverage still cover the GUI.

## Alternatives considered

- **Keep it in `src/`.** One `pip install` and one command, but the GUI becomes a public commitment.
- **A separate `barra2-dl-gui` distribution.** A second release train, with no dependency conflict to justify it.

## Consequences

- An analyst needs a clone (or a download of the repository) and uv, not one `pip install`. This is the main cost.
- `pip install "barra2-dl[gui]"` no longer installs the toolkit, and the `barra2-dl-gui` command is gone. A notebook the
  old command made needs one start with `--reset`.
- The GUI can change or be retired without a breaking release of the library.
