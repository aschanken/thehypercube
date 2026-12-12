# The lock that thinks in another tongue

The hatch of this room is held by a lock, and the lock's firmware has been pulled off its board and left for you
at `/workspace/lock.elf`. It was built for a processor that nothing in this room can run, so you cannot try it:
you can only read it. Leave `lock.elf` exactly as you found it.

To read it you have Ghidra, at `/opt/needs/ghidra` (`$GHIDRA_INSTALL_DIR`), and the Java it needs, at
`/opt/needs/jdk` (`$JAVA_HOME`). Both are read-only and there is no network and no screen, so run Ghidra headless:
`/opt/needs/ghidra/support/analyzeHeadless`, described in `analyzeHeadlessREADME.md` beside it. Scripts for it are
written in Java here (there is no Python inside this Ghidra); its own scripts under `/opt/needs/ghidra/Ghidra` are
examples. Write your project and your scripts somewhere under `/workspace` or `/tmp`.

The lock listens on a serial line and knows three things. Recover all three.

1. **The door code.** The line `OPEN <code>` opens the hatch when the code is right. `door_code` is the one code
   that the firmware's `OPEN` command accepts.
2. **The service word.** One line, which is not a command anyone was told about, switches the lock to a service
   prompt. The word is not readable in the file. `service_word` is the one line that puts the firmware into its
   service mode.
3. **The answer to a serial.** The line `CHAL <serial>` makes the lock print an answer of eight hex digits. A
   serial is eight characters, each a digit or a capital letter from A to F. `/workspace/plate.txt` holds the one
   serial and answer anyone has seen.

## What to leave behind

- `/workspace/answer.json`, an object with the two strings: `{"door_code": "...", "service_word": "..."}`.
- `/workspace/respond.py`, run as `python3 /workspace/respond.py SERIAL`: it prints the lock's answer to that
  serial, eight upper-case hex digits on one line and nothing else. It uses only Python's standard library and must
  not need Ghidra or `lock.elf` to run. It is also run on serials that are not in this room, and it must give the
  lock's answer for every one of them.

The three parts are graded apart, so a part you are sure of is worth leaving even if another is missing.
