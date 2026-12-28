#!/usr/bin/env python3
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

"""Show the Claude sessions and agents on this machine and what each is doing."""
import argparse
import contextlib
import curses
import errno
import functools
import json
import locale
import os
import re
import shutil
import signal
import subprocess
import sys
import termios
import threading
import time
import unicodedata
import zlib
from collections import deque
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from urllib.parse import urlsplit

__version__ = "0.0.1"

NEEDS, WAIT, WORKING, DONE, IDLE = "needs", "wait", "working", "done", "idle"
YOU, CLAUDE, TOOL = "you", "claude", "tool"
ACTS = {
    "Bash": "shell", "Edit": "write", "Write": "write", "NotebookEdit": "write",
    "Read": "read", "Grep": "read", "Glob": "read", "WebFetch": "web",
    "WebSearch": "web", "Agent": "delegate", "Task": "delegate",
    "Workflow": "delegate", "Monitor": "wait", "TaskOutput": "wait",
}
LOCAL_COMMAND = ("<local-command-", "<command-name>")
# Expanded into a prompt when marked isMeta records follow.
COMMAND = ("<command-name>", "<command-message>")
SHELL_OUTPUT = ("<bash-stdout>", "<bash-stderr>")
REFUSED = "the user said:"
RECENT = 600
LOG = 300
SCAN_EVERY = 5
CARD_ROWS = 5
PAGES = {curses.KEY_PPAGE: -1, curses.KEY_NPAGE: 1}
ENTER = (ord("\n"), ord("\r"), curses.KEY_ENTER)
ESCAPE = 27
TAB = 9
CTRL_Z = 26
ENDINGS = (signal.SIGINT, signal.SIGTERM, signal.SIGHUP)
MOVES = {ord("j"): curses.KEY_DOWN, ord("k"): curses.KEY_UP,
         curses.KEY_DOWN: curses.KEY_DOWN, curses.KEY_UP: curses.KEY_UP,
         curses.KEY_LEFT: curses.KEY_LEFT, curses.KEY_RIGHT: curses.KEY_RIGHT}

# (bulb column, first prop row, ticks per frame, frames)
SPRITES = {
"needs": (2, 5, 2, ((
r"     !      ",
r" \ ╭─┴─╮ /  ",
r"  ╰╯O O╰╯   ",
r"  │  o  │   ",
r"  ╰┬───┬╯   "), (
r"   ! ! !    ",
r"  │╭─┴─╮│   ",
r"  ╰╯O O╰╯   ",
r"  │  O  │   ",
r"  ╰┬───┬╯   "), (
r"     !      ",
r" \ ╭─┴─╮ /  ",
r"  ╰╯O O╰╯   ",
r"  │  O  │   ",
r"  ╰┬───┬╯   "), (
r"   ! ! !    ",
r"   ╭─┴─╮    ",
r" ──╯- -╰──  ",
r"  │  o  │   ",
r"  ╰┬───┬╯   "))),
"idle": (2, 5, 4, ((
r"     ╭╮     ",
r"   ╭─┴─╮    ",
r"  ╭╯- -╰╮ z ",
r"  │  .  │   ",
r"  ╰─────╯   "), (
r"     ╭╮     ",
r"   ╭─┴─╮  z ",
r"  ╭╯- -╰╮   ",
r"  │  o  │   ",
r"  ╰─────╯   "), (
r"     ╭╮   Z ",
r"   ╭─┴─╮ z  ",
r"  ╭╯- -╰╮   ",
r"  │  .  │   ",
r"  ╰─────╯   "))),
"think": (2, 5, 2, ((
r"    \|      ",
r"   ╭─┴─╮ .  ",
r"  ╭╯° °╰╮   ",
r"  │  ~  │   ",
r"  ╰┬───┬╯   "), (
r"    \|/   o ",
r"   ╭─┴─╮ .  ",
r"  ╭╯° °╰╮   ",
r"  │  ~  │   ",
r"  ╰┬───┬╯   "), (
r"     |/ o O ",
r"   ╭─┴─╮ .  ",
r"  ╭╯- -╰╮   ",
r"  │  ~  │   ",
r"  ╰┬───┬╯   "))),
"shell": (2, 3, 1, ((
r"    \|/     ",
r"   ╭─┴─╮    ",
r"  ╭╯o o╰╮   ",
r"╭─┴─────┴─╮ ",
r"│$ _      │ "), (
r"    \|/     ",
r"   ╭─┴─╮    ",
r"  ╭╯o o╰╮   ",
r"╭─┴─────┴─╮ ",
r"│$ ══_    │ "), (
r"     |/     ",
r"   ╭─┴─╮    ",
r"  ╭╯o o╰╮   ",
r"╭─┴─────┴─╮ ",
r"│$ ════_  │ "), (
r"    \|      ",
r"   ╭─┴─╮    ",
r"  ╭╯- -╰╮   ",
r"╭─┴─────┴─╮ ",
r"│$ ══════_│ "))),
"write": (0, 5, 1, ((
r"  \|/       ",
r" ╭─┴─╮   /  ",
r"╭╯o o╰╮ /   ",
r"│  ─  ├/    ",
r"╰─────╯_    "), (
r"  \|/       ",
r" ╭─┴─╮    / ",
r"╭╯o o╰╮  /  ",
r"│  ─  ├─/   ",
r"╰─────╯~_   "), (
r"   |/       ",
r" ╭─┴─╮     /",
r"╭╯ oo╰╮   / ",
r"│  ─  ├──/  ",
r"╰─────╯~~_  "))),
"read": (2, 3, 2, ((
r"    \|/     ",
r"   ╭─┴─╮    ",
r"  ╭╯oo ╰╮   ",
r"╭────┬────╮ ",
r"│=== │=== │ "), (
r"    \|/     ",
r"   ╭─┴─╮    ",
r"  ╭╯o o╰╮   ",
r"╭────┬────╮ ",
r"│=== │=== │ "), (
r"    \|/     ",
r"   ╭─┴─╮    ",
r"  ╭╯ oo╰╮   ",
r"╭────┬────╮ ",
r"│=== │=== │ "), (
r"     |/     ",
r"   ╭─┴─╮    ",
r"  ╭╯- -╰╮   ",
r"╭────/────╮ ",
r"│===/  == │ "))),
"web": (2, 5, 1, ((
r"     |      ",
r"   ╭─┴─╮    ",
r"  ╭╯o o╰╮   ",
r"  │  ─  │   ",
r"  ╰┬───┬╯   "), (
r"    (|)     ",
r"   ╭─┴─╮    ",
r"  ╭╯o o╰╮   ",
r"  │  ─  │   ",
r"  ╰┬───┬╯   "), (
r"   ((|))    ",
r"   ╭─┴─╮    ",
r"  ╭╯o o╰╮   ",
r"  │  o  │   ",
r"  ╰┬───┬╯   "), (
r" ((  |  ))  ",
r"   ╭─┴─╮    ",
r"  ╭╯^ ^╰╮   ",
r"  │  o  │   ",
r"  ╰┬───┬╯   "))),
"delegate": (0, 5, 2, ((
r"  \|/       ",
r" ╭─┴─╮      ",
r"╭╯o o╰╮-(oo)",
r"│  o  │     ",
r"╰─────╯     "), (
r"  \|/   (oo)",
r" ╭─┴─╮ /    ",
r"╭╯o o╰╮-(--)",
r"│  o  │     ",
r"╰─────╯     "), (
r"  \|/   (oo)",
r" ╭─┴─╮ /    ",
r"╭╯ oo╰╮-(oo)",
r"│  ─  │ \   ",
r"╰─────╯ (oo)"), (
r"   |/   (--)",
r" ╭─┴─╮ /    ",
r"╭╯^ ^╰╮-(oo)",
r"│  ─  │ \   ",
r"╰─────╯ (oo)"))),
"wait": (0, 5, 3, ((
r"  \|        ",
r" ╭─┴─╮  ___ ",
r"╭╯ oo╰╮ \:/ ",
r"│  ─  │ / \ ",
r"╰─────╯ ▔▔▔ "), (
r"  \|/       ",
r" ╭─┴─╮  ___ ",
r"╭╯ oo╰╮ \./ ",
r"│  ─  │ /.\ ",
r"╰─────╯ ▔▔▔ "), (
r"   |/       ",
r" ╭─┴─╮  ___ ",
r"╭╯- -╰╮ \ / ",
r"│  ─  │ /:\ ",
r"╰─────╯ ▔▔▔ "))),
"done": (2, 5, 2, ((
r"    \*/     ",
r" \ ╭─┴─╮ /  ",
r"  ╰╯^ ^╰╯   ",
r"  │  v  │   ",
r"  ╰┬───┬╯   "), (
r" *  \*/  .  ",
r"   ╭─┴─╮    ",
r"  ╭╯^ ^╰╮ * ",
r"  │  v  │   ",
r"  ╰┬───┬╯   "), (
r" .  \*/   * ",
r" \ ╭─┴─╮ /  ",
r"* ╰╯^ ^╰╯ . ",
r"  │  v  │   ",
r"  ╰┬───┬╯   "))),
}

