# claude-monitor

A terminal monitor for the Claude sessions and agents running on this machine.
It shows who needs you, who is idle and what everyone else is doing, with a
small animated character, Sprig, acting out the work.

It only reads: it never stops, answers or changes a session, and it uses no
network. It needs Linux and Python 3.11, and nothing to install.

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
| `q`        | Quit                                                      |
| `a`        | Animation on or off                                       |
| `p`        | Process table: PID, role, CPU, memory, uptime             |
| `b`        | Bell on or off                                            |

In the process table, up and down scroll.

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
