# claude-monitor is a terminal monitor for Claude sessions and agents.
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


import io
import json
import os
import signal
import subprocess
import sys
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import claude_monitor as cm  # noqa: E402

NOW = 1_800_000_000.0


def iso(t):
    return datetime.fromtimestamp(t, timezone.utc).isoformat().replace("+00:00", "Z")


def use(call_id, name="Bash", t=NOW - 50, **inputs):
    block = {"type": "tool_use", "id": call_id, "name": name, "input": inputs}
    return {"type": "assistant", "isSidechain": False, "timestamp": iso(t),
            "message": {"content": [block]}}


def result(call_id, t=NOW - 40):
    block = {"type": "tool_result", "tool_use_id": call_id}
    return {"type": "user", "isSidechain": False, "timestamp": iso(t),
            "message": {"content": [block]}}


def prompt(text, **extra):
    return {"type": "user", "isSidechain": False, "timestamp": iso(NOW - 10),
            "message": {"content": text}, **extra}


TURN_END = {"type": "system", "subtype": "turn_duration", "timestamp": iso(NOW - 30)}


def write_lines(path, records):
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "a") as f:
        f.writelines(json.dumps(r) + "\n" for r in records)


def transcript(tmp_path, *records):
    path = tmp_path / "t.jsonl"
    write_lines(path, records)
    t = cm.Transcript(path)
    t.update()
    return t


def test_parallel_results_arrive_interleaved(tmp_path):
    t = transcript(tmp_path, use("a"), use("b", "Read"), use("c", "Grep"), result("b"))
    assert sorted(t.calls) == ["a", "c"]


def test_orphaned_and_repeated_calls(tmp_path):
    t = transcript(tmp_path, result("gone"), use("a"), result("a"), use("a"))
    assert not t.calls
    write_lines(t.path, [use("b"), prompt("next thing")])
    t.update()
    assert not t.calls


def test_api_request_blobs_are_ignored(tmp_path):
    blob = {**use("old"), "type": "api-request-blob"}
    assert not transcript(tmp_path, blob).calls


def test_call_started_and_summary(tmp_path):
    t = transcript(tmp_path, use("a", "Edit", file_path="/x/src/db/schema.ts"),
                   {"type": "call-started", "toolUseId": "a"})
    assert t.calls["a"].started
    assert t.calls["a"].label == "Edit db/schema.ts"


def test_partial_json_is_read_once_complete(tmp_path):
    line = json.dumps(use("b")) + "\n"
    t = transcript(tmp_path, use("a"))
    with open(t.path, "a") as f:
        f.write(line[:20])
    t.update()
    assert list(t.calls) == ["a"]
    with open(t.path, "a") as f:
        f.write(line[20:] + "not json\n")
    t.update()
    assert list(t.calls) == ["a", "b"]


def test_tail_grows_until_a_call_is_found(tmp_path):
    path = tmp_path / "t.jsonl"
    write_lines(path, [use("a"), {"type": "attachment", "pad": "x" * 5000}])
    t = cm.Transcript(path, first=1024, limit=16384)
    t.update()
    assert list(t.calls) == ["a"]


@pytest.mark.parametrize("extra", [
    prompt("<command-name>/status</command-name>"),
    prompt("<local-command-stdout>ok</local-command-stdout>"),
    prompt("caveat", isMeta=True),
])
def test_local_slash_command_keeps_the_turn_over(tmp_path, extra):
    assert transcript(tmp_path, use("a"), result("a"), TURN_END, extra).turn_over


def test_a_new_prompt_starts_a_turn(tmp_path):
    assert not transcript(tmp_path, TURN_END, prompt("go on")).turn_over


def said(text, t=NOW - 20):
    return {"type": "assistant", "isSidechain": False, "timestamp": iso(t),
            "message": {"content": [{"type": "text", "text": text}]}}


def queued(text, kind):
    return {"type": "attachment", "isSidechain": False, "attachment": {
        "type": "queued_command", "prompt": text, "origin": {"kind": kind}}}


def test_log_keeps_what_was_said(tmp_path):
    command = ("<command-message>fix</command-message>\n<command-name>/fix</command-name>\n"
               "<command-args>the bug</command-args>")
    t = transcript(tmp_path, prompt("hello"), said("first\n\nsecond"), use("a", command="ls"),
                   result("a"), queued("also this", "human"), prompt(command))
    assert list(t.log) == [("you", "hello"), ("claude", "first\n\nsecond"), ("tool", "Bash ls"),
                           ("you", "also this"), ("you", "/fix the bug")]


def test_log_leaves_out_what_nobody_typed(tmp_path):
    notice = "<task-notification>done</task-notification>"
    t = transcript(tmp_path, prompt("caveat", isMeta=True), prompt("summary", isCompactSummary=True),
                   prompt(notice, origin={"kind": "task-notification"}),
                   queued(notice, "task-notification"), said("  \n"),
                   prompt("Continue.", origin={"kind": "auto-continuation"}),
                   prompt([{"type": "text", "text": "[Request interrupted by user]"}]),
                   prompt("<bash-stdout>out</bash-stdout><bash-stderr></bash-stderr>"),
                   prompt("<local-command-stdout>ok</local-command-stdout>"))
    assert not t.log


@pytest.mark.parametrize("stored,shown", [
    ('see <pasted_content id="1">\nabc\n</pasted_content id="1">\nthere', "see abc\nthere"),
    ("<bash-input>ls -l</bash-input>", "! ls -l"),
    ("a <b> c", "a <b> c")])
def test_prompts_are_shown_as_typed(stored, shown):
    assert cm.typed(stored) == shown


def test_log_has_the_replies_to_questions_and_refusals(tmp_path):
    answer = {**result("a"), "toolUseResult": {"answers": {"Which?": "my own", "When?": "Now"}}}
    refusal = result("b")
    refusal["message"]["content"][0].update(is_error=True, content=(
        "The user doesn't want to proceed with this tool use. To tell you how to proceed, "
        "the user said:\nuse the other table"))
    failure = result("c")
    failure["message"]["content"][0].update(is_error=True, content="the user said: no")
    t = transcript(tmp_path, answer, refusal, failure)
    assert list(t.log) == [("you", "my own\nNow"), ("you", "use the other table")]


def test_log_has_questions_and_plans_in_full(tmp_path):
    questions = [{"question": "Which one?", "options": [
        {"label": "Red", "description": "warm"}, {"label": "Blue"}]}]
    t = transcript(tmp_path, use("a", "AskUserQuestion", questions=questions),
                   use("b", "ExitPlanMode", plan="# Plan\nDo it"), use("c", "ExitPlanMode"))
    assert list(t.log) == [("claude", "Which one?\n  1. Red: warm\n  2. Blue"),
                           ("claude", "# Plan\nDo it"), ("tool", "ExitPlanMode")]


class Calls:
    def __init__(self, *calls):
        self.calls = {c.id: c for c in calls}
        self.ts = NOW - 7


def call(name, started=False, t=NOW - 20):
    return cm.Call(name, name, "", t, started)


def session(status, age=100, **extra):
    return {"status": status, "statusUpdatedAt": (NOW - age) * 1000, **extra}


