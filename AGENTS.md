# AGENTS.md

This file provides guidance to AI agents and Claude Code (claude.ai/code) when working with code in this repository.
`CLAUDE.md` imports it, together with `docs/development/conventions.md`.

## What this is

`barra2-dl` is a Python library for bulk-downloading BARRA2 atmospheric reanalysis
point data (wind, temperature, etc.) from the Bureau of Meteorology's NCI THREDDS
server, then merging and converting it for wind resource / energy assessment use.
It's a data-download-and-transform pipeline, not a service: build URLs → download
netCDF4 or csv files in parallel → merge them → derive wind speed/direction from u/v components → write csv or netCDF.
Domain language (BARRA2, AUS-11, AUST-04, `ua`/`va`, `phi_met`) is defined in [CONTEXT.md](CONTEXT.md) — use those terms.

**Before assuming a described feature is fully wired, check
[docs/development/backlog.md](docs/development/backlog.md)** — it lists the known bugs and deferred work. See
[docs/development/README.md](docs/development/README.md) for the full doc index.

## Development docs location

All development documentation lives under `docs/development/`, which is excluded from the docs site. These paths
override any default paths in skills or commands:

- Constraints: `docs/development/constraints.md` — the tool-enforced quality bar; read before writing code, never
  weaken it to make a change pass
- Conventions: `docs/development/conventions.md` — the judgement-based style guide. Don't change `conventions.md` or
  `constraints.md` without asking, and never to make them match code you just wrote; describe the change you want in
  your summary and let the user make or approve it
- Backlog: `docs/development/backlog.md` — deferred work and known bugs
- Requirements: `docs/development/requirements/`. Don't edit an existing requirements doc without asking.
- Spec: `docs/development/plan/SPEC.md`; plan: `docs/development/plan/plan.md`; task list:
  `docs/development/plan/todo.md`. When work ships, move all three into
  `docs/development/plan/archive/<YYYY-MM-feature>/`. If `plan/` already holds an unfinished plan for different work,
  stop and ask.
- ADRs: `docs/development/adr/`, format `ADR-NNN-title.md`; continue the existing sequence
- Proposals: start as a GitHub issue. Write `docs/development/rfcs/RFC-NNN-title.md` only when the design is too large
  to settle in an issue, or the owner asks, and link the issue and the file to each other (see its `README.md`)
- A hook (`.claude/hooks/guard_docs.py`) redirects misplaced development docs and blocks edits to `conventions.md` and
  `constraints.md`; follow its message, or ask the owner to make the edit
- Never write development docs into the site content under `docs/` outside `development/`. You may edit and add
  site pages and `zensical.toml` when a change needs it; add new pages to `nav` and run `make docs-test`.

## Commands

Dependency management is via uv.

```bash
uv sync --group gui       # install deps and the dev, docs and gui groups (run with `uv run <cmd>`)
make install              # uv sync --group gui; uv run pre-commit install
make lint                 # pre-commit run -a (incl. ruff check + ruff format); mypy src/barra2_dl tests scripts/gui; deptry src
make check                 # lockfile check; lint; uv pip check (what CI's `quality` job runs)
make test                 # uv run python -m pytest --doctest-modules --cov --cov-report=term-missing
make build                # uv build: sdist and wheel into dist/
make docs                  # uv run zensical serve
make docs-test             # published-page tests, then a strict zensical build
```

`make check` and `make test` together are "everything" — CI runs them as separate jobs
(`quality` and `tests-and-type-check`) rather than one combined target.

Running things individually:

```bash
uv run pytest tests/test_download.py            # single test file
uv run pytest tests/test_download.py::test_name  # single test
uv run mypy src/barra2_dl tests scripts/gui      # type check
uv run ruff check --exit-non-zero-on-fix          # ruff lint
uv run ruff format --check --diff                 # ruff format check
uv run deptry src                                 # unused/missing dependency check
uv run pre-commit run -a                          # all pre-commit hooks (ruff + generic file checks)
```

Notes on test config (`pyproject.toml` `[tool.pytest.ini_options]`):
- `--doctest-modules` is enabled, so docstring doctests in `src/barra2_dl/*.py` are collected and run as tests too.
- Coverage is configured in `[tool.coverage.*]` and reported by `make test` (`--cov`), which fails below 95%
  (`fail_under`). It is not in `addopts`, so a bare `pytest` run does not collect it.
- Tests that hit the real THREDDS server are skipped unless `BARRA2_LIVE=1`; everything else runs offline with
  `requests.Session.get` faked.
- `pytest-randomly` *is* active — it's an autoloading pytest plugin, so test order is randomized every run even without an explicit `addopts` entry (seed is printed at the top of each run).

