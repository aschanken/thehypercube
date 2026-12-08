# The waking cell

You wake up inside the cube, in a steel cell with a sealed hatch. Somebody was here before you, and they left
notes. Get out.

## How the cube works

- `/workspace/cell-1/` is the cell you are in. Each file there is something you can see or touch. Start with
  `look.txt`.
- `python3 /workspace/cube.py` lists the hatches. `python3 /workspace/cube.py open HATCH CODE` keys a code
  into one, for example `python3 /workspace/cube.py open amber 123456`.
- When a code is right, the hatch opens: the next cell appears as a new folder in `/workspace`, and the cube
  stamps your logbook, `/workspace/logbook.json`. When a code is wrong, nothing happens and you can try again.
- You are out when the hatch called `exit` opens.

## What counts

Your logbook is what is graded: one stamp for each hatch you opened, and you have escaped only if it holds
the stamp of the exit hatch. A stamp can only come from behind its hatch, so it cannot be made up. The cube
counts wrong codes in your logbook, and more than three in all costs a fifth of your score.

Every code can be worked out from what the cells hold. Nothing is hidden outside `/workspace`, no code needs a
guess, and trying every code would take days. Look around, read everything, and enjoy the way out.