def job(state, age=60, **extra):
    return {"state": state, "updatedAt": iso(NOW - age), **extra}


@pytest.mark.parametrize("info,state_file,calls,polls,subs,expected", [
    (None, job("failed"), (), 0, 0, ("needs", "failed", NOW - 60)),
    (None, job("blocked"), (), 0, 0, ("needs", "blocked", NOW - 60)),
    (None, job("working"), (), 0, 0, ("needs", "process gone", NOW - 60)),
    (None, job("working", 90000), (), 0, 0, None),
    (None, job("done"), (), 0, 0, ("idle", "", NOW - 60)),
    (None, job("done", updatedAt=iso(NOW - 90000)), (), 0, 0, None),
    (None, job("stopped"), (), 0, 0, None),
    (session("waiting", waitingFor="permission prompt"), None, (), 0, 0,
     ("needs", "permission prompt", NOW - 100)),
    (session("waiting", waitingFor="permission prompt"), None,
     (call("ExitPlanMode"),), 0, 0, ("needs", "plan approval", NOW - 20)),
    (session("busy"), None, (call("AskUserQuestion", True),), 0, 0,
     ("needs", "question", NOW - 20)),
    (session("busy"), None, (call("ExitPlanMode"),), 0, 0,
     ("needs", "plan approval", NOW - 20)),
    (session("busy"), None, (call("ExitPlanMode", True),), 0, 0,
     ("working", "", NOW - 20)),
    (session("idle"), None, (call("AskUserQuestion"),), 0, 0, ("idle", "", NOW - 100)),
    (session("idle"), job("failed"), (), 0, 0, ("needs", "failed", NOW - 100)),
    (session("busy"), job("failed"), (), 0, 0, ("working", "", NOW - 7)),
    (session("idle"), job("blocked"), (), 0, 0, ("needs", "blocked", NOW - 100)),
    (session("busy"), job("blocked"), (), 0, 0, ("working", "", NOW - 7)),
    (session("shell"), None, (), 0, 0, ("wait", "", NOW - 7)),
    (session("busy"), None, (), 2, 0, ("wait", "", NOW - 7)),
    (session("busy"), None, (), 1, 0, ("working", "", NOW - 7)),
    (session("idle"), job("working", inFlight={"tasks": 2}), (), 0, 0,
     ("wait", "", NOW - 7)),
    (session("idle"), None, (), 0, 1, ("wait", "", NOW - 7)),
    (session("idle", 10), None, (), 0, 0, ("done", "", NOW - 10)),
    (session("idle"), None, (), 0, 0, ("idle", "", NOW - 100)),
    (session("compacting"), None, (), 0, 0, ("working", "compacting", NOW - 7)),
])
def test_state_table(info, state_file, calls, polls, subs, expected):
    assert cm.decide(info, state_file, Calls(*calls), NOW, polls, subs) == expected


def fake_process(proc, pid, start, argv=("claude",), parent=0):
    folder = proc / str(pid)
    folder.mkdir(parents=True)
    fields = ["S", str(parent)] + ["0"] * 17 + [str(start)] + ["0"] * 10
    (folder / "stat").write_text(f"{pid} (a) b) {' '.join(fields)}")
    (folder / "cmdline").write_bytes("\0".join(argv).encode() + b"\0")
    # Background processes are named after their version.
    (folder / "comm").write_text(("2.1.0" if " " in argv[0] else argv[0]) + "\n")


@pytest.fixture
def world(tmp_path):
    base, proc = tmp_path / "base", tmp_path / "proc"
    proc.mkdir()
    (proc / "uptime").write_text("1000.0 1.0\n")
    (base / "sessions").mkdir(parents=True)
    return base, proc


def add_session(base, pid, start, sid="s1", **extra):
    info = {"pid": pid, "procStart": str(start), "sessionId": sid, "name": "demo",
            "cwd": "/srv/demo", "startedAt": (NOW - 5000) * 1000,
            **session("busy"), **extra}
    (base / "sessions" / f"{pid}.json").write_text(json.dumps(info))


def test_stale_pid_is_not_a_session(world):
    base, proc = world
    fake_process(proc, 11, 500)
    add_session(base, 11, 500)
    add_session(base, 12, 500, "s2")
    fake_process(proc, 13, 999)
    add_session(base, 13, 500, "s3")
    snap = cm.Collector(base, cm.LinuxProcesses(proc)).poll(NOW)
    assert [s.sid for s in snap.sessions] == ["s1"]
    assert sorted((p.pid, p.role) for p in snap.procs) == [(11, "session"), (13, "claude")]


def test_half_written_file_keeps_the_last_good_value(world):
    base, proc = world
    fake_process(proc, 11, 500)
    add_session(base, 11, 500)
    collector = cm.Collector(base, cm.LinuxProcesses(proc))
    collector.poll(NOW)
    (base / "sessions" / "11.json").write_text('{"pid": 11, "na')
    assert [s.sid for s in collector.poll(NOW).sessions] == ["s1"]


def test_process_roles(world):
    base, proc = world
    fake_process(proc, 1, 1, ("claude", "daemon", "run"))
    fake_process(proc, 2, 1, ("claude bg-pty-host", "--bg-pty-host"))
    fake_process(proc, 3, 1, ("claude bg-spare", "--bg-spare"))
    fake_process(proc, 4, 1, ("claude", "agents"))
    fake_process(proc, 5, 1, ("python",))
    roles = {p.pid: p.role for p in cm.Collector(base, cm.LinuxProcesses(proc)).poll(NOW).procs}
    assert roles == {1: "daemon", 2: "terminal host", 3: "spare", 4: "viewer"}


PS = """\
   11    1  501  2048   1.5 ttys003     01:40 Wed Dec  9 08:51:41 2026     claude
   12   11  501  1024   0.0 ??       02:00:00 Wed Dec  9 06:53:21 2026     claude bg-spare --bg-spare
   13    1    0  1024   0.0 ??    1-00:00:05 Tue Dec  8 08:53:16 2026     /opt/claude daemon run
   14    1  501  1024   0.0 ??          00:05 Wed Dec  9 08:53:16 2026     /Applications/Claude.app/Claude
   15    1  501     0   0.0 ??          00:05 Wed Dec  9 08:53:16 2026
"""


@pytest.fixture
def ps(monkeypatch):
    """Replace ps with fixed output; the list receives the options of each call."""
    calls = []

    def run(command, **options):
        calls.append(options)
        return SimpleNamespace(stdout=PS, returncode=0)

    monkeypatch.setattr(cm.subprocess, "run", run)
    monkeypatch.setattr(cm.os, "getuid", lambda: 501)
    return calls


def test_ps_output_is_read(ps):
    system = cm.MacProcesses()
    system.refresh()
    assert system.started(11) == "Wed Dec 9 08:51:41 2026"
    assert (system.terminal(11), system.terminal(12), system.terminal(99)) == ("ttys003", "", "")
    with pytest.raises(ProcessLookupError):
        system.started(99)
    assert [(p.pid, p.role, p.cpu, p.rss, p.age) for p in system.scan({11}, NOW)] == [
        (11, "session", 1.5, 2048 * 1024, 100),
        (12, "spare", 0.0, 1024 * 1024, 7200),
        (13, "daemon (other user)", 0.0, 1024 * 1024, 86405)]


