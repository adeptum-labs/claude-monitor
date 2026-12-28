# claude-monitor

A terminal monitor for the Claude sessions and agents running on your computer:
who needs you, who is idle and what everyone else is doing, acted out by a
small animated character, Sprig. It runs on Linux and on macOS with Apple
silicon.

It only reads, uses no network, and stops or removes a session only when you
ask and confirm.

![The monitor showing sessions that need you, idle ones and working ones](docs/overview.png)

## Install

Unpack a zip file from the
[releases](https://github.com/adeptum-labs/claude-monitor/releases):

- **`linux-x86_64`, `linux-arm64`, `macos-arm64`:** an executable with
  everything included. Linux needs glibc 2.35 or later.
- **No platform in the name:** `claude_monitor.py`, for Python 3.11 or later.

The macOS executable is not signed. If macOS blocks it, allow it once with
`xattr -d com.apple.quarantine claude-monitor`.

## Usage

    ./claude-monitor    # or ./claude_monitor.py

| Option      | Effect                                     |
|-------------|--------------------------------------------|
| `--once`    | Print the sessions as plain text and exit  |
| `--demo`    | Show invented sessions with every act      |
| `--no-anim` | Keep the characters still                  |
| `--ascii`   | Draw with ASCII only, if boxes look broken |
| `--bell`    | Ring when a session starts needing you     |

Set `NO_COLOR` to use bold and reverse only.

The title of the terminal tells how many sessions need you, so another tab shows
it too.

| Key                  | Effect                                            |
|----------------------|---------------------------------------------------|
| Arrows, `j`, `k`     | Select a session, or scroll the process table     |
| Tab                  | Select the next session that needs you            |
| Enter                | Show or hide the text of the session              |
| Page keys            | Scroll that text; it follows new text at the end  |
| Escape               | Hide the text                                     |
| `o`                  | Open the session                                  |
| `x`, then `y`        | Kill the session, or remove a dead job            |
| `p`                  | Process table: PID, role, CPU, memory, uptime     |
| `a`, `b`             | Animation, bell on or off                         |
| `q`                  | Quit                                              |

![A session expanded to show its prompts, replies and tool calls](docs/expanded.png)

- **Needs you:** a permission prompt, a question, a plan to approve, or a
  background job that failed, is blocked or lost its process. The longest
  wait comes first.
- **Idle:** your turn. A finished background session stays for a day after
  Claude Code has ended its process.
- **Working:** what each session runs right now, with its subagents while
  there is room. A headless `claude -p` or Agent SDK run that a session
  started is listed as one of its subagents.

**Opening** works for background sessions and runs `claude attach`. Ctrl+Z
leads back while the session keeps running; the left arrow opens the agent view
of Claude Code, and Escape leaves that. A background job that failed or lost
its process starts again, and so does a finished one. For a session in another
terminal, the monitor tells which one; type `/background` there first.

**Killing** cuts short whatever the session is doing. A background session is
stopped with `claude stop`, which keeps its conversation; one in another
terminal gets SIGTERM. A finished session that you stop leaves the list.
A background session without a process is removed with
`claude rm`, which keeps the conversation too and deletes its worktree if
Claude Code finds that safe.

## Where the data comes from

The files of Claude Code under `~/.claude` (or `$CLAUDE_CONFIG_DIR`), except
the `*.key` files, plus `/proc`, or `ps` on macOS. The formats are undocumented,
so details can be missing or wrong after a Claude Code update. Processes of
other users appear in the process table only.

## Development

    python3 -m pytest tests         # run the tests
    ./release.py 0.0.2 --dry-run    # check whether a release is possible
    ./release.py 0.0.2              # set the version, tag it and push

GitHub tests, builds and publishes each tag. Run the Release workflow by hand
to only build. If the build of a tag fails, nothing is published: delete the
tag here and on GitHub, push a fix and release the same version again.

## License

Copyright © 2026 Adam Waldenberg, Adeptum AB. Licensed under the GNU General
Public License, version 3 or later. See [LICENSE](LICENSE).