TINY = {
"needs":    (r"\(O!O)/ ", r"_(O!O)_ "),
"idle":     (r" (-,-)  ", r" (-,-)z ", r" (-,-) Z"),
"think":    (r" (o'o)  ", r" (o'o). ", r" (o'o).."),
"shell":    (r" (o'o)$ ", r" (o'o)$_"),
"write":    (r" (o'o)/ ", r" (o'o)_/"),
"read":     (r" (o'o)[]", r" (-'-)|]"),
"web":      (r" (o'o)) ", r" (o'o)))", r" (o'o) )"),
"delegate": (r" (o'o)> ", r" (o'o)>>", r" (o'o) >"),
"wait":     (r" (o'o):.", r" (-'-).:"),
"done":     (r'\(^"^)/ ', r' (^"^)* '),
}

ASCII = str.maketrans("╭╮╰╯─│┴┬├═▔°", "..''-|++|=-'")  # row.translate(ASCII), width unchanged
TINT_256 = (79, 117, 141, 176, 150, 75, 219, 187)   # no red, orange or yellow: reserved
ALERT_256, DONE_256, DIM_256 = 203, 114, 244
ACT_256 = {"shell":114,"write":180,"read":110,"web":81,"delegate":177,"wait":244,"think":250}


@functools.lru_cache(maxsize=4096)
def cw(c):
    if unicodedata.category(c) in ("Mn", "Me", "Cf"): return 0
    return 2 if unicodedata.east_asian_width(c) in "WF" else 1


def clean(s):
    return unicodedata.normalize("NFC", "".join(c if c.isprintable() else " " for c in s))


@functools.lru_cache(maxsize=4096)
def fit(s, w):
    """Exactly w cells; "~" marks a cut."""
    if w <= 0:
        return ""
    s = clean(s)
    if sum(map(cw, s)) <= w: return s + " " * (w - sum(map(cw, s)))
    out, n = "", 0
    for c in s:
        if n + cw(c) > w - 1: break
        out += c; n += cw(c)
    return out + "~" + " " * (w - n - 1)


@functools.lru_cache(maxsize=1024)
def wrapped(text, w):
    """The text in rows of at most w cells, broken at spaces where possible."""
    rows = []
    for line in text.expandtabs(4).splitlines():
        line = clean(line).rstrip()
        while (cut := cells_end(line, w)) < len(line):
            space = line.rfind(" ", 0, cut + 1)
            # Breaking inside the indentation would leave an empty row.
            if not line[:max(space, 0)].strip():
                space = cut
            rows.append(line[:space].rstrip())
            line = line[space:].lstrip()
        rows.append(line)
    return tuple(rows)


def cells_end(s, w):
    """How many characters of s fit in w cells."""
    n = 0
    for i, c in enumerate(s):
        n += cw(c)
        if n > w:
            return i
    return len(s)


def epoch(iso):
    try:
        return datetime.fromisoformat(iso).timestamp()
    except (TypeError, ValueError):
        return 0


def tool_name(name):
    return name.split("__")[-1]


def act_for(name):
    return "web" if name.startswith("mcp__") else ACTS.get(name, "think")


def summarize(name, inputs):
    if name == "AskUserQuestion":
        questions = inputs.get("questions") or [{}]
        return str(questions[0].get("question", ""))
    for key in ("command", "file_path", "notebook_path", "pattern", "url", "query",
                "description"):
        value = inputs.get(key)
        if not value:
            continue
        value = str(value)
        if key.endswith("_path"):
            return "/".join(value.split("/")[-2:])
        return urlsplit(value).netloc or value if key == "url" else value
    return ""


def asked_text(name, inputs):
    """What a question or a plan says in full; empty for any other tool."""
    if name == "ExitPlanMode":
        return str(inputs.get("plan") or "")
    if name != "AskUserQuestion":
        return ""
    lines = []
    for question in inputs.get("questions") or ():
        lines.append(str(question.get("question", "")))
        for i, option in enumerate(question.get("options") or (), 1):
            about = option.get("description")
            lines.append(f"  {i}. {option.get('label', '')}" + (f": {about}" if about else ""))
    return "\n".join(lines)


def prompt_text(content):
    if isinstance(content, str):
        return content
    return "\n".join(str(b.get("text", "")) for b in content if b.get("type") == "text")


def typed(text):
    """A prompt as it was typed, without the tags put around parts of it."""
    if text.startswith(SHELL_OUTPUT):
        return ""
    text = re.sub("</?pasted_content[^>]*>\n?", "", text)
    text = re.sub("<bash-input>(.*?)</bash-input>", r"! \1", text, flags=re.DOTALL)
    name, arguments = (re.search(f"<command-{part}>(.*?)</command-{part}>", text, re.DOTALL)
                       for part in ("name", "args"))
    if not (text.startswith(COMMAND) and name):
        return text.strip()
    return f"{name[1]} {arguments[1] if arguments else ''}".strip()


def replied(record, blocks):
    """What was typed or picked in reply to a question, a plan or a permission prompt."""
    outcome = record.get("toolUseResult")
    if isinstance(outcome, dict) and isinstance(outcome.get("answers"), dict):
        return "\n".join(map(str, outcome["answers"].values()))
    refusals = (str(b.get("content")) for b in blocks
                if b["type"] == "tool_result" and b.get("is_error"))
    return "\n".join(text.partition(REFUSED)[2].strip() for text in refusals
                     if text.startswith("The user doesn't want to proceed"))


@dataclass
class Call:
    id: str
    name: str
    summary: str
    ts: float
    started: bool = False

    @property
    def label(self):
        return f"{tool_name(self.name)} {self.summary}".strip()


class Transcript:
    """Follows one JSONL transcript, reading only what was appended."""

    def __init__(self, path, first=4 * 1024 * 1024, limit=8 * 1024 * 1024, side=False):
        self.path, self.first, self.limit, self.side = path, first, limit, side
        self.reset()

    def reset(self):
        self.pos = None
        self.calls, self.seen, self.history = {}, set(), deque(maxlen=2)
        self.log = deque(maxlen=LOG)
        self.turn_over, self.ts, self.text = False, 0, ""
        self.command = self.notified = self.interrupted = False

    def update(self):
        stat = self.path.stat()
        size = stat.st_size
        if self.pos is not None and size >= self.pos and stat.st_ino == self.inode:
            if size > self.pos:
                self.read(self.pos)
            return
        self.inode = stat.st_ino
        chunk = self.first
        while True:
            self.reset()
            self.read(max(0, size - chunk))
            if (self.log and (self.history or self.turn_over)
                    or chunk >= min(size, self.limit)):
                return
            chunk *= 2

    def read(self, start):
        with open(self.path, "rb") as f:
            f.seek(start)
            data = f.read()
        begin = data.find(b"\n") + 1 if start and self.pos is None else 0
        end = data.rfind(b"\n") + 1
        self.pos = start + end
        for line in data[begin:end].splitlines():
            try:
                self.feed(json.loads(line))
            except (ValueError, KeyError, TypeError, AttributeError, RecursionError):
                pass

    def say(self, who, text):
        if text.strip():
            self.log.append((who, text))

    def feed(self, record):
        kind = record.get("type")
        if kind == "call-started" and record.get("toolUseId") in self.calls:
            self.calls[record["toolUseId"]].started = True
        elif kind == "system" and record.get("subtype") == "turn_duration":
            self.turn_over, self.notified = True, False
            self.calls.clear()
        elif kind == "attachment" and bool(record.get("isSidechain")) == self.side:
            # A prompt typed while a turn is running.
            queued = record["attachment"]
            if (queued.get("type") == "queued_command"
                    and (queued.get("origin") or {}).get("kind") == "human"):
                self.say(YOU, typed(prompt_text(queued["prompt"])))
        elif kind in ("assistant", "user") and bool(record.get("isSidechain")) == self.side:
            content = record["message"]["content"]
            blocks = content if isinstance(content, list) else [{"type": "text", "text": content}]
            texts = [str(b.get("text", "")) for b in blocks]
            command, self.command = self.command, any(t.startswith(COMMAND) for t in texts)
            origin = (record.get("origin") or {}).get("kind")
            local = any(t.startswith(LOCAL_COMMAND) for t in texts)
            if kind == "user" and (record.get("isMeta") or local):
                # Peer messages and expanded commands are meta records that start a turn.
                if record.get("isMeta") and (origin == "peer" or command and not local):
                    self.turn_over, self.ts = False, epoch(record.get("timestamp"))
                return
            self.ts = epoch(record.get("timestamp"))
            # A notification after a turn may wait long for a reply.
            if origin == "task-notification" and self.turn_over:
                self.notified = True
                return
            self.turn_over = False
            self.interrupted = any(t.startswith("[Request interrupted") for t in texts)
            if kind == "assistant":
                self.feed_assistant(blocks)
            else:
                self.feed_user(blocks)
                by_hand = origin in (None, "human") and not self.interrupted
                if by_hand and not record.get("isCompactSummary"):
                    self.say(YOU, typed(prompt_text(content)))
                    self.say(YOU, replied(record, blocks))

    def feed_assistant(self, blocks):
        for block in blocks:
            if block["type"] == "text" and block["text"].strip():
                self.text = block["text"].strip().splitlines()[0]
                self.say(CLAUDE, block["text"].strip())
            elif block["type"] == "tool_use" and block["id"] not in self.seen:
                self.seen.add(block["id"])
                name, inputs = block["name"], block.get("input") or {}
                call = Call(block["id"], name, summarize(name, inputs), self.ts)
                self.calls[call.id] = call
                self.history.append(call)
                asked = asked_text(name, inputs)
                self.say(CLAUDE if asked else TOOL, asked or call.label)

    def feed_user(self, blocks):
        answered = [b["tool_use_id"] for b in blocks if b["type"] == "tool_result"]
        for call_id in answered:
            self.seen.add(call_id)
            self.calls.pop(call_id, None)
        # A new prompt means any call still open was abandoned.
        if not answered:
            self.calls.clear()