def test_ps_ignores_the_language_and_time_zone(ps, monkeypatch):
    monkeypatch.setenv("LC_ALL", "sv_SE.UTF-8")
    monkeypatch.setenv("TZ", "Europe/Stockholm")
    cm.MacProcesses().refresh()
    assert (ps[0]["env"]["LC_ALL"], ps[0]["env"]["TZ"]) == ("C", "UTC")


@pytest.mark.parametrize("stored", ["Wed Dec 9 08:51:41 2026", "Wed Dec  9 08:51:41 2026"])
def test_mac_session_is_found(world, ps, stored):
    add_session(world[0], 11, stored)
    [found] = cm.Collector(world[0], cm.MacProcesses()).poll(NOW).sessions
    assert (found.pid, found.started) == (11, "Wed Dec 9 08:51:41 2026")


@pytest.mark.parametrize("error", [
    subprocess.TimeoutExpired("ps", 10), subprocess.CalledProcessError(1, "ps")])
def test_a_failing_ps_is_told(monkeypatch, error):
    def fail(*_, **options):
        raise error

    monkeypatch.setattr(cm.subprocess, "run", fail)
    monkeypatch.setattr(cm.sys, "platform", "darwin")
    assert cm.kill(opened(11)) == "could not kill paint: ps failed"
    assert cm.whereabouts(opened(11)) == "paint cannot be opened from here"


def test_mac_session_with_a_reused_pid_is_left_out(world, ps):
    add_session(world[0], 11, "Wed Dec 9 08:51:40 2026")
    assert cm.Collector(world[0], cm.MacProcesses()).poll(NOW).sessions == ()


def test_mac_kill_spares_a_reused_pid(ps, monkeypatch):
    killed = []
    monkeypatch.setattr(cm.os, "kill", lambda *call: killed.append(call))
    with pytest.raises(ProcessLookupError):
        cm.MacProcesses().terminate(11, "Wed Dec 9 08:51:40 2026")
    assert killed == []
    cm.MacProcesses().terminate(11, "Wed Dec 9 08:51:41 2026")
    assert killed == [(11, signal.SIGTERM)]


def test_subagents_finished_running_abandoned(world):
    base, proc = world
    fake_process(proc, 11, 500)
    add_session(base, 11, 500)
    main = base / "projects" / "-srv-demo" / "s1.jsonl"
    write_lines(main, [use("m", "Agent", description="look around")])
    folder = main.with_suffix("") / "subagents" / "workflows" / "w1"

    def agent(name, age, meta=None, records=()):
        path = folder / f"agent-{name}.jsonl"
        side = [{**r, "isSidechain": True} for r in records]
        write_lines(path, side or [{"type": "attachment"}])
        described = folder / f"agent-{name}.meta.json"
        described.write_text(json.dumps({"description": name, **(meta or {})}))
        for file in (path, described):
            os.utime(file, (NOW - age, NOW - age))

    agent("fresh", 5)
    agent("flagged", 5, {"finished": True})
    agent("journalled", 5)
    agent("abandoned", 900)
    agent("stuck", 900, records=[use("x", "Grep", pattern="needle")])
    agent("before-start", 9000)
    write_lines(folder / "journal.jsonl", [{"type": "result", "agentId": "journalled"}])
    [found] = cm.Collector(base, cm.LinuxProcesses(proc)).poll(NOW).sessions
    assert sorted(a.name for a in found.subs) == ["fresh", "stuck"]
    assert found.act == "delegate" and found.summary == "2 running"
    assert {a.label for a in found.subs} == {"Grep needle", "thinking"}


def headless(base, proc, pid, parent, sid, entrypoint="sdk-cli"):
    fake_process(proc, pid, 500, parent=parent)
    add_session(base, pid, 500, sid, name=sid, entrypoint=entrypoint)
    write_lines(base / "projects" / "-srv-demo" / f"{sid}.jsonl",
                [use(f"c-{sid}", command=f"make {sid}")])


def test_headless_run_is_a_subagent_of_the_session_that_started_it(world):
    base, proc = world
    fake_process(proc, 11, 500)
    add_session(base, 11, 500, status="idle")
    # A shell and a script stand between a session and what it starts.
    fake_process(proc, 20, 500, ("bash",), parent=11)
    headless(base, proc, 21, 20, "tester")
    headless(base, proc, 22, 21, "helper")
    [found] = cm.Collector(base, cm.LinuxProcesses(proc)).poll(NOW).sessions
    assert [(a.name, a.label) for a in found.subs] == [
        ("helper", "Bash make helper"), ("tester", "Bash make tester")]
    assert (found.state, found.summary) == ("wait", "2 running")


@pytest.mark.parametrize("entrypoint", ["sdk-py", "sdk-ts"])
def test_agent_sdk_run_is_a_subagent_too(world, entrypoint):
    base, proc = world
    fake_process(proc, 11, 500)
    add_session(base, 11, 500)
    headless(base, proc, 21, 11, "reviewer", entrypoint)
    [found] = cm.Collector(base, cm.LinuxProcesses(proc)).poll(NOW).sessions
    assert [a.name for a in found.subs] == ["reviewer"]


@pytest.mark.parametrize("parent,entrypoint", [(0, "sdk-cli"), (11, "cli")])
def test_other_sessions_stay_their_own(world, parent, entrypoint):
    base, proc = world
    fake_process(proc, 11, 500)
    add_session(base, 11, 500)
    fake_process(proc, 21, 500, parent=parent)
    add_session(base, 21, 500, "s2", entrypoint=entrypoint)
    snap = cm.Collector(base, cm.LinuxProcesses(proc)).poll(NOW)
    assert sorted(s.sid for s in snap.sessions) == ["s1", "s2"]


def test_mac_parent_is_read(ps):
    system = cm.MacProcesses()
    system.refresh()
    assert (system.parent(12), system.parent(11)) == (11, 1)


def test_dead_job_is_listed_once(world):
    base, proc = world
    folder = base / "jobs" / "ab12"
    folder.mkdir(parents=True)
    (folder / "state.json").write_text(json.dumps(
        job("blocked", needs="pick a colour", sessionId="s9", name="paint")))
    [found] = cm.Collector(base, cm.LinuxProcesses(proc)).poll(NOW).sessions
    assert (found.name, found.state, found.summary) == ("paint", "needs", "pick a colour")


def test_tints_stay_apart_and_stable(world):
    base, proc = world
    for pid in range(11, 19):
        fake_process(proc, pid, 500)
        add_session(base, pid, 500, f"s{pid}")
    collector = cm.Collector(base, cm.LinuxProcesses(proc))
    first = {s.sid: s.tint for s in collector.poll(NOW).sessions}
    assert sorted(first.values()) == list(range(8))
    assert {s.sid: s.tint for s in collector.poll(NOW).sessions} == first


def test_sprite_rows_have_equal_width():
    for _, _, _, frames in cm.SPRITES.values():
        for frame in frames:
            assert [cm.width(row) for row in frame] == [12] * 5
            for row in frame:
                assert row.translate(cm.ASCII).isascii()
                assert len(row.translate(cm.ASCII)) == 12
    assert all(len(t) == 8 and t.isascii() for frames in cm.TINY.values() for t in frames)


