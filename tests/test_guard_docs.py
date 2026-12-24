"""This module tests the guard hook in `.claude/hooks/guard_docs.py`."""

import io
import json
import os
import runpy
import shutil
import subprocess
import sys
import tomllib
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

import pytest

ROOT = Path(__file__).parent.parent
HOOK = ROOT / '.claude' / 'hooks' / 'guard_docs.py'
CONFIG = HOOK.with_name('guard_docs.toml')
# The behaviour tests run the hook with this config, the addy-osmani preset, so they don't change when a project
# picks another preset in guard_docs.toml.
TEST_CONFIG = """
protected_dirs = []
redirects."spec.md" = "docs/development/plan/SPEC.md"
redirects."docs/development/spec.md" = "docs/development/plan/SPEC.md"
redirects."plan.md" = "docs/development/plan/plan.md"
redirects."tasks/plan.md" = "docs/development/plan/plan.md"
redirects."todo.md" = "docs/development/plan/todo.md"
redirects."tasks/todo.md" = "docs/development/plan/todo.md"
redirects."Constraints.md" = "docs/development/constraints.md"
prefix_redirects."tasks/" = "docs/development/plan/"
prefix_redirects."docs/development/tasks/" = "docs/development/plan/"
"""


# region Test helpers
@dataclass
class HookResult:
    """The exit code and stderr of one run of the hook."""

    returncode: int
    stderr: str


HookRunner = Callable[[str | None], HookResult]


class StdinRunner(Protocol):
    """Runs the hook with `stdin` as its input."""

    def __call__(self, stdin: str, hook: Path | None = None, project: Path | None = None) -> HookResult:
        """Run `hook`, or the hook with TEST_CONFIG, with `project`, or `tmp_path`, as the project."""
        ...


def hook_with_config(directory: Path, config: str | None) -> Path:
    """A copy of the hook in `directory`, with `config` as its guard_docs.toml (none when None)."""
    copy = directory / HOOK.name
    shutil.copy(HOOK, copy)
    if config is not None:
        (directory / CONFIG.name).write_text(config, encoding='utf-8')
    return copy


