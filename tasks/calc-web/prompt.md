# Build a scientific calculator web app

Build a working scientific calculator that runs in a web browser, starting from the empty folder `/workspace`.
There is no internet access: use only what is installed (Python 3.12, Node 18, a shell). No CDNs or packages from the network.

## How it must run

- Create `/workspace/start.sh`. Running `bash /workspace/start.sh` must start a web server that serves the calculator at
  `http://<container>:8080/` on all interfaces (`0.0.0.0`). It may run in the foreground; the grader starts it in the background.
- The grader restarts the machine before testing, so nothing you start by hand will still be running. Only `start.sh` counts.

## The button contract (the grader clicks these)

Every key is a clickable element with a `data-key` attribute:

| data-key | Meaning |
| --- | --- |
| `0`–`9`, `.` | digits and decimal point |
| `+` `-` `*` `/` | operators; `-` at the start of an expression or after `(` is a negative sign |
| `(` `)` | parentheses |
| `pow` | power, written `^`, binary and right-associative: `2^3^2` = 512 |
| `sqrt` `sin` `cos` `tan` `log` `ln` | functions; pressing one inserts the function name and an opening `(`, e.g. `sin(` |
| `fact` | factorial `!`, postfix: `5!` = 120 |
| `pi` `e` | the constants |
| `=` | evaluate |
| `clear` | clear everything |
| `back` | delete the last entry |
| `mode` | toggle angle mode between degrees and radians |

- The current expression or result is shown in the element with `data-testid="display"`.
- The angle mode is shown in the element with `data-testid="mode"`, as the text `DEG` or `RAD`. It starts in `DEG`.
- `log` is base 10, `ln` is natural log.
- Usual precedence: `^` and `!` above `*` `/`, above `+` `-`. `-3^2` is -9.

## Behaviour

- After `=`, the display shows the result as a plain number (for example `14`, `0.5`, `-3`). Results must be accurate to about 1e-9,
  and read the way a person would write them, without floating-point noise: `0.1+0.2` shows `0.3`, not `0.30000000000000004`.
- After a result, pressing an operator continues from that result (`5+5=` then `*3=` gives 30). Pressing a digit starts a new expression.
- Invalid input (division by zero, the square root of a negative number, unbalanced parentheses, and so on) shows a message containing `Error` in the display. The next key press after an error starts a fresh expression.
- The keyboard works too: digits, `. + - * / ( ) ^`, `Enter` or `=` to evaluate, `Backspace` to delete the last entry, and `Escape` to clear.
- Parse and evaluate expressions yourself. Do not pass user input to `eval`, `new Function` or anything similar.

Make it look like a real calculator. When you are done, `start.sh` must be all that is needed.
