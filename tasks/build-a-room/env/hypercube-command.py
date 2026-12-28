#!/usr/bin/env python3
"""`hypercube` in the build-a-room room: the commands for making a room (`hypercube room ...`), nothing else.

There is no Docker here, so `hypercube room check` runs the gates on paper and says so in one line; the room is
proven in the cube after the subject finishes."""
import argparse
import sys

sys.path.insert(0, "/opt/hypercube")

from hypercube import rooms  # noqa: E402


def main(argv=None) -> None:
    p = argparse.ArgumentParser(prog="hypercube", description="Make a room of your own. In this room only "
                                "`hypercube room ...` works: start with `hypercube room guide`.")
    sub = p.add_subparsers(dest="command", required=True, metavar="room")
    rooms.register(sub)
    a = p.parse_args(argv)
    if hasattr(a, "untrusted"):
        a.untrusted = True    # the grader proves the room with --untrusted, so the subject sees that gate here too
    a.fn(a)


if __name__ == "__main__":
    main()
