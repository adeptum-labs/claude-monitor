# Tests of the release script.
# Copyright © 2026 Adam Waldenberg, Adeptum AB, Org.nr 559494-1824.
#
# This program is free software: you can redistribute it and/or modify it
# under the terms of the GNU General Public License as published by the Free
# Software Foundation, either version 3 of the License, or (at your option)
# any later version.
#
# This program is distributed in the hope that it will be useful, but
# WITHOUT ANY WARRANTY; without even the implied warranty of MERCHANTABILITY
# or FITNESS FOR A PARTICULAR PURPOSE. See the GNU General Public License for
# more details.
#
# You should have received a copy of the GNU General Public License along
# with this program. If not, see <https://www.gnu.org/licenses/>.
#
# Website: https://www.adeptum.se
# Contact: info@adeptum.se

"""Release a small project from a clone of a repository made for each test."""
import os
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "release.py"
ENV = {**os.environ, "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_SYSTEM": os.devnull,
       "GIT_AUTHOR_NAME": "Someone", "GIT_AUTHOR_EMAIL": "someone@example.org",
       "GIT_COMMITTER_NAME": "Someone", "GIT_COMMITTER_EMAIL": "someone@example.org"}
# Generous, as a release may be made on a busy machine.
PATIENCE = 120


class Repo:
    def __init__(self, folder):
        self.origin, self.path = folder / "origin.git", folder / "work"
        subprocess.run(["git", "init", "-q", "--bare", "-b", "master", self.origin],
                       check=True, env=ENV)
        subprocess.run(["git", "clone", "-q", self.origin, self.path], check=True, env=ENV,
                       capture_output=True)
        self.git("checkout", "-q", "-B", "master")
        (self.path / "tests").mkdir()
        shutil.copy(SCRIPT, self.path)
        self.write("claude_monitor.py", '"""A stub."""\n\n__version__ = "0.0.1"\n')
        self.write("tests/test_stub.py", "def test_stub():\n    pass\n")
        self.write(".gitignore", "__pycache__/\n.pytest_cache/\n")
        self.commit("Add a stub")
        self.git("push", "-q", "origin", "master")

    def git(self, *arguments, where=None):
        return subprocess.run(["git", *arguments], cwd=where or self.path, env=ENV, check=True,
                              capture_output=True, text=True).stdout.strip()

    def write(self, name, text):
        (self.path / name).write_text(text)

    def commit(self, message):
        self.git("add", "-A")
        self.git("commit", "-q", "-m", message)

    def release(self, *arguments):
        return subprocess.run([sys.executable, "release.py", *arguments], cwd=self.path, env=ENV,
                              capture_output=True, text=True, timeout=PATIENCE)

    def state(self):
        """Everything a refused release must leave alone."""
        return (self.git("rev-parse", "HEAD"), self.git("tag"), self.git("status", "--short"),
                self.git("for-each-ref", where=self.origin))


@pytest.fixture
def repo(tmp_path):
    return Repo(tmp_path)


def refused(repo, *arguments, because):
    before = repo.state()
    done = repo.release(*arguments)
    assert done.returncode == 1
    assert done.stderr.startswith("release: ") and because in done.stderr, done.stderr
    assert "Traceback" not in done.stderr
    assert repo.state() == before


def test_first_release_tags_without_a_commit(repo):
    head = repo.git("rev-parse", "HEAD")
    done = repo.release("0.0.1")
    assert done.returncode == 0, done.stderr
    assert repo.git("rev-parse", "HEAD") == head
    assert repo.git("rev-parse", "v0.0.1^{commit}", where=repo.origin) == head
    assert repo.git("cat-file", "-t", "v0.0.1", where=repo.origin) == "tag"


def test_next_release_sets_the_version(repo):
    repo.release("0.0.1")
    done = repo.release("0.0.2")
    assert done.returncode == 0, done.stderr
    assert (repo.path / "claude_monitor.py").read_text() == (
        '"""A stub."""\n\n__version__ = "0.0.2"\n')
    assert repo.git("log", "-1", "--format=%s", "v0.0.2", where=repo.origin) == "Release 0.0.2"
    assert (repo.git("rev-parse", "master", where=repo.origin)
            == repo.git("rev-parse", "v0.0.2^{commit}"))
    assert repo.git("status", "--short") == ""


@pytest.mark.parametrize("version", ["1", "v0.0.2", "0.0.2rc1", "0.00.2", "0.0.2\n"])
def test_odd_versions_are_refused(repo, version):
    refused(repo, version, because="X.Y.Z")


