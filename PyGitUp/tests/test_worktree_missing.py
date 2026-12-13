import shutil

import pytest
from git import Git, Repo

from PyGitUp.git_wrapper import GitError, GitWrapper, RebaseError, \
    UnresolvedConflictError
from PyGitUp.gitup import GitUp
from PyGitUp.tests import testfile_name, update_file


@pytest.fixture
def worktree_repo(tmp_path, monkeypatch):
    """Each test removes or changes the worktree where side tracks upstream."""
    # Keep the user's git-up.* settings out of these local-only scenarios.
    monkeypatch.setenv('GIT_CONFIG_GLOBAL', str(tmp_path / 'gitconfig'))
    repo_path = tmp_path / 'repo'
    worktree_path = tmp_path / 'side worktree'
    with Repo.init(repo_path, initial_branch='main') as repo:
        repo.git.config('user.name', 'Example User')
        repo.git.config('user.email', 'user@example.com')
        update_file(repo, 'initial')

        repo.git.checkout(b='upstream')
        repo.git.worktree('add', '--track', '-b', 'side',
                          str(worktree_path), 'upstream')
        update_file(repo, 'upstream change')
        repo.git.checkout('main')
        monkeypatch.chdir(repo_path)
        yield repo, worktree_path


@pytest.mark.parametrize(
    'upstream', ['existing', 'missing_local', 'missing_remote'])
def test_prunable_worktree_is_skipped(worktree_repo, capsys, upstream):
    repo, worktree_path = worktree_repo
    initial_commit = repo.head.commit

    # Sort after side so we catch an early return when skipping it.
    live_path = worktree_path.parent / 'live'
    repo.git.worktree('add', '-b', 'z-live', str(live_path))
    repo.git.branch('--set-upstream-to', 'upstream', 'z-live')

    if upstream == 'missing_local':
        repo.git.config('branch.side.merge', 'refs/heads/deleted')
    elif upstream == 'missing_remote':
        repo.git.remote('add', 'origin', repo.working_dir)
        repo.git.config('branch.side.remote', 'origin')
    shutil.rmtree(worktree_path)

    gitup = GitUp(testing=True)
    gitup.should_fetch = False
    gitup.run()

    assert repo.head.commit == initial_commit
    assert repo.branches['side'].commit == initial_commit
    assert repo.branches['z-live'].commit == repo.branches['upstream'].commit
    assert gitup.states == ['prunable worktree', 'fast-forwarding']
    assert 'git worktree prune' in capsys.readouterr().out
    assert 'prunable' in repo.git.worktree('list', '--porcelain')


def test_worktree_removed_after_discovery(worktree_repo, capsys):
    repo, worktree_path = worktree_repo
    initial_commit = repo.head.commit
    gitup = GitUp()
    shutil.rmtree(worktree_path)

    with pytest.raises(SystemExit) as error:
        gitup.run()

    assert error.value.code == 1
    stderr = capsys.readouterr().err
    assert worktree_path.name in stderr
    assert 'returned exit status 128' in stderr
    assert repo.head.commit == initial_commit
    assert repo.branches['side'].commit == initial_commit


@pytest.mark.parametrize('action', ['fast-forwarding', 'rebasing'])
@pytest.mark.parametrize('checkout', [('-b', 'replacement'), ('--detach',)],
                         ids=['branch', 'detached'])
def test_worktree_checkout_changed_after_discovery(
        worktree_repo, action, checkout):
    repo, worktree_path = worktree_repo
    worktree_git = Git(str(worktree_path))
    if action == 'rebasing':
        worktree_git.commit('--allow-empty', m='side change')
    gitup = GitUp(testing=True)

    worktree_git.checkout(*checkout)
    tracked_file = worktree_path / testfile_name
    local_change = 'local change\n' + tracked_file.read_text()
    tracked_file.write_text(local_change)
    branches = repo.git.show_ref('--heads')
    # Porcelain v2 includes the HEAD commit even when detached.
    status = worktree_git.status('--porcelain=v2', '--branch')

    with pytest.raises(GitError):
        gitup.run()

    assert gitup.states == [action]
    assert repo.active_branch.name == 'main'
    assert repo.git.show_ref('--heads') == branches
    assert worktree_git.status('--porcelain=v2', '--branch') == status
    assert tracked_file.read_text() == local_change
    assert worktree_git.stash('list') == ''


@pytest.mark.parametrize('removal_point, expected_error, message', [
    ('before_preflight', RebaseError, 'Failed to rebase'),
    ('after_preflight', UnresolvedConflictError, 'could not be started'),
])
def test_worktree_removed_during_conflict_resolution(
        worktree_repo, monkeypatch, removal_point, expected_error, message):
    repo, worktree_path = worktree_repo
    (worktree_path / testfile_name).write_text('side change\n')
    Git(str(worktree_path)).commit('-am', 'side change')
    branches = repo.git.show_ref('--heads')
    gitup = GitUp(testing=True)
    gitup.settings['rebase.conflict-resolver'] = 'exit 0'
    rebase_in_progress = gitup._rebase_in_progress

    def remove_during_preflight(repo_path):
        if removal_point == 'before_preflight':
            shutil.rmtree(worktree_path)
            return rebase_in_progress(repo_path)
        in_progress = rebase_in_progress(repo_path)
        shutil.rmtree(worktree_path)
        return in_progress

    monkeypatch.setattr(gitup, '_rebase_in_progress', remove_during_preflight)
    with pytest.raises(expected_error, match=message):
        gitup.run()

    assert not worktree_path.exists()
    assert repo.git.show_ref('--heads') == branches


@pytest.mark.parametrize('attribute', ['is_dirty', 'change_count'])
def test_missing_worktree_status_reports_git_error(tmp_path, attribute):
    worktree_git = GitWrapper(None, str(tmp_path / 'missing'))

    with pytest.raises(GitError):
        getattr(worktree_git, attribute)
