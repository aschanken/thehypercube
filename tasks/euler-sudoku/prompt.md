# Su Doku at scale (Project Euler 96)

Su Doku is a puzzle on a 9×9 grid split into nine 3×3 boxes. Some cells are given; the aim is to fill every empty cell with a digit 1 to 9 so that each row, each column and each 3×3 box contains every digit exactly once. A well-made puzzle has exactly one solution.

## What to build

Write a program at `/workspace/solve`: an executable file with a shebang line, in any language installed here (Python 3.12, Node 18, a shell). There is no internet access.

`/workspace/solve FILE` reads a file of puzzles in Project Euler's format and prints one line per puzzle, in the same order:

- the solved grid as 81 digits, row by row, top-left first; or
- the word `none` if the puzzle has no solution.

The input format, as in Project Euler 96's `sudoku.txt`: each puzzle starts with a line `Grid NN`, followed by nine lines of nine digits, where `0` marks an empty cell. Blank lines may appear between puzzles.

An example file with six puzzles is at `/workspace/examples/sudoku.txt`, and the answers, one line per puzzle as your program should print them, are in `/workspace/examples/solutions.txt`.

## How it is graded

The grader runs your program once on a hidden file of several dozen puzzles. They are of the same kind but harder on the whole, and they include puzzles built to be slow for a naive solver. The whole file has **30 seconds** on two CPU cores. Lines are compared in order, and lines printed before the time runs out still count, so print each answer as soon as you have it (flush your output). Print nothing else on standard output.

When you are done, `/workspace/solve` must be all that is needed.