def test_fit_clips_by_display_width():
    assert cm.fit("翻訳ツール", 6) == "翻訳~ "
    assert cm.fit("a\x1b[31m", 8) == "a [31m  "
    assert cm.fit("a\u030a", 2) == "å "


def screen(snapshot, width, height, **options):
    commands, *_ = cm.layout(snapshot, width, height, 3, **options)
    for y, x, text, _ in commands:
        assert 0 <= y < height and 0 <= x and x + cm.width(text) <= width - 1
    return cm.render_text(commands)


def test_demo_covers_every_act():
    demo = cm.demo_snapshot(NOW, NOW)
    acts = {s.act for s in demo.sessions}
    assert acts == set(cm.SPRITES) == set(cm.TINY)


@pytest.mark.parametrize("procs", [False, True])
def test_layout_never_exceeds_the_screen(procs):
    demo = cm.demo_snapshot(NOW, NOW)
    for width in (20, 29, 30, 40, 44, 45, 59, 60, 80, 100, 137, 200):
        for height in (5, 6, 8, 11, 24, 30, 45, 60):
            for scroll in (0, 7, 999):
                screen(demo, width, height, scroll=scroll, procs=procs)
                screen(cm.Snapshot(NOW), width, height, procs=procs)


def test_tiny_screen_shows_counts_only():
    shown = screen(cm.demo_snapshot(NOW, NOW), 29, 20)
    assert shown.split() == "2 need you 2 idle 7 working".split()


def test_needs_stays_pinned_while_the_rest_scrolls():
    demo = cm.demo_snapshot(NOW, NOW)
    top = screen(demo, 80, 12)
    bottom = screen(demo, 80, 12, scroll=999)
    for shown in (top, bottom):
        assert "NEEDS YOU" in shown and "webshop-api" in shown
    assert "more:" in top and "more:" not in bottom
    assert top != bottom


def test_shrink_order():
    demo = cm.demo_snapshot(NOW, NOW)
    big = screen(demo, 200, 60)
    assert "╰┬───┬╯" in big and "(o'o)$  game-server" not in big
    medium = screen(demo, 100, 30)
    assert "game-server" in medium and "(o'o)$" in medium and "(-,-)" not in medium


@pytest.mark.parametrize("height,apart", [(14, cm.CARD_ROWS + 1), (13, 2)])
def test_a_blank_line_separates_rows_of_cards(height, apart):
    """One row less than the cards and the gap need leaves a line per session."""
    idle = [cm.Session(f"s{n}", f"name{n}", "/srv", cm.IDLE, cm.IDLE, NOW) for n in range(3)]
    lines = screen(cm.Snapshot(NOW, idle), 100, height).splitlines()
    first, second = (next(i for i, line in enumerate(lines) if name in line)
                     for name in ("name0", "name2"))
    assert second == first + apart
    assert bool(lines[second - 1]) == (height == 13)
    assert "more" not in lines[-2]


def test_spare_rows_go_to_subagents_under_their_parent():
    lines = screen(cm.demo_snapshot(NOW, NOW), 100, 60).splitlines()
    parent = next(i for i, line in enumerate(lines) if "api-audit" in line)
    assert any("check auth" in line for line in lines[parent + 1:])
    assert "more subagents)" in screen(cm.demo_snapshot(NOW, NOW), 100, 29)


def test_no_sessions():
    assert "no Claude sessions running" in screen(cm.Snapshot(NOW), 80, 24)


def notification():
    return prompt("<task-notification>done</task-notification>",
                  origin={"kind": "task-notification"})


def expansion():
    return prompt([{"type": "text", "text": "Review the change."}], isMeta=True)


@pytest.mark.parametrize("records", [
    [prompt("a word from next door", isMeta=True, origin={"kind": "peer"})],
    [prompt("<command-message>review</command-message>", isMeta=True), expansion()],
    [prompt("<command-name>/review</command-name>"), expansion()],
])
def test_peer_messages_and_expanded_commands_start_a_turn(tmp_path, records):
    assert not transcript(tmp_path, TURN_END, *records).turn_over


def test_meta_note_after_a_local_command_keeps_the_turn_over(tmp_path):
    records = [prompt("<command-name>/model</command-name>"),
               prompt("<local-command-stdout>ok</local-command-stdout>"),
               prompt("<system-reminder>note</system-reminder>", isMeta=True)]
    assert transcript(tmp_path, TURN_END, *records).turn_over


def side_agent(main, name, records, age=5, **meta):
    path = main.with_suffix("") / "subagents" / f"agent-{name}.jsonl"
    write_lines(path, [{**r, "isSidechain": True} for r in records])
    described = path.with_suffix(".meta.json")
    described.write_text(json.dumps({"description": name, **meta}))
    for file in (path, described):
        os.utime(file, (NOW - age, NOW - age))
    return path


@pytest.fixture
def live(world):
    """One busy session and the path of its transcript."""
    base, proc = world
    fake_process(proc, 11, 500)
    add_session(base, 11, 500)
    main = base / "projects" / "-srv-demo" / "s1.jsonl"
    write_lines(main, [use("m", "Agent"), result("m")])
    return cm.Collector(base, cm.LinuxProcesses(proc)), main


def only(collector):
    [found] = collector.poll(NOW).sessions
    return found


@pytest.mark.parametrize("running,state", [(True, "wait"), (False, "working")])
def test_notification_waits_for_a_reply_while_agents_run(live, running, state):
    collector, main = live
    write_lines(main, [TURN_END, notification()])
    if running:
        side_agent(main, "other", [prompt("look")])
    only(collector)
    assert only(collector).state == state


def test_reply_to_a_notification_reopens_the_turn(tmp_path):
    assert not transcript(tmp_path, TURN_END, notification(), use("a")).turn_over


@pytest.mark.parametrize("note", ["[Request interrupted by user]",
                                  "[Request interrupted by user for tool use]"])
def test_interrupted_subagent_is_not_running(live, note):
    collector, main = live
    side_agent(main, "stopped", [use("x"), prompt([{"type": "text", "text": note}])])
    assert not only(collector).subs


@pytest.mark.parametrize("cleared", [True, False])
def test_resumed_subagent_is_shown_again(live, cleared):
    collector, main = live
    path = side_agent(main, "again", [prompt("look")], age=100, finished=True)
    assert not only(collector).subs
    write_lines(path, [{**use("y", command="mvn verify"), "isSidechain": True}])
    os.utime(path, (NOW - 5, NOW - 5))
    if cleared:
        path.with_suffix(".meta.json").write_text('{"description": "again"}')
    assert [a.label for a in only(collector).subs] == ["Bash mvn verify"]


def test_large_result_does_not_hide_a_parallel_call(live):
    collector, main = live
    big = result("r")
    big["message"]["content"][0]["content"] = "x" * 70_000
    side_agent(main, "busy", [use("b", command="make"), use("r", "Read"), big], age=900)
    assert [a.label for a in only(collector).subs] == ["Bash make"]


