# Testing

The test strategy and known gaps.

- **Level:** unit tests per module in `tests/test_<module>.py`, plus doctests collected by `--doctest-modules`.
- **Offline by default:** `requests.Session.get` is faked, files go to `tmp_path`. Tests that hit the real THREDDS server
  run only with `BARRA2_LIVE=1`. A monthly workflow (`check-inventory.yml`) runs the one that compares the variable list.
- **Coverage:** line and branch on `src` and `scripts/gui`, reported by `make test`, which fails below 95% (`fail_under` in
  `pyproject.toml`).
- **Known bugs** are pinned as strict `xfail` tests; see [`../backlog.md`](../backlog.md).
- **Manual checks** (Windographer import of the csv header, running the example scripts and notebooks) are in
  [`manual-checks.md`](manual-checks.md), with a table for recording results.
- **Docs:** `tests/test_docs.py` checks the project-file reference against the loader, and `tests/docs/` checks which pages
  are published (`make docs-test`).
- **Gaps:** `scripts/example_barra2_dl_*.py` are not tested, because they download data. The Python examples in the README
  and `docs/how-to-use.md` aren't either.
