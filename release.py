#!/usr/bin/env python3
# Release script of claude-monitor.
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

"""Check, tag and push a release; the tag makes GitHub build and publish it."""
import argparse
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
PROGRAM = ROOT / "claude_monitor.py"
VERSION = r"(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)"
VERSION_LINE = re.compile(r'^__version__ = "(.*)"$', re.MULTILINE)


class Refused(Exception):
    """The reason why there is no release."""


def git(*arguments):
    done = subprocess.run(["git", *arguments], cwd=ROOT, capture_output=True, text=True)
    if done.returncode:
        raise Refused(f"git {arguments[0]} failed: {done.stderr.strip()}")
    return done.stdout.strip()


def numbers(version):
    return tuple(int(part) for part in version.split("."))


def check(version):
    """Raise Refused unless this version can be released from here."""
    if not re.fullmatch(VERSION, version):
        raise Refused(f"the version has to be X.Y.Z, not {version!r}")
    if git("branch", "--show-current") != "master":
        raise Refused("only master is released")
    if git("status", "--porcelain"):
        raise Refused("the working tree is not clean")
    git("fetch", "--quiet", "--tags", "origin", "master")
    if git("rev-parse", "HEAD") != git("rev-parse", "origin/master"):
        raise Refused("master is not the same as origin/master")
    released = [tag[1:] for tag in git("tag", "--list", "v*").split()
                if re.fullmatch("v" + VERSION, tag)]
    latest = max(released, key=numbers, default=None)
    if latest and numbers(version) <= numbers(latest):
        raise Refused(f"{version} is not newer than {latest}")
    if not VERSION_LINE.search(PROGRAM.read_text(encoding="utf-8")):
        raise Refused(f"{PROGRAM.name} has no version")
    if subprocess.run([sys.executable, "-m", "pytest", "-q", "tests"], cwd=ROOT).returncode:
        raise Refused("the tests failed")
    if git("status", "--porcelain"):
        raise Refused("the tests left files behind, so the working tree is not clean")


def set_version(version):
    """Commit the version unless it is there already."""
    text = PROGRAM.read_text(encoding="utf-8")
    if VERSION_LINE.search(text)[1] == version:
        return
    PROGRAM.write_text(VERSION_LINE.sub(f'__version__ = "{version}"', text), encoding="utf-8")
    git("commit", "--quiet", "--message", f"Release {version}", "--", PROGRAM.name)


def publish(version):
    """Tag and push the release, or leave everything as it was."""
    tag, before = f"v{version}", git("rev-parse", "HEAD")
    try:
        set_version(version)
        git("tag", "--annotate", tag, "--message", f"claude-monitor {version}")
        git("push", "--quiet", "--atomic", "origin", "master", tag)
    except Refused:
        if git("tag", "--list", tag):
            git("tag", "--delete", tag)
        git("reset", "--quiet", "--mixed", before)
        git("checkout", "--quiet", "--", PROGRAM.name)
        raise


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("version", help="the version to release, as X.Y.Z")
    parser.add_argument("--dry-run", action="store_true", help="do the checks only")
    args = parser.parse_args()
    try:
        check(args.version)
        if args.dry_run:
            print(f"{args.version} is ready to be released")
            return
        publish(args.version)
    except Refused as reason:
        sys.exit(f"release: {reason}")
    print(f"v{args.version} is pushed; GitHub builds and publishes it")


if __name__ == "__main__":
    main()