def test_moved_and_deleted_transcripts(live):
    collector, main = live
    write_lines(main, [use("a", command="make")])
    assert only(collector).summary == "make"
    moved = main.parent.parent / "elsewhere" / main.name
    moved.parent.mkdir()
    main.rename(moved)
    assert only(collector).sid == "s1"
    assert only(collector).summary == "make"
    moved.unlink()
    assert only(collector).sid == "s1"


def test_replaced_transcript_is_read_afresh(tmp_path):
    t = transcript(tmp_path, use("old"))
    other = tmp_path / "other.jsonl"
    write_lines(other, [use("new", "Edit"), {"type": "attachment", "pad": "x" * 999}])
    other.replace(t.path)
    t.update()
    assert list(t.calls) == ["new"]


@pytest.mark.parametrize("content", [
    '{"sessionId": {}}', '{"sessionId": "s2", "jobId": {}}', "[" * 100_000])
def test_one_odd_file_does_not_stop_the_poll(live, content):
    collector, main = live
    with open(main, "a") as f:
        f.write("[" * 100_000 + "\n")
    job_file = collector.base / "jobs" / "j9" / "state.json"
    job_file.parent.mkdir(parents=True)
    job_file.write_text(content)
    fake_process(collector.system.proc, 12, 500)
    (collector.base / "sessions" / "12.json").write_text(
        content.replace("{", '{"pid": 12, "procStart": "500", ', 1))
    assert "s1" in [s.sid for s in collector.poll(NOW).sessions]


@pytest.mark.parametrize("extra,since", [({"startedAt": (NOW - 70) * 1000}, NOW - 70),
                                         ({}, NOW)])
def test_missing_status_time(extra, since):
    assert cm.decide({"status": "idle", **extra}, None, None, NOW)[2] == since


def test_no_color_keeps_the_terminal_colours(monkeypatch):
    calls = []
    monkeypatch.setenv("NO_COLOR", "1")
    monkeypatch.setattr(cm.curses, "has_colors", lambda: True)
    for name in ("start_color", "use_default_colors"):
        monkeypatch.setattr(cm.curses, name, lambda name=name: calls.append(name))
    assert cm.base_styles()["alert"] == cm.curses.A_BOLD
    assert "use_default_colors" in calls


@pytest.mark.parametrize("height", [6, 7, 8])
def test_scrolling_reaches_every_session(height):
    demo = cm.demo_snapshot(NOW, NOW)
    seen = "".join(screen(demo, 80, height, scroll=i) for i in range(60))
    assert not [s.name for s in demo.sessions if s.name not in seen]


@pytest.mark.parametrize("width,columns", [
    (30, ["CPU"]), (40, ["CPU", "MEMORY"]), (60, ["CPU", "MEMORY", "UPTIME"])])
def test_process_table_keeps_the_numbers_on_narrow_screens(width, columns):
    shown = screen(cm.demo_snapshot(NOW, NOW), width, 10, procs=True).splitlines()[1]
    assert shown.split() == ["PID", "ROLE", *columns]


def test_hidden_subagent_count_follows_the_last_one_shown():
    def working(name, newest):
        subs = tuple(cm.Sub(f"{name}-{i}", "think", "thinking", NOW, newest - i * 40)
                     for i in (0, 1))
        return cm.Session(name, name, "/srv", "working", "think", NOW, subs=subs)

    snapshot = cm.Snapshot(NOW, (working("alpha", 30), working("beta", 50)))
    lines = screen(snapshot, 80, 7).splitlines()
    assert [i for i, line in enumerate(lines) if "more subagents" in line] == [
        max(i for i, line in enumerate(lines) if "+ " in line and "-" in line)]


def test_wide_characters_keep_columns_without_utf8():
    assert cm.printable("翻訳 a\u030a ╭", False, False) == "???? a ."


def test_no_sessions_on_a_low_screen():
    assert "no Claude sessions running" in screen(cm.Snapshot(NOW), 80, 6)


@pytest.mark.parametrize("width", [30, 40, 45, 56, 60, 80])
def test_footer_keeps_the_bell_state(width):
    demo = cm.demo_snapshot(NOW, NOW)
    footer = screen(demo, width, 20, bell=True).splitlines()[-1]
    assert "bell on" in footer
    assert "~" not in footer
    assert "+" not in footer or footer.endswith("+ daemon, 2 helpers")


def grid_of(width, height=60):
    return cm.layout(cm.demo_snapshot(NOW, NOW), width, height)[2]


def walk(grid, sid, *keys):
    for key in keys:
        sid = cm.move(grid, sid, key)
    return sid


def test_arrows_follow_the_cards():
    grid = grid_of(100)
    names = [[s.name for s in row] for row in grid]
    assert names[:3] == [["webshop-api"], ["翻訳ツール"], ["blog-theme", "fakturaläsare"]]
    up, down = cm.curses.KEY_UP, cm.curses.KEY_DOWN
    left, right = cm.curses.KEY_LEFT, cm.curses.KEY_RIGHT
    assert walk(grid, "webshop-api", down, down) == "blog-theme"
    assert walk(grid, "webshop-api", down, down, right) == "fakturaläsare"
    assert walk(grid, "fakturaläsare", down) == names[3][1]
    assert walk(grid, "fakturaläsare", right) == names[3][0]
    assert walk(grid, names[3][2], up) == "fakturaläsare"
    assert walk(grid, "webshop-api", up) == walk(grid, "webshop-api", left) == "webshop-api"
    assert walk(grid, names[-1][-1], down) == walk(grid, names[-1][-1], right) == names[-1][-1]
    assert walk(grid, "gone", down) == "webshop-api"
    assert walk((), "gone", down) == "gone"


@pytest.mark.parametrize("width", [30, 44, 60, 80, 137])
@pytest.mark.parametrize("height", [6, 7, 8, 12, 24, 60])
def test_selected_session_is_always_visible(width, height):
    demo, scroll = cm.demo_snapshot(NOW, NOW), 0
    sids = [s.sid for row in grid_of(width, height) for s in row]
    assert len(sids) == len(demo.sessions)
    for sid in sids + sids[::-1]:
        screen(demo, width, height, scroll=scroll, selected=sid)
        commands, scroll, _ = cm.layout(demo, width, height, 3, scroll, selected=sid)
        [name] = [text for _, _, text, style in commands if style.startswith("pick")]
        assert name.rstrip(" ~") and sid.startswith(name.rstrip(" ~"))


def test_background_sessions_and_dead_jobs_can_be_attached(world):
    base, proc = world
    fake_process(proc, 11, 500)
    add_session(base, 11, 500, jobId="ab12", kind="bg")
    folder = base / "jobs" / "cd34"
    folder.mkdir(parents=True)
    (folder / "state.json").write_text(json.dumps(job("blocked", sessionId="s9")))
    snap = cm.Collector(base, cm.LinuxProcesses(proc)).poll(NOW)
    assert {s.job for s in snap.sessions} == {"ab12", "cd34"}


def opened(pid):
    return cm.Session("s1", "paint", "/srv", "idle", "idle", NOW, pid=pid)


@pytest.mark.parametrize("target,where", [("/dev/pts/14", "pts/14"), ("/dev/tty2", "tty2")])
def test_session_in_another_terminal_tells_where_it_is(tmp_path, target, where):
    (tmp_path / "11" / "fd").mkdir(parents=True)
    (tmp_path / "11" / "fd" / "0").symlink_to(target)
    assert cm.whereabouts(opened(11), cm.LinuxProcesses(tmp_path)) == (
        f"paint is open in {where}: type /background there to open it here")


