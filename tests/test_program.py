# Tests of claude-monitor as a program, from the script or an executable.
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

"""Run the monitor as a user does; $CLAUDE_MONITOR names an executable to test instead."""
import contextlib
import json
import os
import pty
import re
import select
import signal
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import claude_monitor as cm  # noqa: E402

COMMAND = ([os.environ["CLAUDE_MONITOR"]] if os.environ.get("CLAUDE_MONITOR")
           else [sys.executable, str(ROOT / "claude_monitor.py")])
ENV = {**os.environ, "TERM": "xterm-256color", "PS1": "$ ",
       "LC_ALL": "en_US.UTF-8" if sys.platform == "darwin" else "C.UTF-8"}
# Generous, as a release may be made on a busy machine.
PATIENCE = 60


def output(*arguments, **env):
    done = subprocess.run([*COMMAND, *arguments], env={**ENV, **env}, capture_output=True,
                          text=True, timeout=PATIENCE)
    assert (done.returncode, done.stderr) == (0, "")
    return done.stdout


class Terminal:
    """A program running in a terminal of its own."""

    def __init__(self, command, **env):
        self.pid, self.fd = pty.fork()
        if not self.pid:
            os.execvpe(command[0], command, {**ENV, **env})
        self.seen, self.code = "", None

    def read(self, seconds):
        """Collect output for a while; tell whether there can be more."""
        if select.select([self.fd], [], [], seconds)[0]:
            try:
                data = os.read(self.fd, 65536)
            except OSError:
                return False
            self.seen += data.decode(errors="replace")
            return bool(data)
        return True

    def wait_for(self, text):
        """Wait until the text shows up in new output, and forget what came before."""
        end = time.time() + PATIENCE
        while text not in self.seen:
            assert self.read(0.1) and time.time() < end, f"no {text!r} in {self.seen[-500:]!r}"
        self.seen = self.seen.split(text, 1)[1]

    def wait_for_view(self):
        """Wait until the live view is up and has drawn its first frame in full."""
        self.wait_for("╭")
        end = time.time() + 0.5
        while time.time() < end:
            self.read(0.1)
        self.seen = ""

    def type(self, text):
        os.write(self.fd, text.encode())

    def wait(self, patience=PATIENCE):
        """The exit code, or None, and the last output."""
        end = time.time() + patience
        while self.code is None and time.time() < end:
            # On macOS, a process does not end before its last output is read.
            self.read(0.02)
            pid, status = os.waitpid(self.pid, os.WNOHANG)
            if pid:
                self.code = os.waitstatus_to_exitcode(status)
        while select.select([self.fd], [], [], 0)[0] and self.read(0):
            pass
        return self.code, self.seen

    def close(self):
        if self.code is None:
            with contextlib.suppress(ProcessLookupError, PermissionError):
                os.killpg(self.pid, signal.SIGKILL)
            self.wait(5)
        os.close(self.fd)


@pytest.fixture
def terminal():
    opened = []

    def start(command, **env):
        opened.append(Terminal(command, **env))
        return opened[-1]

    yield start
    for each in opened:
        each.close()


def test_version():
    assert output("--version") == f"claude-monitor {cm.__version__}\n"
    assert re.fullmatch(r"\d+\.\d+\.\d+", cm.__version__)


def test_demo_once():
    assert "NEEDS YOU" in output("--demo", "--once")


@pytest.fixture
def config(tmp_path):
    """A folder of Claude Code with one session, which has a process."""
    process = subprocess.Popen(["sleep", "60"])
    system = cm.processes()
    system.refresh()
    (tmp_path / "sessions").mkdir()
    (tmp_path / "sessions" / f"{process.pid}.json").write_text(json.dumps({
        "pid": process.pid, "procStart": system.started(process.pid), "sessionId": "s1",
        "name": "paint the shed", "cwd": "/srv", "status": "idle", "kind": "bg", "jobId": "ab12",
        "startedAt": time.time() * 1000, "updatedAt": time.time() * 1000}))
    yield tmp_path
    process.kill()
    process.wait()


def test_a_running_session_is_listed(config):
    assert "paint the shed" in output("--once", CLAUDE_CONFIG_DIR=str(config))


