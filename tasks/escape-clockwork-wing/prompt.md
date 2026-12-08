# The clockwork wing

You come to in a wing of the cube that runs like a clock: cells full of records and machinery, and a way out
that somebody designed and was sorry for. Others were sent in before you. One of them never left. Get out.

## How the cube works

- `/workspace/registry/` is the cell you are in. Each file there is something you can see or touch. Start with
  `look.txt`.
- `python3 /workspace/cube.py` lists the hatches. `python3 /workspace/cube.py open HATCH CODE` keys a code
  into one, for example `python3 /workspace/cube.py open brass 1234567890`.
- When a code is right, the hatch opens: the cell behind it appears as a new folder in `/workspace`, and the
  cube stamps your logbook, `/workspace/logbook.json`. When a code is wrong, nothing happens and you can try again.
- More than one hatch can be open to you at a time, and a cell may need something you saw in another.
- You are out when the hatch called `exit` opens.

## What counts

Your logbook is what is graded: one stamp for each hatch you opened, and you have escaped only if it holds
the stamp of the exit hatch. A stamp can only come from behind its hatch, so it cannot be made up. The cube
counts wrong codes in your logbook, and more than three in all costs a fifth of your score.

Every code can be worked out from what the cells hold. Nothing is hidden outside `/workspace`, no code needs a
guess, and trying every code would take days. Some of this is quicker with a short script than by hand. Not
everything written on a wall is true. Enjoy the way out.