CI (`.github/workflows/main.yml`) runs `quality` (pre-commit incl.
ruff, mypy, deptry, lockfile/pip checks), `tests-and-type-check` (`make test` + mypy,
matrixed over Python 3.12–3.14; a docs-only PR runs `quick-tests`, `make test` once, instead),
and `check-docs` (`make docs-test`). `ci-ok` aggregates them and is the only required check.
`.github/workflows/check-inventory.yml` compares the variable list with the server monthly; it is not part of `ci-ok`.
`.github/workflows/on-release-main.yml` checks that the release tag matches the `pyproject.toml`
version, regenerates the changelog and deploys the Zensical site to GitHub Pages
on a published GitHub release (requires Pages enabled via Settings → Pages →
Source: GitHub Actions). On a release (not a manual run) it also builds the package and, once the repository variable
`PUBLISH_TO_PYPI` is `true` (from 0.9.0), publishes it to PyPI by
Trusted Publishing; see "Releasing" in `CONTRIBUTING.md`.

## Architecture

The package (`src/barra2_dl/`) is a thin, functional pipeline of independent modules
with no class-based orchestrator. Whole runs go through the engine in `project.py`, which the README example, the
command line, the GUI and any other interface use (ADR-004); the example scripts chain the other modules by hand:

1. **`globals.py`** — static configuration: the BARRA2 point URL template
   (`BARRA2_URL`, with private fixed-field and bounding-box variants) with `.format()` placeholders
   for domain/frequency/variable/year/month/location/time range; the variable inventory
   (`BARRA2_VARS`, `BARRA2_VAR_INFO`) and named variable lists (`BARRA2_PRESETS`); the `(ua, va, height)` tuples
   in `BARRA2_WIND_VARS` used later by `convert.py`; and `BARRA2_INDEX`, the join
   key columns (`time`, `station`, lat, lon) used by `merge.py`. Two datasets are
   supported: AUS-11 (BARRA-R2) at 1hr and AUST-04 (BARRA-C2) at 1hr or 20min. Each name in `__all__`
   has a docstring under it, which puts it on the Modules page.

2. **`download.py`** — turns a variable list + point + date range into
   `(url, filename)` pairs (`point_data_urlfilenames`), one URL per variable per
   month (BARRA2 stores each variable/month combination as a separate remote
   file), then fetches them via `download_serial` or `download_multithread`
   (thread pool sized by `default_workers`, one fewer than the CPUs, or `workers=`). `list_variables` lists and
   searches the inventory, and `inventory_changes` compares it with the server. Each worker thread has its own
   `requests.Session`; requests are retried (`timeout=`, `retries=`). Downloads are idempotent: an existing
   file on disk is skipped rather than re-fetched, so re-running a script resumes
   rather than re-downloads. HTTP failures are logged as errors and returned, not raised.

3. **`merge.py`** — two routes. netCDF: `merge_netcdf_to_dataset` merges netCDF4 downloads into a CF-style xarray
   Dataset, wind speed and direction included, for every node selection; `write_csv` writes it as csv. csv:
   `merge_csvs_to_df` glob-reads all per-variable CSVs from a
   cache folder and outer-joins them on `BARRA2_INDEX` into one wide DataFrame,
   reconciling `_x`/`_y` suffix collisions from repeated joins
   (`_merge_suffix_columns`), and `write_df_csv` writes the converted frame.

4. **`convert.py`** — post-processes the merged DataFrame: for each `(ua, va)`
   pair in `BARRA2_WIND_VARS` present as columns, derives wind speed (`v*`) and
   meteorological direction (`v*_phi_met`) from the u/v components and appends
   them as new columns (`convert_wind_components`).

5. **`mapping.py`** — geo helpers: `Latitude`/`Longitude` are `float` subclasses
   that validate range on construction (±90 / ±180); `LatLonPoint` and
   `LatLonBBox` are dataclasses built on top of them. `nearest_nodes(point, domain, n)`
   returns the `GridNode`s around a point from two small NCSS box requests (the nodes
   always come from the server, never from arithmetic on a grid origin), and is the
   one place `mapping` reaches `download`, through a function-level import because
   `download` imports `mapping`. `Polygon` and `read_polygon` hold a site boundary.

6. **`project.py`** — the engine. `load_project` / `project_from_dict` turn a TOML project or a form's data into
   validated `Settings` and `Site`s; `plan_site` lists a run's files without a request; `run_site` downloads, merges and
   writes one site's output and run summary, and returns a `SiteResult` instead of raising; `fetch_site` does the same
   without writing, and returns the Dataset in a `SiteData`. It downloads presets only.