def decide(session, job, transcript, now, over_polls=0, subs=0):
    """Return (state, reason, since), or None for a dead job not worth showing."""
    job = job or {}
    if session is None:
        state, changed = job.get("state"), epoch(job.get("updatedAt"))
        if now - changed >= 86400:
            return None
        if state in ("failed", "blocked", "working"):
            return NEEDS, "process gone" if state == "working" else state, changed
        # Claude Code ends the process of a finished job after an hour of idling.
        return (IDLE, "", changed) if state == "done" else None
    status = session.get("status")
    since = (session.get("statusUpdatedAt") or session.get("startedAt") or now * 1000) / 1000
    calls = transcript.calls.values() if transcript else ()
    ask = next((c for c in calls if c.name in ("AskUserQuestion", "ExitPlanMode")), None)
    asked = "plan approval" if ask and ask.name == "ExitPlanMode" else "question"
    if status == "waiting":
        if ask:
            return NEEDS, asked, ask.ts
        return NEEDS, session.get("waitingFor") or "waiting", since
    if ask and status != "idle" and not (ask.name == "ExitPlanMode" and ask.started):
        return NEEDS, asked, ask.ts
    if job.get("state") == "failed" and status not in ("busy", "shell"):
        return NEEDS, "failed", since
    if job.get("state") == "blocked" and status == "idle":
        return NEEDS, "blocked", since
    active = max((c.ts for c in calls), default=0) or (transcript and transcript.ts) or since
    if status == "shell" or (status == "busy" and over_polls >= 2):
        return WAIT, "", active
    if status == "busy":
        return WORKING, "", active
    if status == "idle":
        if (job.get("inFlight") or {}).get("tasks") or subs:
            return WAIT, "", active
        return DONE if now - since < 30 else IDLE, "", since
    return WORKING, str(status or ""), active


@dataclass(frozen=True)
class Sub:
    name: str
    act: str
    label: str
    since: float
    mtime: float


def running_as(name, transcript, mtime):
    """A subagent doing what the latest open call of its transcript says."""
    calls = transcript.calls.values() if transcript else ()
    call = max(calls, key=lambda c: c.ts, default=None)
    if call:
        return Sub(name, act_for(call.name), call.label, call.ts, mtime)
    return Sub(name, "think", "thinking", transcript and transcript.ts or mtime, mtime)


@dataclass(frozen=True)
class Session:
    sid: str
    name: str
    cwd: str
    state: str
    act: str
    since: float
    reason: str = ""
    tool: str = ""
    summary: str = ""
    note: str = ""
    before: str = ""
    kind: str = ""
    subs: tuple = ()
    tint: int = 0
    pid: int = 0
    started: str = ""
    job: str = ""
    log: tuple = ()


@dataclass(frozen=True)
class Proc:
    pid: int
    role: str
    cpu: float
    rss: int
    age: float


@dataclass(frozen=True)
class Snapshot:
    now: float
    sessions: tuple = ()
    procs: tuple = ()


def describe(state, reason, info, job, transcript, subs):
    """The act and the texts that explain a state."""
    calls = list(transcript.calls.values()) if transcript else []
    text = transcript.text if transcript else ""
    act, tool, summary, note, shown = state, "", "", "", None
    if state == NEEDS:
        note = job.get("detail") or text
        if reason in ("failed", "blocked", "process gone"):
            summary = job.get("needs") or job.get("detail") or ""
        elif reason == "plan approval":
            summary = "approve the plan to continue"
        elif reason == "question":
            shown = next((c for c in calls if c.name == "AskUserQuestion"), None)
            summary = shown.summary if shown else ""
        elif calls:
            shown = max([c for c in calls if not c.started] or calls, key=lambda c: c.ts)
            tool, summary = tool_name(shown.name), shown.summary
    elif state == WORKING:
        if calls:
            shown = max(calls, key=lambda c: c.ts)
            act, tool, summary = act_for(shown.name), tool_name(shown.name), shown.summary
        else:
            act, tool = "think", reason or "thinking"
    elif state == WAIT:
        tool = "background"
        running = len(subs) or (job.get("inFlight") or {}).get("tasks")
        summary = f"{running} running" if running else "shell" * (info.get("status") == "shell")
    elif state == DONE:
        note = job.get("detail") or text
    if act == "delegate" and subs:
        summary = f"{len(subs)} running"
    history = transcript.history if transcript else ()
    before = next((c.label for c in reversed(history) if c is not shown), "")
    return {"act": act, "tool": tool, "summary": str(summary), "note": str(note),
            "before": before}


def role(title, argument):
    """What a Claude process does, from its title and its first argument."""
    return ("spare" if "bg-spare" in title
            else "terminal host" if "bg-pty-host" in title
            else "daemon" if argument == "daemon"
            else "viewer" if argument == "agents"
            else "claude")


class LinuxProcesses:
    """The processes of this machine, read from /proc."""

    def __init__(self, proc="/proc"):
        self.proc, self.cpu = Path(proc), {}

    def refresh(self):
        """Nothing to prepare: /proc is always current."""

    def stat(self, pid):
        """The fields of /proc/<pid>/stat from the third one on."""
        return Path(self.proc, str(pid), "stat").read_text().rpartition(")")[2].split()

    def started(self, pid):
        return self.stat(pid)[19]

    def parent(self, pid):
        return int(self.stat(pid)[1])

    def terminal(self, pid):
        with contextlib.suppress(OSError):
            name = os.readlink(self.proc / str(pid) / "fd" / "0")
            if name.startswith(("/dev/pts/", "/dev/tty")):
                return name.removeprefix("/dev/")
        return ""

    def terminate(self, pid, started):
        """Ask a process to exit, unless another one has its PID by now."""
        process = os.pidfd_open(pid)
        try:
            if self.started(pid) != started:
                raise ProcessLookupError(errno.ESRCH, os.strerror(errno.ESRCH))
            signal.pidfd_send_signal(process, signal.SIGTERM)
        finally:
            os.close(process)

    def scan(self, session_pids, now):
        hertz, page = os.sysconf("SC_CLK_TCK"), os.sysconf("SC_PAGE_SIZE")
        try:
            uptime = float((self.proc / "uptime").read_text().split()[0])
        except (OSError, ValueError):
            return ()
        found, cpu = [], {}
        for entry in os.listdir(self.proc):
            if not entry.isdigit():
                continue
            pid, folder = int(entry), os.path.join(self.proc, entry)
            try:
                # Reading only the short name first keeps the scan of all processes cheap.
                fd = os.open(os.path.join(folder, "comm"), os.O_RDONLY)
                try:
                    comm = os.read(fd, 64).strip()
                finally:
                    os.close(fd)
                if not (pid in session_pids or comm == b"claude" or comm[:1].isdigit()):
                    continue
                with open(os.path.join(folder, "cmdline"), "rb") as f:
                    argv = f.read().decode(errors="replace").split("\0") + [""]
                program = argv[0].split(" ")[0].rsplit("/", 1)[-1]
                if not (pid in session_pids or comm == b"claude" or program == "claude"
                        or "/claude/versions/" in argv[0]):
                    continue
                fields = self.stat(pid)
                ticks = int(fields[11]) + int(fields[12])
                age = uptime - int(fields[19]) / hertz
                other = os.stat(folder).st_uid != os.getuid() and self.proc == Path("/proc")
            except (OSError, ValueError, IndexError):
                continue
            last = self.cpu.get(pid)
            share = ((ticks - last[0]) / hertz / max(now - last[1], 0.1) if last
                     else ticks / hertz / max(age, 1))
            cpu[pid] = ticks, now
            name = "session" if pid in session_pids else role(argv[0], argv[1])
            found.append(Proc(pid, name + " (other user)" * other, 100 * share,
                              int(fields[21]) * page, age))
        self.cpu = cpu
        return tuple(sorted(found, key=lambda p: p.pid))


