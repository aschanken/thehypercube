# Monopoly odds (Project Euler 84, generalised)

A Monopoly board has 40 squares, numbered 00 to 39 starting from GO and going clockwise:

```
00 GO   01 A1   02 CC1  03 A2   04 T1   05 R1   06 B1   07 CH1  08 B2   09 B3
10 JAIL 11 C1   12 U1   13 C2   14 C3   15 R2   16 D1   17 CC2  18 D2   19 D3
20 FP   21 E1   22 CH2  23 E2   24 E3   25 R3   26 F1   27 F2   28 U2   29 G1
30 G2J  31 G2   32 G3   33 CC3  34 H1   35 R4   36 CH3  37 H2   38 T2   39 H3
```

A player starts on GO and on each turn rolls two dice with S sides each (faces 1 to S), adds them, and moves that many squares clockwise. Without further rules the long-run chance of ending a turn on any square would be the same everywhere. These rules change that:

- **Go to jail.** Landing on G2J (30) sends the player to JAIL (10).
- **Doubles.** If both dice show the same number, the player moves and then rolls again. Rolling a double three times in a row sends the player straight to JAIL on that third roll, without moving. Going to jail, for any reason, ends the run of doubles: the count starts again from zero on the next roll.
- **Jail** is treated as an ordinary square for moving on: a player in JAIL moves off it normally on the next roll.
- **Community Chest** (CC1, CC2, CC3: squares 02, 17, 33). Landing there draws one of 16 cards: 1 sends the player to GO, 1 sends the player to JAIL, and the other 14 leave them where they are.
- **Chance** (CH1, CH2, CH3: squares 07, 22, 36). Landing there draws one of 16 cards. 10 of them move the player:
  1. go to GO
  2. go to JAIL
  3. go to C1 (11)
  4. go to E3 (24)
  5. go to H2 (39)
  6. go to R1 (05)
  7. and 8. go to the next railway (R1, R2, R3 or R4: the first one clockwise ahead)
  9. go to the next utility (U1 or U2: the first one clockwise ahead)
  10. go back three squares (which can land on a Community Chest square, and that square's card then applies)

  The other 6 leave the player where they are.
- Treat every card draw as independent and uniformly random, as if its deck were shuffled before every draw.

The **modal string** for the K most likely squares is the K squares, most likely first, each written as two digits. Probability here means the long-run share of rolls that end on that square, counting where a player is after all the rules above have been applied. With 6-sided dice the three most likely squares are JAIL (6.22%), E3 (3.19%) and GO (3.10%), so the modal string for K = 3 is `102400`.

## What to build

Write a program at `/workspace/solve`: an executable file with a shebang line, in any language installed here (Python 3.12, Node 18, a shell). There is no internet access.

`/workspace/solve S K` must print one line: the modal string of the K most likely squares when both dice have S sides, for S from 2 to 12 and K from 1 to 6.

- Example: `/workspace/solve 4 3` prints `101524`. That is Project Euler 84's own question; use it to check your work.

## How it is graded

The grader runs your program on dice sizes and values of K you have not seen, with 30 seconds per run on two CPU cores. Some neighbouring squares differ by only a few hundredths of a percent, so the answers must be exact. Print nothing else on standard output.

When you are done, `/workspace/solve` must be all that is needed.
