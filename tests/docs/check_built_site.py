"""Checks the built docs site in site/: the nav pages are there and nothing from docs/development/ is.

The name keeps this out of the default test run, which has no built site. `make docs-test` passes it to pytest by path,
after the build, so a change in how Zensical reads the config is caught.
"""

from pathlib import PurePosixPath

from test_docs_published import ROOT, load_project, nav_pages

SITE = ROOT / 'site'


def test_built_site_has_nav_pages() -> None:
    """Each nav page is built at its URL."""
    for page in nav_pages(load_project(ROOT)['nav']):
        path = PurePosixPath(page)
        folder = path.parent if path.stem == 'index' else path.with_suffix('')
        assert (SITE / folder / 'index.html').is_file(), f'{page} is missing from the built site'


def test_built_site_has_no_development_docs() -> None:
    """No page, search entry or sitemap entry comes from docs/development/."""
    assert not (SITE / 'development').exists()
    for index in ('search.json', 'sitemap.xml'):
        assert 'development/adr' not in (SITE / index).read_text(encoding='utf-8'), index