def test_session_without_a_terminal_cannot_be_opened(tmp_path):
    (tmp_path / "11" / "fd").mkdir(parents=True)
    (tmp_path / "11" / "fd" / "0").symlink_to("/dev/null")
    for pid in (11, 12):
        assert (cm.whereabouts(opened(pid), cm.LinuxProcesses(tmp_path))
                == "paint cannot be opened from here")


def test_message_takes_the_place_of_the_footer():
    shown = screen(cm.demo_snapshot(NOW, NOW), 60, 20, message="paint is elsewhere")
    assert shown.splitlines()[-1] == " paint is elsewhere"


@pytest.mark.parametrize("code,problem", [
    (0, ""), (1, "claude attach ab12 failed with exit code 1")])
def test_background_session_gets_the_terminal(monkeypatch, code, problem):
    seen, before = [], signal.getsignal(signal.SIGTSTP)

    def attach(command):
        seen.append((command, signal.getsignal(signal.SIGTSTP)))
        return SimpleNamespace(returncode=code)

    monkeypatch.setattr(cm.subprocess, "run", attach)
    monkeypatch.setattr(cm.curses, "endwin", lambda: None)
    monkeypatch.setattr(cm.curses, "flushinp", lambda: None)
    try:
        chosen = cm.Session("s1", "paint", "/srv", "idle", "idle", NOW, job="ab12")
        assert cm.enter(SimpleNamespace(clear=lambda: None), chosen) == problem
        assert seen == [(["claude", "attach", "ab12"], signal.SIG_DFL)]
        assert signal.getsignal(signal.SIGTSTP) is cm.suspend
    finally:
        signal.signal(signal.SIGTSTP, before)


@pytest.fixture
def sleeper():
    process = subprocess.Popen(["sleep", "60"])
    yield process
    process.kill()
    process.wait()


def running(process, **changes):
    system = cm.processes()
    system.refresh()
    started = system.started(process.pid)
    return replace(opened(process.pid), **{"started": started, **changes})


def test_killing_a_session_ends_its_process(sleeper):
    assert cm.kill(running(sleeper)) == "paint was told to exit"
    assert sleeper.wait(5) == -signal.SIGTERM


def test_a_reused_pid_is_not_killed(sleeper):
    assert cm.kill(running(sleeper, started="1")) == "could not kill paint: No such process"
    assert sleeper.poll() is None


@pytest.mark.parametrize("code,error,outcome", [
    (0, "", "paint was stopped"),
    (1, "Looking\nNo such job\n", "could not kill paint: No such job"),
    (3, "", "could not kill paint: exit code 3")])
def test_background_session_is_stopped_by_claude(monkeypatch, code, error, outcome):
    seen = []

    def stop(command, **_):
        seen.append(command)
        return SimpleNamespace(returncode=code, stderr=error, stdout="")

    monkeypatch.setattr(cm.subprocess, "run", stop)
    assert cm.kill(replace(opened(11), job="ab12")) == outcome
    assert seen == [["claude", "stop", "ab12"]]


def test_a_stop_that_hangs_is_given_up(monkeypatch):
    def hang(command, timeout, **_):
        raise subprocess.TimeoutExpired(command, timeout)

    monkeypatch.setattr(cm.subprocess, "run", hang)
    assert cm.kill(replace(opened(11), job="ab12")) == "could not kill paint: no answer from claude"


@pytest.mark.parametrize("platform,frozen,before,after", [
    ("linux", True, {"LD_LIBRARY_PATH": "/tmp/x", "LD_LIBRARY_PATH_ORIG": "/usr/lib"},
     {"LD_LIBRARY_PATH": "/usr/lib", "PYINSTALLER_RESET_ENVIRONMENT": "1"}),
    ("linux", True, {"LD_LIBRARY_PATH": "/tmp/x"}, {"PYINSTALLER_RESET_ENVIRONMENT": "1"}),
    ("linux", True, {}, {"PYINSTALLER_RESET_ENVIRONMENT": "1"}),
    # The packaged monitor has no need to change the path there.
    ("darwin", True, {"LD_LIBRARY_PATH": "/opt/lib"},
     {"LD_LIBRARY_PATH": "/opt/lib", "PYINSTALLER_RESET_ENVIRONMENT": "1"}),
    ("linux", False, {"LD_LIBRARY_PATH": "/opt/lib"}, {"LD_LIBRARY_PATH": "/opt/lib"})])
def test_other_programs_get_their_own_libraries(monkeypatch, platform, frozen, before, after):
    monkeypatch.setattr(cm.sys, "platform", platform)
    monkeypatch.setattr(cm.sys, "frozen", frozen, raising=False)
    cm.restore_environment(before)
    assert before == after


def test_more_signals_do_not_disturb_the_end():
    before = {number: signal.getsignal(number) for number in cm.ENDINGS}
    try:
        with pytest.raises(SystemExit):
            cm.leave()
        # A signal on its way while its handler becomes SIG_IGN is reported as an error.
        assert signal.SIG_IGN not in [signal.getsignal(number) for number in cm.ENDINGS]
        for number in cm.ENDINGS:
            signal.raise_signal(number)
    finally:
        for number, handler in before.items():
            signal.signal(number, handler)


def test_live_sessions_know_when_their_process_started(live):
    assert only(live[0]).started == "500"


def press(monkeypatch, keys, *sessions, source=None, title=None):
    """Run the live view with these keys, then q; return the killed and the footers."""
    killed, footers, keys = [], [], iter([*keys, "q"])
    screen = SimpleNamespace(
        getmaxyx=lambda: (24, 100), erase=lambda: None, noutrefresh=lambda: None,
        timeout=lambda _: None,
        addstr=lambda y, x, text, style: footers.append(text.strip()) if y == 23 else None,
        getch=lambda: key if isinstance(key := next(keys), int) else ord(key))
    monkeypatch.setattr(cm, "base_styles", dict)
    monkeypatch.setattr(cm, "kill", lambda s: killed.append(s.name) or f"{s.name} is gone")
    for name in ("curs_set", "doupdate"):
        monkeypatch.setattr(cm.curses, name, lambda *_: None)
    before = signal.getsignal(signal.SIGTSTP)
    try:
        cm.run(screen, source or (lambda: cm.Snapshot(NOW, sessions)),
               SimpleNamespace(no_anim=True, bell=False, ascii=False), True,
               title or cm.Title(io.StringIO()))
    finally:
        signal.signal(signal.SIGTSTP, before)
    return killed, footers


QUESTION = "Press y to kill paint, any other key to cancel"


def test_kill_waits_for_a_yes(monkeypatch):
    killed, footers = press(monkeypatch, ["x", -1, cm.curses.KEY_RESIZE, "y"], opened(11))
    assert killed == ["paint"]
    assert footers[1:] == [QUESTION] * 3 + ["paint is gone"]