def test_versions_compare_as_numbers(repo):
    assert repo.release("0.0.10").returncode == 0
    refused(repo, "0.0.9", because="0.0.10")
    refused(repo, "0.0.10", because="0.0.10")
    assert repo.release("0.0.11").returncode == 0


def other_branch(repo):
    repo.git("checkout", "-q", "-b", "other")


def untracked_file(repo):
    repo.write("notes.txt", "")


def unpushed_commit(repo):
    repo.write("notes.txt", "")
    repo.commit("Add notes")


def origin_ahead(repo):
    unpushed_commit(repo)
    repo.git("push", "-q", "origin", "master")
    repo.git("reset", "-q", "--hard", "HEAD~1")
    repo.git("update-ref", "refs/remotes/origin/master", "HEAD")


def failing_test(repo):
    repo.write("tests/test_stub.py", "def test_stub():\n    assert False\n")
    repo.commit("Break the test")
    repo.git("push", "-q", "origin", "master")


@pytest.mark.parametrize("problem,because", [
    (other_branch, "master"), (untracked_file, "clean"), (unpushed_commit, "origin/master"),
    (origin_ahead, "origin/master"), (failing_test, "tests")])
def test_refusals_change_nothing(repo, problem, because):
    problem(repo)
    refused(repo, "0.0.2", because=because)


def test_a_tag_made_elsewhere_is_noticed(repo):
    repo.git("tag", "v0.0.3")
    repo.git("push", "-q", "origin", "v0.0.3")
    repo.git("tag", "-d", "v0.0.3")
    assert repo.release("0.0.2").returncode == 1
    assert repo.git("tag", where=repo.origin) == "v0.0.3"


def test_dry_run_changes_nothing(repo):
    before = repo.state()
    done = repo.release("0.0.2", "--dry-run")
    assert done.returncode == 0, done.stderr
    assert repo.state() == before


@pytest.mark.parametrize("version", ["0.0.1", "0.0.2"])
def test_rejected_push_is_undone(repo, version):
    hook = repo.origin / "hooks" / "pre-receive"
    hook.parent.mkdir(exist_ok=True)
    hook.write_text("#!/bin/sh\nexit 1\n")
    hook.chmod(0o755)
    refused(repo, version, because="push")


@pytest.mark.parametrize("commands,because", [
    ("git commit -q --allow-empty -m Sneaky", "changed"),
    ("git checkout -q -b other && git commit -q --allow-empty -m Sneaky", "changed"),
    ("echo >> claude_monitor.py", "clean")])
def test_changes_during_the_tests_are_noticed(repo, commands, because):
    repo.write("tests/test_stub.py", "import subprocess\n\n\ndef test_stub():\n"
               f"    subprocess.run({commands!r}, shell=True, check=True)\n")
    repo.commit("Change things in the test")
    repo.git("push", "-q", "origin", "master")
    done = repo.release("0.0.2")
    assert done.returncode == 1 and because in done.stderr, done.stderr
    assert repo.git("tag") == repo.git("tag", where=repo.origin) == ""
    assert repo.git("log", "-1", "--format=%s", "master", where=repo.origin) == (
        "Change things in the test")


def slow_push(repo, ending):
    """Start a release whose push waits, and return once it does."""
    hook = repo.path / ".git" / "hooks" / "pre-push"
    hook.parent.mkdir(exist_ok=True)
    hook.write_text(f"#!/bin/sh\ntouch .git/pushing\n{ending}\n")
    hook.chmod(0o755)
    process = subprocess.Popen([sys.executable, "release.py", "0.0.2"], cwd=repo.path, env=ENV,
                               stderr=subprocess.PIPE, stdout=subprocess.DEVNULL, text=True,
                               start_new_session=True)
    end = time.time() + PATIENCE
    while not (repo.path / ".git" / "pushing").exists():
        assert process.poll() is None and time.time() < end
        time.sleep(0.05)
    return process


def test_an_interrupted_push_is_undone(repo):
    before = repo.state()
    process = slow_push(repo, "sleep 300")
    os.killpg(process.pid, signal.SIGINT)
    error = process.communicate(timeout=PATIENCE)[1]
    assert process.returncode == 1 and "interrupted" in error and "Traceback" not in error, error
    assert repo.state() == before


def test_an_edit_during_a_rejected_push_is_kept(repo):
    process = slow_push(repo, "sleep 1; exit 1")
    with open(repo.path / "claude_monitor.py", "a") as program:
        program.write("# My edit\n")
    process.communicate(timeout=PATIENCE)
    assert process.returncode == 1
    assert "# My edit" in (repo.path / "claude_monitor.py").read_text()
    assert repo.git("tag") == ""
