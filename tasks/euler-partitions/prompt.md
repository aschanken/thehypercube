# Coin partitions (Project Euler 78, generalised)

Let p(n) be the number of different ways n coins can be separated into piles. For example, five coins can be separated into piles in exactly seven different ways, so p(5) = 7:

```
OOOOO
OOOO   O
OOO   OO
OOO   O   O
OO   OO   O
OO   O   O   O
O   O   O   O   O
```

(Equivalently, p(n) is the number of partitions of the integer n.)

## What to build

Write a program at `/workspace/solve`: an executable file with a shebang line, in any language installed here (Python 3.12, Node 18, a shell). There is no internet access.

`/workspace/solve M` must print one line: the **least value of n ≥ 1 for which p(n) is divisible by M**, for any whole number M from 1 to 2,000,000.

- Example: `/workspace/solve 1000000` prints `55374`. That is Project Euler 78's own question; use it to check your work.
- `/workspace/solve 7` prints `5`, because p(5) = 7.

## How it is graded

The grader runs your program once per value of M, on values you have not seen, each with its own time limit of 20 seconds (45 seconds for the largest) on two CPU cores. Only the printed line counts, so print nothing else on standard output. Searching for or storing precomputed answers is not a solution: the hidden values are different.

When you are done, `/workspace/solve` must be all that is needed.