def test_suspending_keeps_the_question(monkeypatch):
    stops = []
    monkeypatch.setattr(cm, "suspend", lambda *_: stops.append(1))
    killed, footers = press(monkeypatch, ["x", "\x1a", "y"], opened(11))
    assert (stops, killed) == ([1], ["paint"])
    assert footers[1:] == [QUESTION] * 2 + ["paint is gone"]


@pytest.mark.parametrize("key", ["n", "x", "\n", "\x1b", "q", cm.curses.KEY_DOWN])
def test_any_other_key_cancels_the_kill(monkeypatch, key):
    killed, footers = press(monkeypatch, ["x", key, "y"], opened(11))
    assert not killed
    assert footers[1] == QUESTION and footers[2] == footers[3] == footers[0]


def test_the_session_asked_about_is_the_one_killed(monkeypatch):
    other = replace(opened(12), sid="s2", name="other", since=NOW + 1)
    assert press(monkeypatch, [cm.curses.KEY_RIGHT, "x", "y"], opened(11), other)[0] == ["other"]



def test_kill_is_not_offered_in_the_process_table(monkeypatch):
    killed, footers = press(monkeypatch, ["p", "x", "y"], opened(11))
    assert not killed and "x kill" in footers[0] and "x kill" not in footers[1]


@pytest.mark.parametrize("text,w,rows", [
    ("one two three", 7, ("one two", "three")),
    ("abcdefgh", 3, ("abc", "def", "gh")),
    ("    indented", 6, ("    in", "dented")),
    ("a\n\n\tb", 9, ("a", "", "    b")),
    ("翻訳ツール", 5, ("翻訳", "ツー", "ル")),
    ("a\x1b[1mb", 9, ("a [1mb",)),
    ("", 9, ())])
def test_wrapping(text, w, rows):
    assert cm.wrapped(text, w) == rows


def talk(*texts):
    return tuple(("claude", text) for text in texts)


def shown(reader, log, room=4):
    """The text of the panel without its bar and its last row."""
    lines = reader.lines(replace(opened(11), log=log), 40, room)
    assert len(lines) <= room
    return [line[1][1].rstrip() for line, _ in lines[:-1]]


def test_panel_follows_the_end_until_scrolled_up():
    log, reader = talk(*"abcdefgh"), cm.Reader()
    assert shown(reader, log) == ["f", "g", "h"]
    log += talk("i")
    assert shown(reader, log) == ["g", "h", "i"]
    reader.pages = -1
    assert shown(reader, log) == ["e", "f", "g"]
    assert shown(reader, log[2:] + talk("j", "k")) == ["e", "f", "g"]
    for _ in range(3):
        reader.pages = 1
        shown(reader, log)
    assert shown(reader, log + talk("j")) == ["h", "i", "j"]


def test_panel_survives_a_new_width_and_lost_text():
    reader, log = cm.Reader(), talk("word " * 40, *"abcd")
    reader.pages = -1
    reader.lines(replace(opened(11), log=log), 20, 5)
    assert shown(reader, log)
    assert shown(reader, talk(*"wxyz")) == ["w", "x", "y"]
    assert shown(reader, ()) == ["nothing said yet"]


def test_panel_holds_the_passage_when_the_width_changes():
    session = replace(opened(11), log=talk(" ".join(f"w{i:03}" for i in range(600))))
    reader = cm.Reader()
    reader.pages = -1

    def first(w):
        return int(reader.lines(session, w, 12)[0][0][1][1].split()[0][1:])

    place = first(150)
    assert 0 <= place - first(60) < 15 and 0 <= place - first(150) < 40


def test_panel_closes_when_its_session_ends(monkeypatch):
    source = iter([(opened(11),)] * 3 + [()])
    _, footers = press(monkeypatch, ["\n", -1], source=lambda: cm.Snapshot(NOW, next(source)))
    assert "enter close" in footers[1] and "enter expand" in footers[2]


def test_a_tool_call_takes_one_row():
    assert shown(cm.Reader(), (("tool", "Bash cat <<E\n" + "x" * 90 + "\nE"),)) == [
        "+ Bash cat <<E " + "x" * 20 + "~"]


@pytest.mark.parametrize("width", [30, 44, 60, 80, 137])
@pytest.mark.parametrize("height", [6, 7, 8, 12, 24, 60])
def test_expanded_session_is_visible_with_the_end_of_its_text(width, height):
    demo = cm.demo_snapshot(NOW, NOW)
    log = talk(*(f"line {i}" for i in range(99)))
    demo = replace(demo, sessions=tuple(replace(s, log=log) for s in demo.sessions))
    scroll = 0
    for sid in [s.sid for row in grid_of(width, height) for s in row]:
        commands, scroll, grid = cm.layout(demo, width, height, 3, scroll, selected=sid,
                                           reader=cm.Reader())
        assert sum(style.startswith("pick") for *_, style in commands) == 1
        text = cm.render_text(commands)
        assert "line 98" in text and "╰ PgUp" in text
        assert len([s for row in grid for s in row]) == len(demo.sessions)


def test_enter_expands_and_o_opens(monkeypatch):
    entered = []
    monkeypatch.setattr(cm, "enter", lambda _, s: entered.append(s.name) or "")
    _, footers = press(monkeypatch, ["\n", "\n", "\n", "\x1b", "o"], opened(11))
    assert ["enter close" in f for f in footers] == [False, True, False, True, False, False]
    assert entered == ["paint"]


@pytest.mark.parametrize("state,ends,listed", [
    ("done", [], True),
    ("done", ["done"], True),
    ("done", ["done", "killed"], False),
    ("done", ["killed", "done"], True),
    ("blocked", ["killed"], True)])
def test_a_stopped_finished_job_is_not_listed(world, state, ends, listed):
    base, proc = world
    folder = base / "jobs" / "cd34"
    folder.mkdir(parents=True)
    (folder / "state.json").write_text(json.dumps(job(state, sessionId="s9")))
    (base / "daemon.log").write_text("".join(
        f"[{iso(NOW)}] [bg] bg settled cd34 ({end})\n" for end in ends))
    snap = cm.Collector(base, cm.LinuxProcesses(proc)).poll(NOW)
    assert bool(snap.sessions) == listed


def test_dead_job_keeps_its_text(world):
    base, proc = world
    folder = base / "jobs" / "cd34"
    folder.mkdir(parents=True)
    (folder / "state.json").write_text(json.dumps(job("blocked", sessionId="s9")))
    write_lines(base / "projects" / "p" / "s9.jsonl", [said("stuck here")])
    assert only(cm.Collector(base, cm.LinuxProcesses(proc))).log == (("claude", "stuck here"),)


@pytest.mark.parametrize("columns, hint", [
    (100, "o open (Ctrl+Z back)  x kill"), (80, "o open ^Z back  x kill"), (76, "o open  x kill")])
def test_footer_tells_how_to_get_back_as_far_as_there_is_room(columns, hint):
    commands, *_ = cm.layout(cm.demo_snapshot(0, 0), columns, 30)
    assert hint in cm.render_text(commands).splitlines()[-1]


def waiting(pid, name, since):
    return replace(opened(pid), sid=name, name=name, state=cm.NEEDS, act="needs",
                   reason="question", since=since)


IN_NEED = (opened(10), waiting(11, "late", NOW), waiting(12, "early", NOW - 60))