@pytest.fixture
def test_hook(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The hook, set up with TEST_CONFIG."""
    return hook_with_config(tmp_path_factory.mktemp('hook'), TEST_CONFIG)


@pytest.fixture
def run_hook_stdin(
    tmp_path: Path, test_hook: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> StdinRunner:
    """Run the hook script in-process the way Claude Code does: text on stdin, exit code and stderr out.

    It runs `hook`, or by default the hook with TEST_CONFIG, with `project`, or by default `tmp_path`, as the project.
    """

    def _run(stdin: str, hook: Path | None = None, project: Path | None = None) -> HookResult:
        monkeypatch.setenv('CLAUDE_PROJECT_DIR', str(project or tmp_path))
        monkeypatch.setattr(sys, 'stdin', io.StringIO(stdin))
        code = 0
        try:
            runpy.run_path(str(hook or test_hook), run_name='__main__')
        except SystemExit as exit_:
            code = exit_.code if isinstance(exit_.code, int) else 0
        return HookResult(returncode=code, stderr=capsys.readouterr().err)

    return _run


@pytest.fixture
def run_hook(tmp_path: Path, run_hook_stdin: StdinRunner) -> HookRunner:
    """Run the hook in-process with a Write payload for `file_path` (no `file_path` key when None)."""

    def _run(file_path: str | None) -> HookResult:
        tool_input = {} if file_path is None else {'file_path': file_path}
        payload = {'tool_name': 'Write', 'tool_input': tool_input, 'cwd': str(tmp_path)}
        return run_hook_stdin(json.dumps(payload))

    return _run


def write_payload(root: Path, rel_path: str) -> str:
    """A Write tool call for `rel_path` under `root`, as Claude Code sends it on stdin."""
    payload = {'tool_name': 'Write', 'tool_input': {'file_path': str(root / rel_path)}, 'cwd': str(root)}
    return json.dumps(payload)


def make_protected_files(root: Path) -> None:
    """Create conventions.md and constraints.md under `root`."""
    (root / 'docs' / 'development').mkdir(parents=True, exist_ok=True)
    for name in ('conventions.md', 'constraints.md'):
        (root / 'docs' / 'development' / name).write_text('x', encoding='utf-8')


def uncomment_presets(config: str) -> str:
    """`config` with every commented-out setting line turned on, so all presets load at once."""
    settings = ('# redirects.', '# prefix_redirects.')
    return '\n'.join(line[2:] if line.startswith(settings) else line for line in config.splitlines())


# endregion


# region Paths
@pytest.mark.parametrize(
    ('rel_path', 'target'),
    [
        ('SPEC.md', 'docs/development/plan/SPEC.md'),
        ('spec.md', 'docs/development/plan/SPEC.md'),
        ('CONSTRAINTS.md', 'docs/development/constraints.md'),
        ('Constraints.MD', 'docs/development/constraints.md'),
        ('tasks/plan.md', 'docs/development/plan/plan.md'),
        ('Tasks/Plan.md', 'docs/development/plan/plan.md'),
        ('tasks/todo.md', 'docs/development/plan/todo.md'),
        ('tasks/feature-x.md', 'docs/development/plan/feature-x.md'),
        ('Tasks/Feature-X.md', 'docs/development/plan/Feature-X.md'),
        ('tasks/auth/notes.md', 'docs/development/plan/auth/notes.md'),
        ('plan.md', 'docs/development/plan/plan.md'),
        ('todo.md', 'docs/development/plan/todo.md'),
        ('docs/development/SPEC.md', 'docs/development/plan/SPEC.md'),
        ('docs/development/tasks/plan.md', 'docs/development/plan/plan.md'),
    ],
)
def test_guard_misplaced_dev_docs_blocked_redirect(
    tmp_path: Path, rel_path: str, target: str, run_hook: HookRunner
) -> None:
    """A development doc written to a default path is sent to its place."""
    result = run_hook(str(tmp_path / rel_path))
    assert result.returncode == 2
    assert f'Write {target} instead.' in result.stderr


@pytest.mark.parametrize('rel_path', ['docs/development/conventions.md', 'docs/development/constraints.md'])
def test_guard_existing_protected_file_blocked(tmp_path: Path, rel_path: str, run_hook: HookRunner) -> None:
    """An existing protected file can't be written."""
    make_protected_files(tmp_path)
    result = run_hook(str(tmp_path / rel_path))
    assert result.returncode == 2
    assert 'protected' in result.stderr


def test_guard_protected_file_mixed_case_matches_filesystem(tmp_path: Path, run_hook: HookRunner) -> None:
    """Another casing is protected where it names the same file."""
    make_protected_files(tmp_path)
    mixed = tmp_path / 'Docs' / 'Development' / 'Conventions.MD'
    # A differently-cased path is the same file only on a case-insensitive filesystem (Windows, macOS).
    expected = 2 if mixed.exists() else 0
    assert run_hook(str(mixed)).returncode == expected


@pytest.mark.parametrize('rel_path', ['docs/development/conventions.md', 'docs/development/constraints.md'])
def test_guard_missing_protected_file_creation_passes(tmp_path: Path, rel_path: str, run_hook: HookRunner) -> None:
    """A protected file that doesn't exist yet can be created."""
    assert run_hook(str(tmp_path / rel_path)).returncode == 0


@pytest.mark.parametrize(
    'rel_path',
    ['docs/development/requirements/auth-flow-prd.md', 'docs/development/requirements/archive/old-prd.md'],
)
def test_guard_existing_file_outside_protected_dirs_passes(tmp_path: Path, rel_path: str, run_hook: HookRunner) -> None:
    """Requirements docs are not protected by the hook."""
    existing = tmp_path / rel_path
    existing.parent.mkdir(parents=True)
    existing.write_text('Status: Draft', encoding='utf-8')
    assert run_hook(str(existing)).returncode == 0


def test_guard_protected_dirs_existing_file_blocked(
    tmp_path: Path, tmp_path_factory: pytest.TempPathFactory, run_hook_stdin: StdinRunner
) -> None:
    """An existing file in a protected folder can't be written."""
    config = 'protected_dirs = ["Docs/Development/Requirements/"]'
    hook = hook_with_config(tmp_path_factory.mktemp('hook'), config)
    rel_path = 'docs/development/requirements/auth-flow-prd.md'
    (tmp_path / rel_path).parent.mkdir(parents=True)
    (tmp_path / rel_path).write_text('Status: Draft', encoding='utf-8')
    result = run_hook_stdin(write_payload(tmp_path, rel_path), hook=hook)
    assert result.returncode == 2
    assert 'is protected' in result.stderr


def test_guard_protected_dirs_new_file_passes(
    tmp_path: Path, tmp_path_factory: pytest.TempPathFactory, run_hook_stdin: StdinRunner
) -> None:
    """A protected folder still takes new files."""
    hook = hook_with_config(tmp_path_factory.mktemp('hook'), 'protected_dirs = ["docs/development/requirements/"]')
    (tmp_path / 'docs' / 'development' / 'requirements').mkdir(parents=True)
    payload = write_payload(tmp_path, 'docs/development/requirements/new-prd.md')
    assert run_hook_stdin(payload, hook=hook).returncode == 0


@pytest.mark.parametrize(
    'rel_path',
    ['docs/development/requirements/auth-flow-prd.md', 'docs/development/requirements/archive/old-prd.md'],
)
def test_guard_new_requirements_file_creation_passes(tmp_path: Path, rel_path: str, run_hook: HookRunner) -> None:
    """New requirements docs can be created."""
    (tmp_path / 'docs' / 'development' / 'requirements').mkdir(parents=True)
    assert run_hook(str(tmp_path / rel_path)).returncode == 0


@pytest.mark.parametrize(
    'rel_path',
    [
        'docs/development/plan/SPEC.md',
        'docs/development/plan/plan.md',
        'docs/development/plan/todo.md',
        'docs/development/plan/archive/2026-10-auth-flow/SPEC.md',
        'docs/development/constraints.md',
        'docs/development/adr/ADR-001-x.md',
        'Docs/Development/Plan/SPEC.md',
        'docs/development/requirements/auth-flow-prd.md',
        'docs/development/requirements/PRD-template.md',
        'docs/development/rfcs/RFC-000-template.md',
        'docs/development/adr/ADR-000-template.md',
        'src/x.py',
        'docs/index.md',
        'docs/new-page.md',
        'zensical.toml',
    ],
)
def test_guard_allowed_paths_pass(tmp_path: Path, rel_path: str, run_hook: HookRunner) -> None:
    """Ordinary writes are allowed."""
    assert run_hook(str(tmp_path / rel_path)).returncode == 0


def test_guard_relative_path_resolved_against_root(run_hook: HookRunner) -> None:
    """A relative path is checked like an absolute one."""
    assert run_hook('SPEC.md').returncode == 2
    assert run_hook('docs/development/plan/SPEC.md').returncode == 0


def test_guard_path_outside_repo_passes(tmp_path: Path, run_hook: HookRunner) -> None:
    """Files outside the repository are not the hook's business."""
    outside = tmp_path.parent / 'SPEC.md'
    assert run_hook(str(outside)).returncode == 0


@pytest.mark.skipif(sys.platform != 'win32', reason='Windows paths are case-insensitive')
@pytest.mark.parametrize(
    ('rel_path', 'expected'),
    [
        ('SPEC.md', 2),
        ('tasks\\plan.md', 2),
        ('docs\\development\\plan\\SPEC.md', 0),
        ('DOCS\\Development\\Plan\\Spec.md', 0),
    ],
)
def test_guard_windows_mixed_case_paths_match(
    tmp_path: Path, rel_path: str, expected: int, run_hook: HookRunner
) -> None:
    """Windows paths match whatever their case."""
    mixed_root = str(tmp_path).swapcase()
    assert run_hook(f'{mixed_root}\\{rel_path}').returncode == expected


# endregion


# region Worktrees
WORKTREE = '.claude/worktrees/agent-1'


def session_payload(session: Path, file_path: str) -> str:
    """A Write tool call for `file_path` from a session whose directory is `session`."""
    return json.dumps({'tool_name': 'Write', 'tool_input': {'file_path': file_path}, 'cwd': str(session)})


@pytest.mark.parametrize(
    ('project', 'session', 'file_path'),
    [
        # CLAUDE_PROJECT_DIR is the main checkout, the session and the file are in a worktree
        ('', WORKTREE, f'{WORKTREE}/docs/development/constraints.md'),
        # the main checkout writes into a worktree, and a worktree session writes into the main checkout or another one
        ('', '', f'{WORKTREE}/docs/development/conventions.md'),
        (WORKTREE, WORKTREE, f'{WORKTREE}/docs/development/constraints.md'),
        (WORKTREE, '', 'docs/development/constraints.md'),
        (WORKTREE, WORKTREE, '.claude/worktrees/agent-2/docs/development/constraints.md'),
    ],
)
def test_guard_worktree_protected_file_blocked(
    tmp_path: Path, project: str, session: str, file_path: str, run_hook_stdin: StdinRunner
) -> None:
    """Protected files are protected in every checkout."""
    for checkout in ('', WORKTREE, '.claude/worktrees/agent-2'):
        make_protected_files(tmp_path / checkout)
    payload = session_payload(tmp_path / session, str(tmp_path / file_path))
    result = run_hook_stdin(payload, project=tmp_path / project)
    assert result.returncode == 2
    assert 'docs/development/' in result.stderr


def test_guard_worktree_relative_path_resolved_against_session(tmp_path: Path, run_hook_stdin: StdinRunner) -> None:
    """A relative path in a worktree session means the worktree's file."""
    make_protected_files(tmp_path / WORKTREE)
    payload = session_payload(tmp_path / WORKTREE, 'docs\\development\\constraints.md')
    assert run_hook_stdin(payload, project=tmp_path).returncode == 2


def test_guard_worktree_misplaced_dev_doc_blocked(tmp_path: Path, run_hook: HookRunner) -> None:
    """Development docs are redirected in a worktree too."""
    result = run_hook(str(tmp_path / WORKTREE / 'tasks' / 'plan.md'))
    assert result.returncode == 2
    assert 'Write docs/development/plan/plan.md instead.' in result.stderr


@pytest.mark.parametrize(
    'rel_path',
    ['src/x.py', 'docs/index.md', 'docs/development/plan/plan.md', 'docs/development/constraints.md'],
)
def test_guard_worktree_allowed_paths_pass(tmp_path: Path, rel_path: str, run_hook: HookRunner) -> None:
    """Ordinary writes, and creating a missing protected file, are allowed in a worktree."""
    assert run_hook(str(tmp_path / WORKTREE / rel_path)).returncode == 0


# endregion


# region Config
@pytest.mark.parametrize(
    ('config', 'cause'),
    [
        (None, 'guard_docs.toml'),
        ('redirects = [', 'guard_docs.toml'),
        ('redirects = []', 'guard_docs.toml'),
        ('protected_dirs = [3]', 'guard_docs.toml'),
    ],
)
def test_guard_unreadable_config_blocked(
    tmp_path_factory: pytest.TempPathFactory, config: str | None, cause: str, run_hook_stdin: StdinRunner
) -> None:
    """A missing or broken config blocks the write."""
    # Fail closed: a missing or broken config must not let every write through.
    hook = hook_with_config(tmp_path_factory.mktemp('hook'), config)
    result = run_hook_stdin(write_payload(Path('.'), 'src/x.py'), hook=hook)
    assert result.returncode == 2
    assert f"can't read {cause}" in result.stderr


def test_guard_shipped_config_allows_source_file(run_hook_stdin: StdinRunner, tmp_path: Path) -> None:
    """The committed config loads."""
    assert run_hook_stdin(write_payload(tmp_path, 'src/x.py'), hook=HOOK).returncode == 0


def test_guard_config_presets_combine() -> None:
    """All the presets can be turned on together."""
    # Turning on every preset at once must still be valid TOML, with no path listed twice.
    config = tomllib.loads(uncomment_presets(CONFIG.read_text(encoding='utf-8')))
    sources = [*config['redirects'], *config['prefix_redirects']]
    assert len({s.lower() for s in sources}) == len(sources)
    # A target is never itself redirected, so following a redirect never loops.
    targets = [*config['redirects'].values(), *config['prefix_redirects'].values()]
    assert not {t.lower() for t in targets} & {s.lower() for s in sources}


# endregion


# region Malformed payload
@pytest.mark.parametrize(
    'stdin',
    [
        '',
        'not json',
        '[]',
        '{"tool_name": "Write"}',
        '{"tool_name": "Write", "tool_input": []}',
        '{"tool_name": "Write", "tool_input": {}}',
        '{"tool_name": "Write", "tool_input": {"file_path": ""}}',
        '{"tool_name": "Write", "tool_input": {"file_path": 3}}',
    ],
)
def test_guard_malformed_payload_blocked(stdin: str, run_hook_stdin: StdinRunner) -> None:
    """A payload the hook can't read is blocked."""
    # Fail closed: Claude Code lets a write through on any exit code but 2.
    result = run_hook_stdin(stdin)
    assert result.returncode == 2
    assert "can't check this write" in result.stderr


def test_guard_invalid_json_names_cause(run_hook_stdin: StdinRunner) -> None:
    """The message says why the payload was unreadable."""
    assert 'stdin is not valid JSON' in run_hook_stdin('not json').stderr


# endregion


# region Configured command
def _posix_shell() -> str | None:
    """The shell Claude Code runs hook commands in: `sh` on POSIX, Git Bash on Windows."""
    if sys.platform != 'win32':
        return shutil.which('sh')
    configured = os.environ.get('CLAUDE_CODE_GIT_BASH_PATH')
    if configured and Path(configured).is_file():
        return configured
    # Not a bare `bash` lookup: on Windows that can be WSL's System32\bash.exe.
    git = shutil.which('git')
    if git:
        for parent in Path(git).resolve().parents:
            bash = parent / 'bin' / 'bash.exe'
            if bash.is_file():
                return str(bash)
    return None


def run_configured_command(project_dir: Path, stdin: str) -> HookResult:
    """Run the hook command from .claude/settings.json in a POSIX shell, with `project_dir` as the project."""
    settings = json.loads((ROOT / '.claude' / 'settings.json').read_text(encoding='utf-8'))
    (entry,) = settings['hooks']['PreToolUse']
    command = entry['hooks'][0]['command']
    shell = _posix_shell()
    if shell is None:
        pytest.skip('no POSIX shell found (sh, or Git Bash on Windows) to run the hook command in')
    if shutil.which('uv') is None:
        pytest.skip("uv isn't on PATH, and the hook command runs the hook with uv")
    hooks_dir = project_dir / '.claude' / 'hooks'
    hooks_dir.mkdir(parents=True)
    shutil.copy(HOOK, hooks_dir / HOOK.name)
    shutil.copy(CONFIG, hooks_dir / CONFIG.name)
    result = subprocess.run(  # noqa: S603 - fixed shell and the repository's own hook command
        [shell, '-c', command],
        input=stdin,
        capture_output=True,
        text=True,
        cwd=project_dir,
        env={**os.environ, 'CLAUDE_PROJECT_DIR': str(project_dir)},
        timeout=120,
        check=False,
    )
    return HookResult(returncode=result.returncode, stderr=result.stderr)


def test_configured_command_protected_file_blocked(tmp_path: Path) -> None:
    """The command in settings.json blocks a protected file."""
    make_protected_files(tmp_path)
    result = run_configured_command(tmp_path, write_payload(tmp_path, 'docs/development/conventions.md'))
    assert result.returncode == 2, result.stderr
    assert 'protected' in result.stderr


def test_configured_command_allowed_path_passes(tmp_path: Path) -> None:
    """The command in settings.json allows a source file."""
    result = run_configured_command(tmp_path, write_payload(tmp_path, 'src/x.py'))
    assert result.returncode == 0, result.stderr


def test_configured_command_malformed_json_blocked(tmp_path: Path) -> None:
    """The command in settings.json fails closed."""
    result = run_configured_command(tmp_path, 'not json')
    assert result.returncode == 2, result.stderr
    assert 'stdin is not valid JSON' in result.stderr


# endregion
