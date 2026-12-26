# How to contribute

## Dependencies

We use [uv](https://github.com/astral-sh/uv) to manage the dependencies.
You need the version set by `required-version` in `pyproject.toml`, or newer.

To install them, and the pre-commit hooks:

```bash
make install
```

Without `make`, run `uv sync --group gui` and `uv run pre-commit install`.

To run a command inside the `virtualenv` prefix it with `uv run`, e.g. `uv run pytest`. The commands below leave the
prefix out.

## One magic command

Run `make check`, `make test` and `make docs-test` to run everything we have!

## Tests

We use `pytest` for tests and [`ruff`](https://github.com/astral-sh/ruff) (lint + format) for
code style, plus [`deptry`](https://github.com/fpgmaas/deptry) to catch unused/missing dependencies.

To run all tests:

```bash
pytest
```

CI runs them on each supported Python. To do that locally (optional), run `uvx --with tox-uv tox` (see `tox.ini`).

To run linting:

```bash
ruff check .
ruff format --check --diff .
```

Directories excluded from `ruff` (`.venv`, `.git`, `build`, etc.) are configured in
`pyproject.toml`'s `[tool.ruff]` section. These steps are mandatory during the CI, and
`make lint` / `make check` run them all together (see [Makefile](https://github.com/open-renewables/barra2-dl/blob/main/Makefile)).

## Type checks

We use `mypy` to run type checks on our code.
To use it:

```bash
mypy src/barra2_dl tests scripts/gui
```

Every function must be annotated (`disallow_untyped_defs`). This step is mandatory during the CI.

## Submitting your code

We use [trunk based](https://trunkbaseddevelopment.com/) development.

What the point of this method?

1. We use protected `main` branch,
   so the only way to push your code is via pull request
2. We use short-lived topic branches: to implement a new feature or to fix a bug
   create a new branch named `<type>/<short-description>`, where `<type>` is a
   [Conventional Commits](https://www.conventionalcommits.org/) type (`feat`/`feature`, `fix`,
   `chore`, `docs`, `style`, `refactor`, `perf`, `test`, `build`, `ci`, `revert`),
   e.g. `fix/readme-example` or `chore/update-gitignore`.
   The `Branch naming` workflow checks this on every pull request (Dependabot branches are exempt)
3. Then create a pull request to `main` branch
4. We use `git tag`s and GitHub releases to make releases, so we can track what has changed
   since the latest release. Publishing a release also deploys the documentation site and, from 0.9.0,
   publishes the package to PyPI

So, this way we achieve an easy and scalable development process
which frees us from merging hell and long-living branches.

In this method, the latest version of the app is always in the `main` branch.

### Before submitting

Before submitting your code please do the following steps:

1. Run `pytest` to make sure everything was working before
2. Add any changes you want
3. Add tests for the new changes. The tests run offline; set `BARRA2_LIVE=1` to also run those that use the real server
4. Edit documentation if you have changed something significant
5. Write [Conventional Commits](https://www.conventionalcommits.org/) messages
   (e.g. `fix: ...`, `feat: ...`, `docs: ...`). Do not edit `CHANGELOG.md` by hand:
   the release workflow regenerates it from the commit history for the published docs
6. Run `pytest` again to make sure it is still working
7. Run `mypy` to ensure that types are correct
8. Run `ruff check` and `ruff format --check` to ensure that style is correct
9. Run `make docs-test` to check that only user pages are published and the docs build cleanly

Or just run `make check`, `make test` and `make docs-test`, which run all of the checks above.

## Releasing

1. Open a pull request that changes the version in `pyproject.toml` and in the `barra2-dl` entry of `uv.lock`, and merge
   it. Edit both by hand: an older uv rewrites the whole lockfile in an older format. `uv lock --locked` checks them
2. Publish a GitHub release tagged `vX.Y.Z`, matching that version. List any breaking changes first in its notes

Publishing the release runs `.github/workflows/on-release-main.yml`, which deploys the documentation and publishes the
package to PyPI. The PyPI step is skipped until the repository variable `PUBLISH_TO_PYPI` is `true`; the first PyPI
version will be 0.9.0. A manual run of that workflow redeploys the documentation only.

### One-time setup (repository owner)

PyPI publishing uses [Trusted Publishing](https://docs.pypi.org/trusted-publishers/), so there is no API token. Before
the first release:

- On PyPI, add a pending trusted publisher: project `barra2-dl`, owner `open-renewables`, repository `barra2-dl`,
  workflow `on-release-main.yml`, environment `pypi`
- On GitHub, create the environment `pypi`, restricted to `v*` tags, optionally with a required reviewer
- On GitHub, set the repository variable `PUBLISH_TO_PYPI` to `true` just before publishing 0.9.0

## Other help

You can contribute by spreading a word about this library.
It would also be a huge contribution to write
a short article on how you are using this project.
You can also share your best practices with us.
