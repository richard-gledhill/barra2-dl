"""This module checks the development-docs layout, that the docs build excludes it, and the guard hook's set-up."""

import json
import re
import tomllib
from pathlib import Path

import pytest

ROOT = Path(__file__).parent.parent
DEV_DOCS = ROOT / 'docs' / 'development'
SUBFOLDERS = ['requirements', 'plan', 'rfcs', 'adr', 'architecture', 'testing', 'research']
TEMPLATES = ['requirements/PRD-template.md', 'rfcs/RFC-000-template.md', 'adr/ADR-000-template.md']


def test_dev_docs_index_exists() -> None:
    """The development docs have an index."""
    assert (DEV_DOCS / 'README.md').is_file()


@pytest.mark.parametrize('folder', SUBFOLDERS)
def test_dev_docs_subfolder_has_readme(folder: str) -> None:
    """Each development docs folder says what goes in it."""
    assert (DEV_DOCS / folder / 'README.md').is_file()


def test_dev_docs_plan_archive_exists() -> None:
    """Finished plans have somewhere to go."""
    assert (DEV_DOCS / 'plan' / 'archive').is_dir()


@pytest.mark.parametrize('template', TEMPLATES)
def test_dev_docs_template_exists(template: str) -> None:
    """Each document type with a template has it."""
    assert (DEV_DOCS / template).is_file()


@pytest.mark.parametrize('name', ['conventions.md', 'constraints.md'])
def test_dev_docs_protected_file_exists(name: str) -> None:
    """The files the guard hook protects are where it expects them."""
    assert (DEV_DOCS / name).is_file()


def test_docs_site_excludes_development_folder() -> None:
    """The site config, `zensical.toml` or else `mkdocs.yml`, keeps the development docs unpublished."""
    zensical = ROOT / 'zensical.toml'
    if zensical.is_file():
        excluded = tomllib.loads(zensical.read_text(encoding='utf-8'))['project']['exclude_docs']
    else:
        # read as text: mkdocs.yml has tags a safe YAML load rejects
        config = (ROOT / 'mkdocs.yml').read_text(encoding='utf-8')
        block = re.search(r'^exclude_docs: \|\n((?:[ \t]+.*\n)+)', config, re.MULTILINE)
        assert block is not None
        excluded = block[1]
    assert 'development/' in excluded.split()


def test_adr_dir_points_at_adr_folder() -> None:
    """ADR tools are pointed at the ADR folder."""
    assert (ROOT / '.adr-dir').read_text(encoding='utf-8').strip() == 'docs/development/adr'


def test_hook_settings_register_guard_script() -> None:
    """Claude Code is told to run the guard hook before a write."""
    settings = json.loads((ROOT / '.claude' / 'settings.json').read_text(encoding='utf-8'))
    (entry,) = settings['hooks']['PreToolUse']
    assert entry['matcher'] == 'Write|Edit|MultiEdit'
    assert 'guard_docs.py' in entry['hooks'][0]['command']
    assert (ROOT / '.claude' / 'hooks' / 'guard_docs.py').is_file()
