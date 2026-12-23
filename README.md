# claude-monitor

A terminal monitor for the Claude sessions and agents running on this machine.
It shows who needs you, who is idle and what everyone else is doing, with a
small animated character, Sprig, acting out the work.

On its own it only reads: it never answers or changes a session, stops one only
when you ask and confirm, and uses no network. Opening a session hands the
terminal to `claude attach`. It runs on Linux and on macOS with Apple silicon.

![The monitor showing sessions that need you, idle ones and working ones](docs/overview.png)

## Install

Take a zip file from the
[releases](https://github.com/adeptum-labs/claude-monitor/releases) and unpack
it. There is nothing else to install.

| File                 | Contents                                               |
|----------------------|--------------------------------------------------------|
| `...-linux-x86_64`   | Executable for Linux with glibc 2.35 or later          |
| `...-linux-arm64`    | The same for ARM                                       |
| `...-macos-arm64`    | Executable for macOS with Apple silicon                |
| no platform          | `claude_monitor.py`, which needs Python 3.11 or later  |

The executables include Python and start with `./claude-monitor`. The one for
macOS is not signed, so macOS blocks it after a download with a browser until
you allow it once:

    xattr -d com.apple.quarantine claude-monitor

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
questions and plans, and one line for each tool call. It follows new text until
you scroll up, and again once you scroll back to the end. This works for
sessions in other terminals too. To answer a session, open it.

![A session expanded to show its prompts, replies and tool calls](docs/expanded.png)

## Opening a session

`o` opens a background session in the same terminal, and Ctrl+Z inside it
leads back to the monitor while the session keeps running. The left arrow there
opens the agent view of Claude Code instead, and Escape leads back from that.
Opening a background job that failed or lost its process starts it again.

A session that is open in another terminal cannot be opened twice. The monitor
tells which terminal it is in; type `/background` there first.

## Killing a session

`x` asks first: `y` kills the session, any other key cancels. Whatever the
session is doing at that moment is cut short. A background session is stopped
with `claude stop`, which keeps its conversation; a session in another terminal
is asked to exit with SIGTERM.

## The view

- **Needs you:** a permission prompt, a question, a plan to approve, or a
  background job that failed, is blocked or lost its process. The longest
  wait comes first.
- **Idle:** your turn. A session that has just finished celebrates for 30 s.
- **Working:** what each session runs right now, including background work,
  with its subagents listed under it while there is room.

When the terminal is small, cards shrink to one line each, and the longest
waiting session shrinks last.

Each session keeps its own colour; red is reserved for needs-you. Set
`NO_COLOR` to use bold and reverse only. If the box characters line up badly,
use `--ascii`.

## Where the data comes from

The monitor reads the files Claude Code keeps under `~/.claude` (or
`$CLAUDE_CONFIG_DIR`): `sessions/`, `jobs/` and `projects/`, plus `/proc`, or
the output of `ps` on macOS.
The `*.key` files are never opened. These formats are undocumented, so states
or details can be missing or wrong after a Claude Code update.

Processes of other users appear in the process table only.

## Tests

    python3 -m pytest tests

## Releasing

    ./release.py 0.0.2 --dry-run    # check only
    ./release.py 0.0.2              # set the version, tag it and push

The tag makes GitHub test, build and publish the release. To try the
executables first, run the Release workflow by hand; it then only builds them.

If the build of a tag fails, nothing is published. Delete the tag, fix the
problem, push it and release the same version again:

    git push --delete origin v0.0.2
    git tag --delete v0.0.2

## License

Copyright © 2026 Adam Waldenberg, Adeptum AB. Licensed under the GNU General
Public License, version 3 or later. See [LICENSE](LICENSE).
