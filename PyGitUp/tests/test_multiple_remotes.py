# System imports
import os
from os.path import join

from git import *
from PyGitUp.tests import basepath, init_master, update_file

test_name = 'multiple-remotes'
repo_path = join(basepath, test_name + os.sep)


def setup_module():
    master1_path, master1 = init_master(test_name + '.1')

    # Prepare master repo
    master1.git.checkout(b=test_name)

    # Clone to test repo
    path = join(basepath, test_name)

    master1.clone(path, b=test_name)
    repo = Repo(path, odbt=GitCmdObjectDB)

    assert repo.working_dir == path

    # Modify file in master
    update_file(master1, test_name)

    # Create second remote
    master2_path = join(basepath, 'master.' + test_name + '.2')
    master1.clone(master2_path, b=test_name)
    master2 = Repo(master2_path, odbt=GitCmdObjectDB)

    # Add second master as remote, too
    repo.git.checkout(b=test_name + '.2')
    repo.git.remote('add', 'upstream', master2_path)
    repo.git.fetch(all=True)
    repo.git.branch(set_upstream_to='upstream/' + test_name)

    update_file(master2, test_name)


def test_fast_forwarded():
    """ Run 'git up' with multiple remotes """
    os.chdir(repo_path)

    from PyGitUp.gitup import GitUp
    gitup = GitUp(testing=True)
    gitup.run()

    assert len(gitup.states) == 2
    assert gitup.states[0] == 'fast-forwarding'
    assert gitup.states[1] == 'fast-forwarding'


def test_remote_name_with_slash(monkeypatch):
    """Fetch the full remote name even when the branch also has a slash."""
    from PyGitUp.gitup import GitUp

    name = 'slash-remote'
    _, master = init_master(name)
    master.git.checkout(b='feature/topic')
    repo = master.clone(join(basepath, name), origin='team/upstream')
    update_file(master, name)
    monkeypatch.chdir(repo.working_dir)

    GitUp(testing=True).run()

    assert repo.head.commit == master.head.commit
