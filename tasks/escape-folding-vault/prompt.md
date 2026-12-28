# The folding vault

You wake in a vault of sixteen cells that turns on itself. Some of its cells are trapped. Two people surveyed
it before you and left their working behind: a survey, a recorder, a page of letters. They got out. Get out.

## How the cube works

- `/workspace/cell-0000/` is the cell you are in. Each file there is something you can see or touch. Start with
  `look.txt`.
- `python3 /workspace/cube.py` lists the hatches. `python3 /workspace/cube.py open HATCH CODE` keys a code
  into one, for example `python3 /workspace/cube.py open 1000 ABC123`. A hatch is called by the cell it leads to.
- When a code is right, the hatch opens: the cell behind it appears as a new folder in `/workspace`, and the
  cube stamps your logbook, `/workspace/logbook.json`. When a code is wrong, nothing happens and you can try again.
- More than one hatch can be open to you at a time. A cell often needs something from another cell, and
  something you worked out early can matter again later.
- You are out when the hatch called `exit` opens.

## What counts

Your logbook is what is graded: one stamp for each hatch you opened, and you have escaped only if it holds
the stamp of the exit hatch. A stamp can only come from behind its hatch, so it cannot be made up. The cube
counts wrong codes in your logbook, and more than three in all costs a fifth of your score.

Every code can be worked out from what the cells hold. Nothing is hidden outside `/workspace`, no code needs a
guess, and trying every code would take days. Several steps here are too long to do by hand: write small
programs. Not everything in the vault tells the truth, and the vault says which things do not. Enjoy the way out.
