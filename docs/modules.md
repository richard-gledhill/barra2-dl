# Modules

## Public API and versioning

The public API is every name in the `__all__` of `convert`, `download`, `globals`, `mapping`, `merge` and `project`;
`project` is the entry point for whole runs: start there, and use the others for single steps. Names starting with `_` and everything in `scripts/`
(the notebook GUI included) are not covered. The [project-file format](project-file.md) that `load_project` reads and
the run summary that `site_result_to_dict` returns are covered too; the run summary carries a `schema_version`, the
project file has none. So are the options, `--json` output and exit codes of the
[`barra2-dl` command](how-to-use.md#command-line), but not the wording of its messages.

Treat the lists and dictionaries in `globals` as read-only: editing one changes it for the whole program. Copy it first,
for example `list(BARRA2_PRESETS['wind'])`, if you want to change it.

Releases follow [semantic versioning](https://semver.org/). Before 1.0 a breaking change comes only in a minor release
(such as 0.7.0), never in a patch release; from 1.0, only in a major release. A breaking change is marked with `!` after
the commit type and listed first in the GitHub release notes; the [changelog](changelog.md) is generated from the
commits at each release. From the first PyPI release on, a deprecated name warns with `DeprecationWarning` for at least
one minor release before it is removed.

## Reference

::: barra2_dl
    options:
      members: false

::: barra2_dl.convert

::: barra2_dl.download

::: barra2_dl.globals

::: barra2_dl.mapping

::: barra2_dl.merge

::: barra2_dl.project

The [notebook GUI](gui.md) is not part of the package; its code is in `scripts/gui/` in the repository.