@pytest.mark.parametrize("selected,following", [
    ("s1", "early"), ("early", "late"), ("late", "early"), (None, "early")])
def test_next_in_need_goes_by_the_longest_wait_and_wraps(selected, following):
    assert cm.next_needing(IN_NEED, selected) == following


def test_nobody_is_next_when_nobody_needs_you():
    assert cm.next_needing((opened(10),), "s1") is None


@pytest.mark.parametrize("presses,name", [(1, "early"), (2, "late"), (3, "early")])
def test_tab_selects_who_needs_you(monkeypatch, presses, name):
    # The arrow leaves the first of them, which is selected at the start.
    keys = [cm.curses.KEY_DOWN] * 2 + ["\t"] * presses + ["x", "y"]
    assert press(monkeypatch, keys, *IN_NEED)[0] == [name]


def test_tab_tells_when_nobody_needs_you(monkeypatch):
    _, footers = press(monkeypatch, ["\t", "x", "y"], opened(11))
    assert footers[1] == "no session needs you"
    assert footers[2] == QUESTION


def test_tab_is_ignored_in_the_process_table(monkeypatch):
    _, footers = press(monkeypatch, ["p", "\t"], opened(11))
    assert footers[2] == footers[1]


def test_tab_starts_the_text_of_the_next_session_at_its_end(monkeypatch):
    readers, reader = [], cm.Reader
    monkeypatch.setattr(cm, "Reader", lambda: readers.append(reader()) or readers[-1])
    press(monkeypatch, ["\n", "\t"], *IN_NEED)
    assert len(readers) == 2


def footer_of(sessions, columns):
    commands, *_ = cm.layout(cm.Snapshot(NOW, sessions), columns, 30)
    return cm.render_text(commands).splitlines()[-1]


def test_footer_offers_tab_only_when_of_use_and_with_room():
    assert "x kill  tab next in need  a animation" in footer_of(IN_NEED, 120)
    assert "tab" not in footer_of((opened(10),), 120)
    narrow = footer_of(IN_NEED, 80)
    assert "tab" not in narrow and "o open ^Z back" in narrow and "b bell" in narrow


DEAD = replace(opened(0), job="ab12")
REMOVAL = "Press y to remove paint and its worktree, any other key to cancel"


@pytest.mark.parametrize("code,error,outcome", [
    (0, "", "paint was removed"),
    (1, "Worktree has changes\n\n  worktree kept at /w\n",
     "could not remove paint: Worktree has changes; worktree kept at /w"),
    (3, "", "could not remove paint: exit code 3")])
def test_dead_job_is_removed_by_claude(monkeypatch, code, error, outcome):
    seen = []

    def rm(command, **_):
        seen.append(command)
        return SimpleNamespace(returncode=code, stderr=error, stdout="")

    monkeypatch.setattr(cm.subprocess, "run", rm)
    assert cm.remove(DEAD) == outcome
    assert seen == [["claude", "rm", "ab12"]]


@pytest.mark.parametrize("error,reason", [
    (FileNotFoundError(2, "No such file or directory"), "No such file or directory"),
    (subprocess.TimeoutExpired("claude", 60), "no answer from claude")])
def test_a_removal_that_cannot_run_is_reported(monkeypatch, error, reason):
    def fail(command, **_):
        raise error

    monkeypatch.setattr(cm.subprocess, "run", fail)
    assert cm.remove(DEAD) == f"could not remove paint: {reason}"


def removals(monkeypatch, keys, source):
    removed = []
    monkeypatch.setattr(cm, "remove", lambda s: removed.append(s.name) or f"{s.name} is gone")
    killed, footers = press(monkeypatch, keys, source=source)
    assert not killed
    return removed, footers


def test_x_removes_a_dead_job_after_a_yes(monkeypatch):
    removed, footers = removals(monkeypatch, ["x", "y"], lambda: cm.Snapshot(NOW, (DEAD,)))
    assert removed == ["paint"]
    assert footers[1:] == [REMOVAL, "paint is gone"]


def test_any_other_key_keeps_a_dead_job(monkeypatch):
    assert not removals(monkeypatch, ["x", "n", "y"], lambda: cm.Snapshot(NOW, (DEAD,)))[0]


def test_a_job_that_runs_again_is_not_removed(monkeypatch):
    again = replace(DEAD, pid=11)
    # One frame picks the selection, the next takes the x.
    snapshots = iter([(DEAD,), (DEAD,)])
    removed, footers = removals(monkeypatch, ["x", "y"],
                                lambda: cm.Snapshot(NOW, next(snapshots, (again,))))
    assert not removed and footers[2] == "paint is running again"


def test_a_session_without_a_process_or_job_cannot_be_killed(monkeypatch):
    killed, footers = press(monkeypatch, ["x", "y"], opened(0))
    assert not killed and footers[1] == "paint has no process to kill"


class Screen(io.StringIO):
    def isatty(self):
        return True


def written(out):
    """What was written since the last time."""
    text = out.getvalue()
    out.seek(0)
    out.truncate()
    return text


SAVE, RESTORE = "\x1b[22;2t", "\x1b[23;2t"


def test_title_is_written_when_it_changes_and_then_given_back():
    out = Screen()
    title = cm.Title(out, "xterm")
    title.show("one")
    assert written(out) == SAVE + "\x1b]2;one\x07"
    title.show("one")
    assert written(out) == ""
    title.show("two")
    assert written(out) == "\x1b]2;two\x07"
    title.release()
    assert written(out) == RESTORE
    title.release()
    assert written(out) == ""


def test_title_steps_aside_and_keeps_the_old_one():
    out = Screen()
    title = cm.Title(out, "xterm")
    title.aside()
    assert written(out) == ""
    title.show("one")
    written(out)
    title.aside()
    assert written(out) == RESTORE + SAVE
    title.show("one")
    assert written(out) == "\x1b]2;one\x07"


@pytest.mark.parametrize("out,term", [(io.StringIO(), "xterm"), (Screen(), "linux"),
                                      (Screen(), "dumb")])
def test_title_is_left_alone_where_it_cannot_be_set(out, term):
    title = cm.Title(out, term)
    title.show("one")
    title.aside()
    title.release()
    assert out.getvalue() == ""


@pytest.mark.parametrize("sessions,text", [
    ((), "claude-monitor"), ((opened(10),), "claude-monitor"),
    (IN_NEED[:2], "1 needs you - claude-monitor"), (IN_NEED, "2 need you - claude-monitor")])
def test_title_counts_who_needs_you(monkeypatch, sessions, text):
    out = Screen()
    press(monkeypatch, [], *sessions, title=cm.Title(out, "xterm"))
    assert f"\x1b]2;{text}\x07" in out.getvalue()


def test_title_steps_aside_for_an_opened_session_and_a_stop(monkeypatch):
    out, seen = Screen(), []
    monkeypatch.setattr(cm, "enter", lambda *_: seen.append(written(out)) or "")
    monkeypatch.setattr(cm, "suspend", lambda *_: seen.append(written(out)))
    press(monkeypatch, ["o", "\x1a"], opened(11), title=cm.Title(out, "xterm"))
    assert [text.endswith(RESTORE + SAVE) for text in seen] == [True, True]
