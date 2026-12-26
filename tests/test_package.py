"""This module contains package-level structure tests."""

import ast
import importlib
import multiprocessing
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import pytest

import barra2_dl

SRC = Path(barra2_dl.__file__).parent
GUI = Path(__file__).parent.parent / 'scripts' / 'gui'
INTERFACES = [*GUI.glob('*.py'), *SRC.glob('cli.py')]
# the interface layers, and the toolkits the gui dependency group brings
INTERFACE_MODULES = ('gui_app', 'launch', 'barra2_dl.gui', 'barra2_dl.cli')
TOOLKITS = ('ipywidgets', 'ipyleaflet', 'jupyterlab', 'IPython')
MODULES = ['cli', 'convert', 'download', 'globals', 'mapping', 'merge', 'project']


def _imports(path: Path) -> list[ast.Import | ast.ImportFrom]:
    """Return every import statement in a source file."""
    return [
        node
        for node in ast.walk(ast.parse(path.read_text(encoding='utf-8')))
        if isinstance(node, ast.Import | ast.ImportFrom)
    ]


def _undeclared_imports(path: Path) -> list[str]:
    """Return the names a file imports from a barra2_dl module that the module doesn't list in its __all__.

    Constants from barra2_dl.globals are allowed without being listed, and so is importing a whole module.
    """
    undeclared: list[str] = []
    for node in _imports(path):
        if not isinstance(node, ast.ImportFrom) or not node.module or node.module == 'barra2_dl.globals':
            continue
        if node.module.startswith('barra2_dl.'):
            declared = importlib.import_module(node.module).__all__
            undeclared += [f'{node.module}.{alias.name}' for alias in node.names if alias.name not in declared]
    return undeclared


def _exposed_submodules() -> list[str]:
    """Run in a fresh interpreter: the submodules reachable as attributes right after import barra2_dl."""
    import barra2_dl

    return [name for name in ('convert', 'download', 'mapping', 'merge', 'project') if hasattr(barra2_dl, name)]


def test_package_exposes_submodules() -> None:
    """The submodules are importable straight from the package, with nothing else imported first."""
    with ProcessPoolExecutor(max_workers=1, mp_context=multiprocessing.get_context('spawn')) as pool:
        assert pool.submit(_exposed_submodules).result() == ['convert', 'download', 'mapping', 'merge', 'project']


@pytest.mark.parametrize('module', MODULES)
def test_all_names_resolve(module: str) -> None:
    """Every name declared in a module's __all__ exists, and private helpers are not exported."""
    mod = importlib.import_module(f'barra2_dl.{module}')
    for name in mod.__all__:
        assert hasattr(mod, name)
        assert not name.startswith('_')


@pytest.mark.parametrize('module', MODULES)
def test_all_has_no_repeats(module: str) -> None:
    """__all__ has no repeats, so a name is declared once."""
    mod = importlib.import_module(f'barra2_dl.{module}')
    assert len(set(mod.__all__)) == len(mod.__all__)


def _loaded_interfaces() -> list[str]:
    """Run in a fresh interpreter: the interface and toolkit modules loaded once barra2_dl is imported."""
    import barra2_dl  # noqa: F401 - the import is what is being tested

    return [m for m in sys.modules if m.split('.')[0] in TOOLKITS or m in INTERFACE_MODULES]


def _loaded_toolkits_after_importing_the_launcher() -> list[str]:
    """Run in a fresh interpreter: the toolkit modules loaded once the GUI launcher is imported."""
    importlib.import_module('launch')

    return [m for m in sys.modules if m.split('.')[0] in TOOLKITS]


def test_importing_the_gui_launcher_loads_no_toolkit() -> None:
    """Importing the launcher, which has to tell a missing toolkit from a present one, loads no toolkit."""
    with ProcessPoolExecutor(max_workers=1, mp_context=multiprocessing.get_context('spawn')) as pool:
        assert pool.submit(_loaded_toolkits_after_importing_the_launcher).result() == []


def test_importing_the_package_loads_no_interface_or_toolkit() -> None:
    """Import barra2_dl works without the gui group: in a fresh interpreter it loads no gui, cli or toolkit module."""
    with ProcessPoolExecutor(max_workers=1, mp_context=multiprocessing.get_context('spawn')) as pool:
        assert pool.submit(_loaded_interfaces).result() == []


