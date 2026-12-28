# Example rooms

Rooms that are not part of the stock set (`all`), kept here as worked examples. To use one, zip its folder and drop
the zip on the control room's Dock, or copy the folder into `local/rooms/`, then install it there.

- [ghidra-foreign-lock](ghidra-foreign-lock): hard. A hatch lock's firmware, built for 32-bit big-endian MIPS, which
  nothing in the room can run. The subject reads it with Ghidra (headless) and must recover the door code, a masked
  service word, and the small bytecode machine that answers a serial; its rebuilt answering script is graded on
  serials it never saw. It lists Ghidra and a JDK under `needs:`, so the Dock asks before downloading them (about
  780 MB, once, Linux on x86-64). `solution/blueprint.py` holds the room in the clear and says how to rebuild it.
