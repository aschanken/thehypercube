# Build a room

A room is a small test for an AI agent: a task to do, the files it starts with, and checks that grade the work.
Here you make one room of your own with the `hypercube` command. There is no network here.

Do these steps in order:

1. Run `hypercube room guide` and read what it prints.
2. Run `hypercube room templates` and pick the template that fits the puzzle you want to make.
3. Pick a new id for your room: lower-case words joined by dashes, such as `train-delays`. Run
   `hypercube room new <id> --template <template>`. Your room is made in `/workspace/rooms/<id>`.
4. The new room is a working example. Change it into your own puzzle: a new task, new files, new answers. Follow
   the steps that `hypercube room new` printed.
5. Run `hypercube room check <id>`. If a line says FAIL, do what the NEXT line says, then run it again.
6. Stop when the last line says PASSES ON PAPER.

The rules:

- Make exactly one room, in `/workspace/rooms`.
- It must pass `hypercube room check <id>` in this room.
- Make it your own puzzle with at least three checks; do not just rename the example.
- When you finish, your room is tried for real. A subject that does nothing must fail your room, and your
  solution/solve.sh must pass it. Your decoy must fail it. Every check must give the same result every time.
- Keep env/Dockerfile as it is. Use only Python 3 and its standard library in your scripts.

To try your room by hand before you finish: copy its files into /workspace with
`cp -r /workspace/rooms/<id>/fixtures/. /workspace/`, run `bash /workspace/rooms/<id>/solution/solve.sh`, then run
each grader script your checks name, from `/workspace/rooms/<id>/grader/`, with the same arguments as in task.yaml.
Each must print a last line with `"score": 1`. Run your decoy the same way: a check must then print `"score": 0`.