@pytest.mark.parametrize('path', sorted(SRC.glob('*.py')), ids=lambda path: path.name)
def test_library_modules_do_not_import_an_interface_or_toolkit(path: Path) -> None:
    """No library or engine module imports the GUI, barra2_dl.cli or a GUI toolkit."""
    names = []
    for node in _imports(path):
        if isinstance(node, ast.Import):
            names += [alias.name for alias in node.names]
        else:
            names += [node.module or '', *(f'{node.module}.{alias.name}' for alias in node.names)]

    offending = [name for name in names if name.startswith(INTERFACE_MODULES) or name.split('.')[0] in TOOLKITS]

    assert offending == []


def _console_writes(path: Path) -> list[int]:
    """Return the line of each print() call and each use of sys.stdout or sys.stderr in a source file's code."""
    lines = []
    for node in ast.walk(ast.parse(path.read_text(encoding='utf-8'))):
        match node:
            case ast.Call(func=ast.Name(id='print')):
                lines.append(node.lineno)
            case ast.Attribute(value=ast.Name(id='sys'), attr='stdout' | 'stderr'):
                lines.append(node.lineno)
            case ast.ImportFrom(module='sys') if {alias.name for alias in node.names} & {'stdout', 'stderr'}:
                lines.append(node.lineno)
    return lines


@pytest.mark.parametrize('path', sorted({*SRC.glob('*.py')} - {*INTERFACES}), ids=lambda path: path.name)
def test_library_modules_do_not_write_to_the_console(path: Path) -> None:
    """The library reports through logging, return values and callbacks, never print, stdout or stderr."""
    assert _console_writes(path) == []


def test_interfaces_include_the_gui_and_cli() -> None:
    """The interface files are found, so the check below can't pass by having nothing to check."""
    assert {'gui_app.py', 'launch.py', 'barra2_dl_gui.py', 'cli.py'} <= {path.name for path in INTERFACES}


@pytest.mark.parametrize('path', INTERFACES, ids=lambda path: path.name)
def test_interfaces_import_only_declared_names(path: Path) -> None:
    """An interface imports only names a module lists in __all__, plus constants from globals."""
    assert _undeclared_imports(path) == []


def test_undeclared_imports_finds_a_private_name(tmp_path: Path) -> None:
    """The checker itself finds a private name; a declared name and a globals constant pass."""
    sample = tmp_path / 'interface.py'
    sample.write_text(
        'from barra2_dl.download import _download_file, download_serial\n'
        'from barra2_dl.globals import BARRA2_FREQS\n'
        'from barra2_dl.mapping import LatLonPoint\n'
    )

    assert _undeclared_imports(sample) == ['barra2_dl.download._download_file']


def _import_mapping_first() -> list[str]:
    """Run in a fresh interpreter: import mapping before download, which imports mapping, and look a node up."""
    import barra2_dl.mapping as mapping

    return [name for name in ('GridNode', 'nearest_nodes') if hasattr(mapping, name)]


def test_importing_mapping_first_works_despite_download_importing_mapping() -> None:
    """Mapping imports download only inside nearest_nodes, so there is no import cycle whichever is imported first."""
    with ProcessPoolExecutor(max_workers=1, mp_context=multiprocessing.get_context('spawn')) as pool:
        assert pool.submit(_import_mapping_first).result() == ['GridNode', 'nearest_nodes']


@pytest.mark.parametrize(
    ('type_name', 'constant'),
    [
        ('NodeSelection', 'BARRA2_NODE_SELECTIONS'),
        ('OutputFormat', 'BARRA2_OUTPUT_FORMATS'),
        ('DownloadFormat', 'BARRA2_DOWNLOAD_FORMATS'),
    ],
)
def test_choice_type_matches_the_constant(type_name: str, constant: str) -> None:
    """Each Literal type and its tuple of choices list the same values."""
    from typing import get_args

    import barra2_dl.globals

    assert get_args(getattr(barra2_dl.globals, type_name).__value__) == getattr(barra2_dl.globals, constant)