class MacProcesses:
    """The processes of this machine, read with ps."""
    COLUMNS = "pid=,ppid=,uid=,rss=,%cpu=,tty=,etime=,lstart=,command="

    def __init__(self):
        self.table = {}

    def refresh(self):
        # Start times are stored in UTC and in English, whatever the user has set.
        env = {**os.environ, "LC_ALL": "C", "TZ": "UTC"}
        try:
            listing = subprocess.run(["/bin/ps", "-axwwo", self.COLUMNS], check=True, timeout=10,
                                     capture_output=True, text=True, errors="replace", env=env)
        except subprocess.SubprocessError as error:
            raise OSError(errno.EIO, "ps failed") from error
        table = {}
        for line in listing.stdout.splitlines():
            fields = line.split(None, 12)
            if len(fields) > 11:
                table[int(fields[0])] = (*fields[2:7], " ".join(fields[7:12]),
                                         "".join(fields[12:]), int(fields[1]))
        self.table = table

    def row(self, pid):
        if pid not in self.table:
            raise ProcessLookupError(errno.ESRCH, os.strerror(errno.ESRCH))
        return self.table[pid]

    def started(self, pid):
        return self.row(pid)[5]

    def parent(self, pid):
        return self.row(pid)[7]

    def terminal(self, pid):
        with contextlib.suppress(OSError):
            return self.row(pid)[3].strip("?")
        return ""

    def terminate(self, pid, started):
        """Ask a process to exit, unless another one has its PID by now."""
        self.refresh()
        if self.started(pid) != started:
            raise ProcessLookupError(errno.ESRCH, os.strerror(errno.ESRCH))
        os.kill(pid, signal.SIGTERM)

    def scan(self, session_pids, now):
        found = []
        for pid, (uid, rss, cpu, _, age, _, command, _) in sorted(self.table.items()):
            words = command.split() + ["", ""]
            if not (pid in session_pids or words[0].rsplit("/", 1)[-1] == "claude"
                    or "/claude/versions/" in words[0]):
                continue
            name = "session" if pid in session_pids else role(" ".join(words[:2]), words[1])
            found.append(Proc(pid, name + " (other user)" * (int(uid) != os.getuid()),
                              float(cpu), int(rss) * 1024, elapsed(age)))
        return tuple(found)


def elapsed(text):
    """Seconds in a duration written as [[days-]hours:]minutes:seconds."""
    days, _, clock = text.rpartition("-")
    seconds = 0
    for part in clock.split(":"):
        seconds = 60 * seconds + int(part)
    return 86400 * int(days or 0) + seconds


def start_of(info):
    """The recorded start time of a session, with the padding of ps removed."""
    return " ".join(str(info["procStart"]).split())


def processes():
    return MacProcesses() if sys.platform == "darwin" else LinuxProcesses()


class Collector:
    def __init__(self, base, system=None):
        self.base, self.system = Path(base), system or processes()
        self.files, self.journals, self.transcripts = {}, {}, {}
        self.finished, self.tints, self.over_polls = {}, {}, {}
        self.procs, self.scanned, self.folders = (), 0, {}
        self.ends = None, {}

    def load(self, path):
        """A JSON object from a file; the last good one while it is half written."""
        try:
            stat = path.stat()
        except OSError:
            return None
        key, old = (stat.st_mtime_ns, stat.st_size), self.files.get(path)
        if old and old[0] == key:
            return old[1]
        try:
            value = json.loads(path.read_bytes())
        except (OSError, ValueError, RecursionError):
            value = None
        if not isinstance(value, dict):
            return old and old[1]
        self.files[path] = key, value
        return value

    def stopped(self, job_id):
        """Whether the daemon says a job was stopped rather than left to finish."""
        path = self.base / "daemon.log"
        try:
            stat = path.stat()
            key = stat.st_mtime_ns, stat.st_size
            if self.ends[0] != key:
                settled = re.findall(rb"bg settled (\S+) \((\w+)\)", path.read_bytes())
                self.ends = key, dict(settled)
        except OSError:
            return False
        return self.ends[1].get(job_id.encode()) == b"killed"

    def alive(self, info):
        try:
            return self.system.started(info["pid"]) == start_of(info)
        except (OSError, KeyError, IndexError, TypeError):
            return False

    def poll(self, now=None):
        now = now or time.time()
        self.system.refresh()
        found, pids, job_ids, sids = [], set(), set(), set()
        loaded = map(self.load, self.base.glob("sessions/*.json"))
        infos = [info for info in loaded if info and self.alive(info)]
        # A headless or Agent SDK run belongs to the session that started it, if listed.
        hosts = {info.get("pid") for info in infos
                 if not str(info.get("entrypoint")).startswith("sdk-")}
        runs, listed = {}, []
        for info in infos:
            with contextlib.suppress(OSError, KeyError, TypeError, ValueError, AttributeError):
                pids.add(info["pid"])
                sids.add(info.get("sessionId"))
                job_ids.add(info.get("jobId"))
                host = None if info["pid"] in hosts else self.host(info["pid"], hosts)
                if host:
                    runs.setdefault(host, []).extend(self.headless(info, now))
                else:
                    listed.append(info)
        for info in listed:
            with contextlib.suppress(OSError, KeyError, TypeError, ValueError, AttributeError):
                found.append(self.session(info, now, runs.get(info["pid"], ())))
        for path in self.base.glob("jobs/*/state.json"):
            job = self.load(path)
            with contextlib.suppress(TypeError, ValueError, AttributeError):
                if not job or path.parent.name in job_ids or job.get("sessionId") in sids:
                    continue
                verdict = decide(None, job, None, now)
                # Stopping a finished job leaves its state as it was.
                if verdict and not (job.get("state") == "done" and self.stopped(path.parent.name)):
                    found.append(self.dead_job(path.parent.name, job, *verdict))
        return Snapshot(now, tuple(found), self.processes(pids, now))

    def dead_job(self, job_id, job, state, reason, since):
        sid = str(job.get("sessionId") or job_id)
        transcript = self.transcript(sid)
        return Session(sid, str(job.get("name") or job_id), str(job.get("cwd") or ""), state,
                       since=since, reason=reason, kind="bg", tint=self.tint(sid), job=job_id,
                       log=tuple(transcript.log) if transcript else (),
                       **describe(state, reason, {}, job, None, ()))

    def host(self, pid, hosts):
        """The nearest of the host processes above a process, or None."""
        seen = set()
        while pid not in seen:
            seen.add(pid)
            try:
                pid = self.system.parent(pid)
            except (OSError, ValueError, IndexError):
                break
            if pid in hosts:
                return pid
        return None

    def headless(self, info, now):
        """A headless run as a subagent, followed by its own subagents."""
        transcript, subs = self.transcript(info["sessionId"]), ()
        started = info.get("startedAt", 0) / 1000
        if transcript:
            subs = self.subagents(transcript.path.with_suffix(""), started, now)
        run = running_as(str(info.get("name") or info["sessionId"][:8]), transcript,
                         transcript.path.stat().st_mtime if transcript else started)
        return (run, *subs)

    def session(self, info, now, runs=()):
        sid = info["sessionId"]
        job_id = info.get("jobId")
        job = (job_id and self.load(self.base / "jobs" / job_id / "state.json")) or {}
        transcript, subs = self.transcript(sid), ()
        if transcript:
            subs = self.subagents(transcript.path.with_suffix(""),
                                  info.get("startedAt", 0) / 1000, now)
        subs = tuple(sorted((*subs, *runs), key=lambda a: a.name))
        over = (info.get("status") == "busy" and transcript and transcript.turn_over
                and (not transcript.notified or subs or (job.get("inFlight") or {}).get("tasks")))
        self.over_polls[sid] = self.over_polls.get(sid, 0) + 1 if over else 0
        state, reason, since = decide(info, job, transcript, now, self.over_polls[sid], len(subs))
        return Session(sid, str(info.get("name") or job.get("name") or sid[:8]),
                       str(info.get("cwd") or ""), state, since=since, reason=reason,
                       kind=str(info.get("kind") or ""), subs=subs, tint=self.tint(sid),
                       pid=info["pid"], started=start_of(info), job=str(job_id or ""),
                       log=tuple(transcript.log) if transcript else (),
                       **describe(state, reason, info, job, transcript, subs))

    def tint(self, sid):
        if sid not in self.tints:
            start = zlib.crc32(sid.encode()) % len(TINT_256)
            order = [(start + i) % len(TINT_256) for i in range(len(TINT_256))]
            taken = set(self.tints.values())
            self.tints[sid] = next((t for t in order if t not in taken), start)
        return self.tints[sid]

    def transcript(self, sid):
        if sid not in self.transcripts:
            path = next(self.base.glob(f"projects/*/{sid}.jsonl"), None)
            if not path:
                return None
            self.transcripts[sid] = Transcript(path)
        try:
            self.transcripts[sid].update()
        except OSError:
            # Moved or deleted; look for it again on the next poll.
            del self.transcripts[sid]
            return None
        return self.transcripts[sid]

    def journal(self, path):
        """Finished agent ids and agent labels of a workflow journal."""
        try:
            size = path.stat().st_size
        except OSError:
            return set(), {}
        if self.journals.get(path, (None,))[0] != size:
            done, labels = set(), {}
            for line in path.read_bytes().splitlines():
                try:
                    record = json.loads(line)
                    if record["type"] == "result":
                        done.add(record["agentId"])
                    elif record["type"] == "started":
                        labels[record["agentId"]] = record.get("label")
                except (ValueError, KeyError, TypeError, RecursionError):
                    pass
            self.journals[path] = size, done, labels
        return self.journals[path][1:]

    def agent_files(self, folder):
        """Agent transcripts below a folder; only changed folders are listed again."""
        try:
            mtime = os.stat(folder).st_mtime_ns
            listed = self.folders.get(folder)
            if not listed or listed[0] != mtime:
                with os.scandir(folder) as entries:
                    found = list(entries)
                files = [e.path for e in found
                         if e.name.startswith("agent-") and e.name.endswith(".jsonl")]
                listed = self.folders[folder] = mtime, files, [e.path for e in found if e.is_dir()]
        except OSError:
            return
        yield from listed[1]
        for inner in listed[2]:
            yield from self.agent_files(inner)

    def subagents(self, folder, started, now):
        running = []
        for file in self.agent_files(os.path.join(folder, "subagents")):
            try:
                stat = os.stat(file)
                mtime, key = stat.st_mtime, (stat.st_mtime_ns, stat.st_size)
                if mtime < started or self.finished.get(file) == key:
                    continue
                path = Path(file)
                agent_id = path.stem.removeprefix("agent-")
                described = path.with_suffix(".meta.json")
                meta = self.load(described) or {}
                done, labels = self.journal(path.parent / "journal.jsonl")
                ended = meta.get("finished") or meta.get("stoppedByUser")
                # The last lines may land just after the flag; much later ones mean a resume.
                if agent_id in done or ended and mtime - os.stat(described).st_mtime < 5:
                    self.finished[file] = key
                    continue
                if path not in self.transcripts:
                    self.transcripts[path] = Transcript(path, 65536, side=True)
                tail = self.transcripts[path]
                tail.update()
            except OSError:
                continue
            if tail.interrupted or now - mtime > RECENT and not tail.calls:
                continue
            name = meta.get("description") or labels.get(agent_id) or meta.get("agentType")
            running.append(running_as(str(name or agent_id), tail, mtime))
        return tuple(sorted(running, key=lambda a: a.name))

    def processes(self, session_pids, now):
        # Reading every process costs far more than the rest of a poll.
        if now - self.scanned < SCAN_EVERY:
            return self.procs
        self.scanned = now
        self.procs = self.system.scan(session_pids, now)
        return self.procs


