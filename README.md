# claude-monitor

A terminal monitor for the Claude sessions and agents running on this machine.
It shows who needs you, who is idle and what everyone else is doing, with a
small animated character, Sprig, acting out the work.

On its own it only reads: it never answers or changes a session, stops one only
when you ask and confirm, and uses no network. Opening a session hands the
terminal to `claude attach`. It needs Linux and Python 3.11, and nothing to
install.

## Usage

    ./claude_monitor.py           # live view
    ./claude_monitor.py --once    # print the sessions as plain text and exit
    ./claude_monitor.py --demo    # invented sessions showing every act

| Option      | Effect                                    |
|-------------|-------------------------------------------|
| `--no-anim` | Keep the characters still                 |
| `--ascii`   | Draw with ASCII only                      |
| `--bell`    | Ring when a session starts needing you    |

| Key        | Effect                                                    |
|------------|-----------------------------------------------------------|
| Arrow keys | Select a session (`j`, `k` also move down and up)         |
| Enter      | Expand the selected session to show its text, or close it |
| Page keys  | Scroll the text of the expanded session                   |
| Escape     | Close the expanded session                                |
| `o`        | Open the selected session                                 |
| `x`        | Kill the selected session, after a confirmation           |
| `q`        | Quit                                                      |
| `a`        | Animation on or off                                       |
| `p`        | Process table: PID, role, CPU, memory, uptime             |
| `b`        | Bell on or off                                            |

In the process table, up and down scroll.

## Reading a session

Enter expands the selected session in place: your prompts, the replies in full,
questions and plans, and one line for each tool call. It takes up to half the
screen and follows new text until you scroll up; scrolling back to the end
follows again. The arrow keys still select sessions, and the text shown changes
with the selection.

This works for sessions in other terminals too, and needs no other program. To
answer a session, open it.

## Opening a session

`o` opens a background session in the same terminal, and Ctrl+Z inside it
leads back to the monitor. The left arrow there opens the agent view of Claude
Code instead, and Escape leads back from that. The session keeps running either
way. Opening a background job that failed or lost its process starts it again.

A session that is open in another terminal cannot be opened twice. The monitor
then tells which terminal it is in; type `/background` there to move it to the
background, and it can be opened from the monitor.

## Killing a session

`x` asks in the footer before anything happens: `y` kills the session, any
other key cancels. Whatever the session is doing at that moment is cut short.

A background session is stopped with `claude stop`, which keeps its
conversation. A session in another terminal is asked to exit with SIGTERM. A
background job that has already lost its process has nothing left to kill.

## The view

- **Needs you:** a permission prompt, a question, a plan to approve, or a
  background job that failed, is blocked or lost its process. The longest
  wait comes first.
- **Idle:** your turn. A session that has just finished celebrates for 30 s.
- **Working:** what each session runs right now, including background work,
  with its subagents listed under it while there is room.

When the terminal is small, cards shrink to one line each: first working,
then idle, then all but the longest waiting. After that the list follows the
selection and the needs-you section stays in place.

Each session keeps its own colour; red is reserved for needs-you. Set
`NO_COLOR` to use bold and reverse only. If the box characters line up badly,
for instance when the terminal draws ambiguous-width characters as two cells,
use `--ascii`.

## Where the data comes from

The monitor reads the files Claude Code keeps under `~/.claude` (or
`$CLAUDE_CONFIG_DIR`): `sessions/`, `jobs/` and `projects/`, plus `/proc`.
The `*.key` files are never opened. These formats are undocumented and may
change between Claude Code versions, in which case states or details can be
missing or wrong.

Processes of other users appear in the process table only, since their
session files are private.

## Tests

    python3 -m pytest tests

## License

Copyright © 2026 Adam Waldenberg, Adeptum AB. Licensed under the GNU General
Public License, version 3 or later. See [LICENSE](LICENSE).