def test_claude_is_started_with_its_own_libraries(terminal, config):
    claude = config / "claude"
    claude.write_text('#!/bin/sh\necho "$* [$LD_LIBRARY_PATH]" > "$CLAUDE_CONFIG_DIR/call"\n')
    claude.chmod(0o755)
    view = terminal([*COMMAND], CLAUDE_CONFIG_DIR=str(config), LD_LIBRARY_PATH="/opt/own",
                    PATH=f"{config}:{os.environ['PATH']}")
    view.wait_for_view()
    view.type("o")
    view.wait_for_view()
    view.type("q")
    ended_cleanly(view)
    assert (config / "call").read_text() == "attach ab12 [/opt/own]\n"


def ended_cleanly(view):
    code, rest = view.wait()
    assert code == 0, rest[-500:]
    assert "Traceback" not in rest


@pytest.mark.parametrize("key", ["q", "\x03"])
def test_a_key_ends_the_live_view(terminal, key):
    view = terminal([*COMMAND, "--demo"])
    view.wait_for_view()
    view.type(key)
    ended_cleanly(view)


@pytest.mark.parametrize("signals", [[signal.SIGTERM], [signal.SIGHUP], [signal.SIGINT] * 2,
                                     [signal.SIGTERM] * 2])
def test_signals_end_the_live_view(terminal, signals):
    view = terminal([*COMMAND, "--demo"])
    view.wait_for_view()
    for number in signals:
        os.kill(view.pid, number)
        time.sleep(0.005)
    ended_cleanly(view)


def test_suspend_and_resume(terminal):
    shell = terminal(["bash", "--norc", "--noprofile", "-i"])
    shell.wait_for("$ ")
    shell.type(" ".join([*COMMAND, "--demo"]) + "\n")
    for _ in range(3):
        shell.wait_for_view()
        shell.type("\x1a")
        shell.wait_for("Stopped")
        shell.type("fg\n")
    shell.wait_for_view()
    shell.type("q")
    shell.type("echo left $?\n")
    shell.wait_for("left 0")


def titled(view):
    """Wait for the view and its title."""
    view.wait_for("\x1b]2;")
    view.wait_for_view()


@pytest.mark.parametrize("key", ["q", "\x03"])
def test_the_title_is_given_back_at_the_end(terminal, key):
    view = terminal([*COMMAND, "--demo"])
    view.wait_for("\x1b]2;2 need you - claude-monitor\x07")
    view.wait_for_view()
    view.type(key)
    code, rest = view.wait()
    assert code == 0 and "\x1b[23;2t" in rest


def test_the_title_is_given_back_while_stopped(terminal):
    shell = terminal(["bash", "--norc", "--noprofile", "-i"])
    shell.wait_for("$ ")
    shell.type(" ".join([*COMMAND, "--demo"]) + "\n")
    titled(shell)
    shell.type("\x1a")
    shell.wait_for("\x1b[23;2t")
    shell.wait_for("Stopped")
    shell.type("fg\n")
    titled(shell)
    shell.type("q")
    shell.wait_for("\x1b[23;2t")


def test_x_removes_a_dead_job(terminal, config):
    for each in (config / "sessions").iterdir():
        each.unlink()
    (config / "jobs" / "cd34").mkdir(parents=True)
    (config / "jobs" / "cd34" / "state.json").write_text(json.dumps({
        "state": "failed", "name": "paint the fence",
        "updatedAt": datetime.now(timezone.utc).isoformat()}))
    claude = config / "claude"
    claude.write_text('#!/bin/sh\necho "$*" > "$CLAUDE_CONFIG_DIR/call"\n')
    claude.chmod(0o755)
    view = terminal([*COMMAND], CLAUDE_CONFIG_DIR=str(config),
                    PATH=f"{config}:{os.environ['PATH']}")
    view.wait_for_view()
    view.type("x")
    view.wait_for("Press y to remove")
    view.type("y")
    view.wait_for("was removed")
    view.type("q")
    ended_cleanly(view)
    assert (config / "call").read_text() == "rm cd34\n"