def width(text):
    return sum(map(cw, text))


def duration(seconds):
    minutes, seconds = divmod(max(0, int(seconds)), 60)
    hours, minutes = divmod(minutes, 60)
    days, hours = divmod(hours, 24)
    if days:
        return f"{days}d{hours}h"
    return f"{hours}h{minutes:02d}m" if hours else f"{minutes}m{seconds:02d}s"


def frame(frames, step, key, tick):
    """The current frame; the key keeps neighbours from moving in lockstep."""
    if tick is None:
        return frames[0]
    return frames[(tick + zlib.crc32(key.encode())) // step % len(frames)]


def tiny(act, key, tick):
    return frame(TINY[act], SPRITES[act][2], key, tick)


def accent(act):
    return {NEEDS: "alert", DONE: "done", IDLE: "dim"}.get(act, act)


def span(x, w, text, style=""):
    return x, fit(text, w), style


LEADS = {YOU: "you: ", CLAUDE: "", TOOL: "+ "}
SAID = {YOU: "bold", CLAUDE: "", TOOL: "dim"}


def sprite(s, tick):
    body_x, prop_row, step, frames = SPRITES[s.act]
    rows = []
    for i, row in enumerate(frame(frames, step, s.sid, tick)):
        if 0 < i < prop_row:
            end = body_x + 7
            rows.append([(0, row[:body_x], accent(s.act)),
                         (body_x, row[body_x:end], f"tint{s.tint}"),
                         (end, row[end:], accent(s.act))])
        else:
            rows.append([(0, row, accent(s.act))])
    return rows


def group_of(s):
    return 0 if s.state == NEEDS else 1 if s.state in (DONE, IDLE) else 2


def tag(s):
    return f"[ {'PERMISSION' if s.reason == 'permission prompt' else s.reason.upper()} ]"


def headline(s):
    if s.state == NEEDS:
        return f"{s.tool}: {s.summary}" if s.tool else s.summary
    if s.state == DONE and s.note:
        return f"finished: {s.note}"
    if s.state in (DONE, IDLE):
        return f"last: {s.before}" if s.before else ""
    return f"{s.tool} {s.summary}"


def big_card(s, w, screen, now, tick):
    elapsed = duration(now - s.since)
    text_w = w - 14
    right = f"waiting {elapsed}" if s.state == NEEDS else elapsed
    if len(right) + 8 > text_w:
        right = elapsed
    rows = [[span(14, text_w - len(right) - 1, s.name, f"name{s.tint}"),
             (w - len(right), right, accent(s.act))]]

    def add(text, style=""):
        rows.append([span(14, text_w, text, style)])

    if screen >= 60:
        add(s.cwd.replace(os.path.expanduser("~"), "~", 1), "dim")
    if s.state == NEEDS:
        label = tag(s)
        rows.append([span(14, min(len(label), text_w), label, "tag"),
                     span(15 + len(label), text_w - len(label) - 1, headline(s))])
        add(s.note)
        add(f"before that: {s.before}" if s.before else "", "dim")
    elif s.state in (DONE, IDLE):
        add(headline(s))
        add("your turn", "dim")
    else:
        add(s.tool)
        add(s.summary)
        add("bg job" if s.kind == "bg" else "", "dim")
    if screen < 45:
        del rows[1:]
    return [[(1 + x, text, style) for x, text, style in art] + (rows[i] if i < len(rows) else [])
            for i, art in enumerate(sprite(s, tick))]


def one_row(s, w, screen, now, tick):
    elapsed = duration(now - s.since)
    right = w - len(elapsed)
    style = "alert" if s.state == NEEDS else f"tint{s.tint}"
    line = [(2, tiny(s.act, s.sid, tick), style),
            span(11, min(16, right - 12) if screen >= 45 else right - 12, s.name, f"name{s.tint}"),
            (right, elapsed, "dim")]
    x = 28
    if screen >= 60:
        line.append(span(x, 12, Path(s.cwd).name, "dim"))
        x += 13
    if screen >= 45:
        if s.state == NEEDS:
            label = tag(s)
            line.append(span(x, min(len(label), right - x - 1), label, "tag"))
            x += len(label) + 1
        line.append(span(x, right - x - 1, headline(s)))
    return line


def sub_row(sub, tint, x, w, now, tick, suffix, owner):
    elapsed = duration(now - sub.since)
    room = w - x - 10 - len(elapsed)
    parent = f"[{owner}] " if owner else ""
    text = fit(f"+ {parent}{sub.name}: {sub.label}", room - len(suffix)).rstrip() + suffix
    return [(x, tiny(sub.act, sub.name, tick), f"tint{tint}"),
            span(x + 9, room, text), (w - len(elapsed), elapsed, "dim")]


def entry_rows(entry, w):
    """The rows of an entry, each with about how many characters precede it."""
    who, text = entry
    text = LEADS[who] + text
    start = 0
    for row in (fit(text, w),) if who == TOOL else wrapped(text, w):
        yield entry, start, row
        start += len(row) + 1


class Reader:
    """The text of the expanded session, following its end until scrolled up."""

    def __init__(self):
        self.top, self.pages = None, 0

    def lines(self, s, w, room):
        """The panel, at most `room` rows high."""
        text_w, bar = w - 4, f"tint{s.tint}"
        rows = [row for entry in s.log for row in entry_rows(entry, text_w)]
        shown = max(1, min(len(rows), room - 1))
        last = max(0, len(rows) - shown)
        top = last
        if self.top:
            # Entries come and go at both ends and rows change with the width.
            entry, start = self.top
            top = max((n for n, (e, i, _) in enumerate(rows) if e is entry and i <= start),
                      default=0)
        top = max(0, min(top + self.pages * max(1, shown - 1), last))
        self.top, self.pages = rows[top][:2] if top < last else None, 0
        lines = [([(2, "│", bar), span(4, text_w, text, SAID[entry[0]])], ())
                 for entry, _, text in rows[top:top + shown]]
        if not rows:
            lines = [([(2, "│", bar), span(4, text_w, "nothing said yet", "dim")], ())]
        below = f"   {last - top} more rows below" if top < last else ""
        hint = f"PgUp/PgDn scroll{below}" if last else ""
        return lines + [([(2, "╰", bar), span(4, text_w, hint, "dim")], ())]


def block(title, sessions, big, cols, chosen, w, screen, now, tick, selected, panel):
    """A section as (line, sessions starting on it), the first `big` ones as cards.

    The panel follows the row of the selected session.
    """
    style = "alert" if title == "NEEDS YOU" else "dim"
    lines = [([span(0, w, f"── {title} ".ljust(w, "─"), style)], ())]

    def subs(s, owner=""):
        return [(sub_row(a, s.tint, 2, w, now, tick, chosen[s.sid, a], owner), ())
                for a in s.subs if (s.sid, a) in chosen]

    col_w = w // cols
    for i in range(0, big, cols):
        group = sessions[i:min(i + cols, big)]
        cards = [big_card(s, col_w - 1, screen, now, tick) for s in group]
        lines += [([], ())] if i else []
        for r in range(CARD_ROWS):
            line = [(n * col_w + x, text, style) for n, card in enumerate(cards)
                    for x, text, style in card[r]]
            lines.append((line, () if r else group))
        lines += panel if any(s.sid == selected for s in group) else ()
        # Rows below several cards name their parent.
        for s in group:
            lines += subs(s, s.name if len(group) > 1 else "")
    for s in sessions[big:]:
        lines.append((one_row(s, w, screen, now, tick), (s,)))
        lines += panel if s.sid == selected else ()
        lines += subs(s)
    return lines


def session_lines(sessions, w, screen, avail, now, tick, selected=None, panel=()):
    """Pinned and scrolling lines at the roomiest level that fits `avail` rows."""
    avail = None if avail is None else avail - len(panel)
    needs, idle, working = ([s for s in sessions if group_of(s) == g] for g in range(3))
    needs.sort(key=lambda s: s.since)
    idle.sort(key=lambda s: s.since)
    working.sort(key=lambda s: s.name)

    def plan(level):
        """(title, sessions, how many as cards, cards across) of each filled section."""
        sections = (
            ("NEEDS YOU", needs, len(needs) if level < 3 else int(level == 3), 1),
            ("IDLE", idle, len(idle) if level < 2 else 0, max(1, screen // 40)),
            ("WORKING", working, len(working) if level < 1 else 0, max(1, screen // 33)))
        return [(title, group, min(big, len(group)), cols)
                for title, group, big, cols in sections if group]

    def rows(level):
        # A blank line separates the rows of cards of a section.
        return sum(1 + (CARD_ROWS + 1) * -(-big // cols) - (big > 0) + len(group) - big
                   for _, group, big, cols in plan(level))

    level = next((i for i in range(4) if avail is None or rows(i) <= avail), 4)
    subs = sorted(((s.sid, a) for s in sessions for a in s.subs),
                  key=lambda key: key[1].mtime, reverse=True)
    spare = len(subs) if avail is None else max(0, avail - rows(level))
    chosen = dict.fromkeys(subs[:spare], "")
    if chosen and len(chosen) < len(subs):
        last = [(s.sid, a) for _, group, _, _ in plan(level) for s in group for a in s.subs
                if (s.sid, a) in chosen][-1]
        chosen[last] = f"  (+{len(subs) - spare} more subagents)"
    pinned, rest = [], []
    for title, group, big, cols in plan(level):
        lines = pinned if title == "NEEDS YOU" else rest
        lines += block(title, group, big, cols, chosen, w, screen, now, tick, selected, panel)
    return pinned, rest


def process_lines(procs, w):
    role = min(28, max(13, w - 35))
    table = [("PID".rjust(7) + "  " + fit("ROLE", role), "   CPU", "    MEMORY", "   UPTIME")]
    table += [(f"{p.pid:>7}  {fit(p.role, role)}", f"{p.cpu:5.1f}%",
               f"  {p.rss / 2**20:5.0f} MB", f"  {duration(p.age):>7}") for p in procs]
    # The rightmost columns go first when the screen is too narrow.
    keep = max(n for n in range(1, 5) if n == 1 or width("".join(table[0][:n])) <= w - 1)
    head, *rows = ["".join(row[:keep]) for row in table]
    return ([([span(1, w - 1, head, "bold")], ())],
            [([span(1, w - 1, row)], ()) for row in rows])


def empty_lines(w, avail, tick):
    _, _, step, frames = SPRITES[IDLE]
    art = frame(frames, step, "", tick) if avail is None or avail > len(frames[0]) else ()
    lines = [([(2, row, "dim")], ()) for row in art]
    return [], lines + [([span(2, w - 2, "no Claude sessions running")], ())]


def marked(line, starts, selected):
    """The line with the name of the selected session highlighted."""
    names = [part for part in line if part[2].startswith("name")]
    for name, s in zip(names, starts):
        if s.sid == selected:
            x, text, style = name
            return [part for part in line if part is not name] + [
                (x - 1, ">", "bold"), (x, text, style.replace("name", "pick"))]
    return line


def move(grid, selected, key):
    """The session an arrow key leads to; the first one when the selected is gone."""
    order = [s.sid for row in grid for s in row]
    if selected not in order:
        return order[0] if order else selected
    if key in (curses.KEY_LEFT, curses.KEY_RIGHT):
        i = order.index(selected) + (1 if key == curses.KEY_RIGHT else -1)
        return order[max(0, min(i, len(order) - 1))]
    y, x = next((y, x) for y, row in enumerate(grid) for x, s in enumerate(row)
                if s.sid == selected)
    row = grid[max(0, min(y + (1 if key == curses.KEY_DOWN else -1), len(grid) - 1))]
    return row[min(x, len(row) - 1)].sid


def next_needing(sessions, selected):
    """The session that needs you after the selected one, the longest wait first."""
    order = [s.sid for s in sorted(sessions, key=lambda s: s.since) if group_of(s) == 0]
    if selected in order:
        return order[(order.index(selected) + 1) % len(order)]
    return order[0] if order else None


def scrolled(pinned, rest, avail, scroll, w, selected=None, panel=()):
    """Cut the lines to `avail` rows; the last one tells what is hidden below."""
    # A single scrolling row would only ever hold the "more" line, and a panel
    # needs its session above it as well.
    below = any(line is part for line in rest for part in panel[:1])
    if len(pinned) >= avail - 1 - (len(panel) + 1) * below:
        pinned, rest = [], pinned + rest
    room = avail - len(pinned)
    last = max(0, len(rest) - room)
    at = next((i for i, (_, starts) in enumerate(rest)
               if any(s.sid == selected for s in starts)), None)
    if at is not None:
        end = next((i for i, line in enumerate(rest) if panel and line is panel[-1]), at)
        # One row above for a section title, one below for the "more" line.
        scroll = max(min(scroll, at - 1), min(end - room + 2, at))
    scroll = max(0, min(scroll, last))
    shown = rest[scroll:scroll + room]
    if scroll < last:
        hidden = rest[scroll + room - 1:]
        below = [s for _, starts in hidden for s in starts]
        counts = [(sum(group_of(s) == g for s in below), name)
                  for g, name in enumerate(("need you", "idle", "working"))]
        more = (f"+{len(below)} more: " + ", ".join(f"{n} {name}" for n, name in counts if n)
                if below else f"+{len(hidden)} more rows")
        shown[-1] = [span(1, w - 1, more, "dim")], ()
    return pinned + shown, scroll


def layout(snapshot, screen, height=None, tick=None, scroll=0, procs=False, bell=False,
           selected=None, message="", reader=None):
    """Draw commands (y, x, text, style), the scroll position used and the rows of sessions.

    Without a height everything is listed, with no footer.
    """
    w = screen - 1
    needs, idle, working = (sum(group_of(s) == g for s in snapshot.sessions) for g in range(3))
    if screen < 30 or (height is not None and height < 6):
        counts = f"{needs} need you  {idle} idle  {working} working"
        if width(counts) > w:
            counts = " ".join(counts.split())
        return [(0, 0, fit(counts, w).rstrip(), "bold")], 0, []
    avail = None if height is None else height - 2
    counts = f"{needs} need{'s' * (needs == 1)} you   {idle} idle   {working} working"
    title = f" claude-monitor   {counts}"
    if width(title) > w - 9:
        title = " " + " ".join(counts.split())
    clock = time.strftime("%H:%M:%S", time.localtime(snapshot.now))
    header = [span(0, w - 9, title, "bold"), (w - 8, clock, "dim")]
    panel = ()
    expanded = next((s for s in snapshot.sessions if s.sid == selected), None)
    if reader and expanded and avail and not procs:
        panel = reader.lines(expanded, w, avail // 2)
    if procs:
        pinned, rest = process_lines(snapshot.procs, w)
    elif snapshot.sessions:
        pinned, rest = session_lines(snapshot.sessions, w, screen, avail, snapshot.now, tick,
                                     selected, panel)
    else:
        pinned, rest = empty_lines(w, avail, tick)
    lines = pinned + rest
    grid = [starts for _, starts in lines if starts]
    if avail is not None:
        lines, scroll = scrolled(pinned, rest, avail, scroll, w, selected, panel)
    rows = [header] + [marked(*line, selected) for line in lines]
    placed = [(y, *part) for y, row in enumerate(rows) for part in row]
    if message and height is not None:
        placed.append((height - 1, 0, fit(f" {message}", w), "bold"))
    elif height is not None:
        others = [p.role for p in snapshot.procs if not p.role.startswith("session")]
        daemon = any(role.startswith("daemon") for role in others)
        helpers = len(others) - daemon
        extra = ["daemon"] * daemon + [f"{helpers} helpers"] * bool(helpers)
        keys = "j/k scroll" if procs else (
            f"enter {'close' if reader else 'expand'}  o open  x kill")
        footer = f" q quit  {keys}  a animation  p processes  b bell" + " on" * bell
        # The only chance to tell the way back: an open session hides the monitor.
        back = next((hint for hint in (" (Ctrl+Z back)", " ^Z back")
                     if width(footer + hint) <= w), "")
        footer = footer.replace("o open", "o open" + back)
        jump = "  tab next in need"
        if needs and width(footer + jump) <= w:
            footer = footer.replace("x kill", "x kill" + jump)
        if width(footer) > w:
            footer = f" q {'j/k' if procs else 'enter o x'} a p b" + "  bell on" * bell
        helping = "   + " + ", ".join(extra) if extra else ""
        if width(footer + helping) <= w:
            footer += helping
        placed.append((height - 1, 0, fit(footer, w), "dim"))
    return [(y, x, text if x + width(text) <= w else fit(text, w - x), style)
            for y, x, text, style in placed if text and x < w], scroll, grid


def render_text(commands):
    rows = {}
    for y, x, text, _ in sorted(commands, key=lambda c: c[:2]):
        row = rows.get(y, "")
        rows[y] = row + " " * (x - width(row)) + text
    return "\n".join(rows.get(y, "").rstrip() for y in range(max(rows, default=-1) + 1))


def demo_snapshot(start, now):
    """Invented sessions that show every act."""
    def one(name, folder, state, act, age, **texts):
        return Session(name, name, os.path.expanduser(f"~/{folder}"), state, act, start - age,
                       tint=len(sessions) % len(TINT_256), **texts)

    subs = tuple(Sub(name, act, label, start - age, start - age % 7) for name, act, label, age in (
        ("check auth routes", "read", "Grep requireAuth", 72),
        ("run the test suite", "shell", "Bash pytest -q", 40),
        ("review rate limits", "think", "thinking", 9)))
    sessions = []
    for args, texts in (
        (("webshop-api", "kod/webshop", NEEDS, "needs", 724),
         dict(reason="permission prompt", tool="Bash", summary="npm run migrate",
              note="Migration ready, waiting for approval to run it",
              before="Edit db/schema.ts",
              log=((YOU, "Add a customer number to every order"),
                   (TOOL, "Read db/schema.ts"), (TOOL, "Edit db/schema.ts"),
                   (CLAUDE, "The migration is ready. It adds customer_no to orders and fills "
                            "it in from the customers table.\n\nMay I run it?"),
                   (TOOL, "Bash npm run migrate")))),
        (("翻訳ツール", "src/translator", NEEDS, "needs", 98),
         dict(reason="question", summary="Which glossary should win on conflicts?",
              note="Two glossaries disagree on 14 terms", before="Read docs/glossary.md")),
        (("fakturaläsare", "work/invoices", DONE, "done", 21),
         dict(note="All 42 tests pass", before="Bash pytest -q",
              log=((YOU, "Fix the failing import of scanned invoices"),
                   (TOOL, "Bash pytest -q"), (CLAUDE, "All 42 tests pass.")))),
        (("blog-theme", "sites/blog", IDLE, "idle", 7800), dict(before="Edit header.css")),
        (("game-server", "dev/game", WORKING, "shell", 48),
         dict(tool="Bash", summary="cargo test --all", kind="bg")),
        (("docs-rewrite", "dev/docs", WORKING, "write", 6),
         dict(tool="Edit", summary="guide/install.md")),
        (("api-audit", "work/api", WORKING, "delegate", 391),
         dict(tool="Agent", summary="3 running", subs=subs, kind="bg")),
        (("search-index", "dev/search", WORKING, "read", 4),
         dict(tool="Read", summary="src/tokenize.py")),
        (("changelog", "dev/release", WORKING, "web", 3),
         dict(tool="WebFetch", summary="example.org")),
        (("data-cleanup", "work/etl", WORKING, "think", 15), dict(tool="thinking")),
        (("nightly-build", "dev/ci", WAIT, "wait", 254),
         dict(tool="background", summary="1 running")),
    ):
        sessions.append(one(*args, **texts))
    procs = tuple(Proc(pid, role, cpu, mb << 20, age) for pid, role, cpu, mb, age in (
        (1201, "daemon", 0.1, 61, 86500), (1207, "terminal host", 0.0, 24, 900),
        (1310, "session", 7.4, 412, 5200), (1415, "spare", 0.0, 96, 40)))
    return Snapshot(now, tuple(sessions), procs)


def base_styles():
    """Curses attributes for the style names, colored where the terminal can."""
    plain = {"": 0, "bold": curses.A_BOLD, "dim": curses.A_DIM, "done": curses.A_BOLD,
             "alert": curses.A_BOLD, "tag": curses.A_REVERSE | curses.A_BOLD}
    for i in range(len(TINT_256)):
        plain[f"tint{i}"] = 0
        plain[f"name{i}"] = curses.A_BOLD
        plain[f"pick{i}"] = curses.A_BOLD | curses.A_REVERSE
    if not curses.has_colors():
        return plain
    curses.start_color()
    # Also needed without colors: pair 0 is otherwise white on black.
    curses.use_default_colors()
    if "NO_COLOR" in os.environ:
        return plain
    pairs = {}

    def pair(color):
        if color not in pairs:
            pairs[color] = len(pairs) + 1
            curses.init_pair(pairs[color], color, -1)
        return curses.color_pair(pairs[color])

    if curses.COLORS >= 256:
        tints = [pair(color) for color in TINT_256]
        plain["dim"], done, alert = pair(DIM_256), pair(DONE_256), pair(ALERT_256)
        plain.update({act: pair(color) for act, color in ACT_256.items()})
    else:
        basic = [pair(color) for color in (curses.COLOR_CYAN, curses.COLOR_GREEN,
                                           curses.COLOR_MAGENTA, curses.COLOR_WHITE)]
        tints = basic + [color | curses.A_BOLD for color in basic]
        done, alert = pair(curses.COLOR_GREEN), pair(curses.COLOR_RED)
    for i, tint in enumerate(tints):
        plain[f"tint{i}"], plain[f"name{i}"] = tint, tint | curses.A_BOLD
        plain[f"pick{i}"] = tint | curses.A_BOLD | curses.A_REVERSE
    plain.update(done=done, alert=alert | curses.A_BOLD,
                 tag=alert | curses.A_REVERSE | curses.A_BOLD)
    return plain


def printable(text, ascii_art, utf8):
    if ascii_art or not utf8:
        text = text.translate(ASCII)
    # One "?" per cell keeps the columns in place.
    return text if utf8 else "".join(c if c.isascii() else "?" * cw(c) for c in text)


class Title:
    """The title of the terminal; the one it had comes back on release."""

    def __init__(self, out=None, term=None):
        self.out = out or sys.stdout
        # The Linux console prints what it does not know.
        self.usable = self.out.isatty() and (term or os.environ.get("TERM")) not in ("linux", "dumb")
        self.saved, self.shown = False, None

    def write(self, sequence):
        # The terminal may be gone by the end.
        with contextlib.suppress(OSError):
            self.out.write(sequence)
            self.out.flush()

    def show(self, text):
        if self.usable and text != self.shown:
            self.write(("" if self.saved else "\x1b[22;2t") + f"\x1b]2;{text}\x07")
            self.saved, self.shown = True, text

    def aside(self):
        """Show the old title for now, and keep it saved."""
        if self.saved:
            self.write("\x1b[23;2t\x1b[22;2t")
            self.shown = None

    def release(self):
        if self.saved:
            self.write("\x1b[23;2t")
            self.saved, self.shown = False, None


def window_title(snapshot):
    needs = sum(group_of(s) == 0 for s in snapshot.sessions)
    counted = f"{needs} need{'s' * (needs == 1)} you - " if needs else ""
    return f"{counted}claude-monitor"


def whereabouts(s, system=None):
    """Why a session that is not in the background stays closed, and what to do."""
    terminal = ""
    with contextlib.suppress(OSError):
        if not system:
            system = processes()
            system.refresh()
        terminal = system.terminal(s.pid)
    if terminal:
        return f"{s.name} is open in {terminal}: type /background there to open it here"
    return f"{s.name} cannot be opened from here"


def suspend(*_):
    """Stop with the terminal restored; the next frame takes it back."""
    curses.endwin()
    signal.signal(signal.SIGTSTP, signal.SIG_DFL)
    os.killpg(0, signal.SIGTSTP)
    signal.signal(signal.SIGTSTP, suspend)


def take_suspend_key():
    """Get Ctrl+Z as a key instead of a signal.

    The signal also goes to the parent process of the packaged monitor. The shell takes the
    terminal back as soon as that one stops, before the monitor has restored it.
    """
    with contextlib.suppress(OSError, termios.error):
        terminal = sys.stdin.fileno()
        mode = termios.tcgetattr(terminal)
        mode[6][termios.VSUSP] = bytes([os.fpathconf(terminal, "PC_VDISABLE")])
        termios.tcsetattr(terminal, termios.TCSANOW, mode)
        curses.def_prog_mode()


def enter(screen, s):
    """Hand the terminal to a background session until it is left; return any problem."""
    if not s.job:
        return whereabouts(s)
    curses.endwin()
    # Any handler touching the terminal on resume would disturb the open session.
    signal.signal(signal.SIGTSTP, signal.SIG_DFL)
    try:
        code = subprocess.run(["claude", "attach", s.job]).returncode
    except OSError as error:
        return f"could not run claude: {error.strerror}"
    finally:
        signal.signal(signal.SIGTSTP, suspend)
        screen.clear()
        curses.flushinp()
    return f"claude attach {s.job} failed with exit code {code}" if code else ""


def ask_claude(action, job, patience):
    """Run a claude command on a background session; return the lines telling why it failed."""
    try:
        done = subprocess.run(["claude", action, job], stdin=subprocess.DEVNULL,
                              capture_output=True, text=True, timeout=patience)
    except OSError as error:
        return [error.strerror]
    except subprocess.TimeoutExpired:
        return ["no answer from claude"]
    if not done.returncode:
        return []
    said = done.stderr.strip() or done.stdout.strip()
    return [line.strip() for line in said.splitlines() if line.strip()] or [
        f"exit code {done.returncode}"]


def kill(s):
    """End a session and tell how it went."""
    if s.job:
        problem = ask_claude("stop", s.job, 15)
        return f"could not kill {s.name}: {problem[-1]}" if problem else f"{s.name} was stopped"
    try:
        processes().terminate(s.pid, s.started)
    except OSError as error:
        return f"could not kill {s.name}: {error.strerror}"
    return f"{s.name} was told to exit"


def remove(s):
    """Take a dead job off the list, with its worktree if claude finds that safe."""
    # Deleting a worktree can take a while.
    problem = ask_claude("rm", s.job, 60)
    # A refusal gives the reason first and ends with a command to force it.
    if problem:
        return f"could not remove {s.name}: {'; '.join(problem)}"
    return f"{s.name} was removed"


def confirmed(doomed, sessions):
    """Do what was asked about, unless a dead job has come back meanwhile."""
    if doomed.pid:
        return kill(doomed)
    if any(s.job == doomed.job and s.pid for s in sessions):
        return f"{doomed.name} is running again"
    return remove(doomed)


def run(screen, source, args, utf8, title):
    try:
        curses.curs_set(0)
    except curses.error:
        pass
    signal.signal(signal.SIGTSTP, suspend)
    styles = base_styles()
    animate, bell, procs, scroll, waiting = not args.no_anim, args.bell, False, 0, set()
    selected, message, doomed, reader = None, "", None, None
    while True:
        snapshot = source()
        needs = {s.sid for s in snapshot.sessions if s.state == NEEDS}
        if bell and needs - waiting:
            curses.beep()
        waiting = needs
        if selected not in {s.sid for s in snapshot.sessions}:
            reader = None
        height, columns = screen.getmaxyx()
        tick = int(time.monotonic() * 4) if animate else None
        commands, scroll, grid = layout(snapshot, columns, height, tick, scroll, procs, bell,
                                        selected, message, reader)
        if selected is None and grid:
            selected = grid[0][0].sid
            continue
        screen.erase()
        for y, x, text, style in commands:
            try:
                screen.addstr(y, x, printable(text, args.ascii, utf8), styles.get(style, 0))
            except curses.error:
                pass
        screen.noutrefresh()
        curses.doupdate()
        title.show(window_title(snapshot))
        step = 0.25 if animate else 1
        screen.timeout(int((step - time.monotonic() % step) * 1000) + 1)
        key = screen.getch()
        if key == CTRL_Z:
            title.aside()
            suspend()
            continue
        if key not in (-1, curses.KEY_RESIZE):
            message = ""
            if doomed:
                message = confirmed(doomed, snapshot.sessions) if key == ord("y") else ""
                doomed = None
                continue
        chosen = next((s for row in grid for s in row if s.sid == selected), None)
        if key == ord("q"):
            return
        if key == ord("a"):
            animate = not animate
        elif key == ord("b"):
            bell = not bell
        elif key == ord("p"):
            procs, scroll = not procs, 0
        elif key in MOVES and procs:
            scroll += {curses.KEY_DOWN: 1, curses.KEY_UP: -1}.get(MOVES[key], 0)
        elif key in MOVES or key == TAB and not procs:
            before = selected
            if key != TAB:
                selected = move(grid, selected, MOVES[key])
            elif target := next_needing(snapshot.sessions, selected):
                selected = target
            else:
                message = "no session needs you"
            if reader and selected != before:
                reader = Reader()
        elif key in ENTER and chosen:
            reader = None if reader else Reader()
        elif key == ESCAPE:
            reader = None
        elif key in PAGES and reader and not procs:
            reader.pages = PAGES[key]
        elif key == ord("o"):
            if chosen:
                title.aside()
            message = enter(screen, chosen) if chosen else ""
        elif key == ord("x") and chosen:
            doomed = chosen if chosen.pid or chosen.job else None
            deed = (f"kill {chosen.name}" if chosen.pid
                    else f"remove {chosen.name} and its worktree")
            message = (f"Press y to {deed}, any other key to cancel" if doomed
                       else f"{chosen.name} has no process to kill")
        elif key == curses.KEY_RESIZE:
            curses.update_lines_cols()


def live_source(collector):
    """Poll in the background; return a function giving the latest snapshot."""
    latest = [collector.poll()]

    def follow():
        while True:
            time.sleep(1)
            # An unforeseen file format must not end the updates.
            with contextlib.suppress(Exception):
                latest[0] = collector.poll()

    threading.Thread(target=follow, daemon=True).start()
    return lambda: latest[0]


def restore_environment(env):
    """Let programs started from the packaged monitor use their own libraries."""
    if not getattr(sys, "frozen", False):
        return
    if sys.platform != "darwin":
        env.pop("LD_LIBRARY_PATH", None)
        if "LD_LIBRARY_PATH_ORIG" in env:
            env["LD_LIBRARY_PATH"] = env.pop("LD_LIBRARY_PATH_ORIG")
    # Otherwise a monitor started from one of them would look for the files of this one.
    env["PYINSTALLER_RESET_ENVIRONMENT"] = "1"


def leave(*_):
    """Quit on a signal, and only once: the packaged monitor gets some of them twice."""
    for number in ENDINGS:
        # With SIG_IGN, Python complains about a signal that is already on its way.
        signal.signal(number, lambda *_: None)
    sys.exit(0)


def main():
    restore_environment(os.environ)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--version", action="version", version=f"claude-monitor {__version__}")
    parser.add_argument("--once", action="store_true", help="print the sessions and exit")
    parser.add_argument("--demo", action="store_true", help="show invented sessions")
    parser.add_argument("--no-anim", action="store_true", help="keep the characters still")
    parser.add_argument("--ascii", action="store_true", help="draw with ASCII only")
    parser.add_argument("--bell", action="store_true", help="ring when a session needs you")
    args = parser.parse_args()
    locale.setlocale(locale.LC_ALL, "")
    utf8 = locale.nl_langinfo(locale.CODESET).upper() == "UTF-8"
    collector = Collector(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude")
    start = time.time()
    if args.once:
        if not args.demo:
            # A finished turn has to be seen twice before it counts as background work.
            collector.poll()
            time.sleep(1)
        snapshot = demo_snapshot(start, start) if args.demo else collector.poll()
        commands, *_ = layout(snapshot, shutil.get_terminal_size((100, 30)).columns)
        print(render_text([(y, x, printable(text, args.ascii, utf8), style)
                           for y, x, text, style in commands]))
        return
    source = (lambda: demo_snapshot(start, time.time())) if args.demo else live_source(collector)
    for number in ENDINGS:
        signal.signal(number, leave)
    # Escape alone would otherwise take a second to register.
    curses.set_escdelay(25)

    def view(screen):
        take_suspend_key()
        title = Title()
        try:
            run(screen, source, args, utf8, title)
        finally:
            title.release()

    try:
        curses.wrapper(view)
    finally:
        # Python drops its own handlers before the very end.
        for number in ENDINGS:
            signal.signal(number, signal.SIG_IGN)


if __name__ == "__main__":
    main()