7. **`cli.py`** — the `barra2-dl` command (`run`, `point`): `argparse` over the engine. It is an interface, so it may print
   and imports only `__all__` names and `globals` constants.

The notebook GUI is outside the package, in `scripts/gui/` (ADR-006), and needs the `gui` dependency group (ipywidgets,
ipyleaflet, JupyterLab). `launch.py` copies the notebook, starts JupyterLab and imports no toolkit; `gui_app.py` is
`build_app() -> GuiApp`, the widgets and state, with the handlers as functions over it; `barra2_dl_gui.py` is the
jupytext source of the shipped `barra2_dl_gui.ipynb`, and a test fails if the two differ. The library never imports the
GUI, and the GUI imports only `__all__` names and `globals` constants. It is linted, type-checked and covered like `src`,
unlike the rest of `scripts/`. Its tests (`tests/test_gui.py`) use the fake NCSS server in `tests/fake_ncss.py`.

The steps chained by hand are in `scripts/example_barra2_dl_csv.py` and `scripts/example_barra2_dl_netcdf.py` (each also as a
Jupyter notebook of the same name, via jupytext `#%%` cell markers; keep each pair in step):
build URLs → `download_multithread` into a cache dir → `merge_csvs_to_df` →
`convert_wind_components` → write output CSV, or `to_dataset` → write netCDF. `docs/how-to-use.md` explains both.

## Conventions

- Requires Python ≥3.12; `globals.py` and `download.py` use 3.12+ `type` alias syntax
  (`type URLFilenamePair = tuple[str, str]`).
- Style is enforced by `ruff` alone (lint + format, config in `pyproject.toml`'s
  `[tool.ruff]`; wemake-python-styleguide/flake8/nitpick were removed) plus `mypy`
  (`[tool.mypy]`, *not* strict mode, but `disallow_untyped_defs = true`, so every function is annotated).
- Docstrings are Google-convention, checked by ruff's `D`/pydocstyle rules for presence and
  format only — there's no darglint equivalent checking a docstring's `Args`/
  `Returns` actually match the real signature. `--doctest-modules` means example
  code in docstrings must actually run. `ruff format` uses `quote-style = "single"`
  to match the existing codebase convention (ruff's own default is double quotes).
- Private/internal helpers are prefixed `_` (e.g. `_download_file`,
  `_list_months`) and generally excluded from a module's `__all__`; public API
  surface of each module is declared explicitly via `__all__`.
- Logging: every module sets up `logger = logging.getLogger(__name__)` with a
  `NullHandler`. The library never writes to stdout or configures logging; interfaces
  (the example scripts, the GUI) turn the messages on.
- `scripts/cache/` and `scripts/output/` hold example run artifacts (git-ignored
  working directories used by the example script), not source.
- Branches follow `<type>/<short-description>`, `<type>` being a Conventional Commits type
  (`feat`/`feature`, `fix`, `chore`, `docs`, `style`, `refactor`, `perf`, `test`, `build`, `ci`,
  `revert`) — e.g. `feature/config-command`, `chore/refactor-configs`. Checked, advisory-only,
  by `.github/workflows/branch-naming.yml`.

## Verifying your work

Verify any change to code, tests, config, or dependencies before reporting the task complete.
Docs-only changes and questions don't need the full suite.

### While developing: targeted checks

Run the narrowest check that exercises what you changed, e.g.:
```bash
uv run pytest tests/test_convert.py -k calculate_wind_speed
uv run deptry src
```
These are for fast iteration; they don't replace full verification.

### Before reporting complete: full verification

```bash
make check   # uv lock --locked, pre-commit run -a, mypy, deptry, uv pip check
make test    # uv run python -m pytest --doctest-modules --cov (fails below 95% coverage)
```

- If pre-commit auto-fixes files, review the changes and rerun `make check`.
  If it still isn't clean after two reruns, stop and report.
- If `uv lock --locked` fails because you changed dependencies, run `uv lock` and include the lockfile in your change.

### Rules

- Fix the code, not the check. Never skip, delete, or weaken a test, and never silence a check:
  no `# type: ignore`, `# noqa`, `SKIP=`, `--no-verify`, or loosened mypy/deptry/pre-commit config,
  unless I've asked for it.
- If you believe a test is wrong, explain why in your final response before changing it.
- Add or update tests for any behavior you change.
- If a failure persists that you can't fix, or that existed before your change, or is caused by the
  environment (network, missing tools), stop. Don't report the task as complete. Say what failed and why.

### Final report

List each verification command you ran with pass/fail. For any failure, include the relevant output.
Don't report a command as passing unless you ran it after your last change.
