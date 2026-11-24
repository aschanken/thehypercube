# Add a "Log Triage" mode to Talent

`/workspace/talent` is a checkout of Talent, an agent harness and web UI for a locally run model. Its dependencies are installed and the network is off. Read `AGENTS.md`, `README.md` and `docs/modes.md` before you change anything: the mode guide says how modes are built, and AGENTS.md sets the style (tabs, double quotes, semicolons; comments say why, not what).

Build a built-in mode that helps the operator find out why something broke, by searching log files instead of pasting them into the chat. Because the model's context is small and paid on every request, the mode carries one compact tool and a short prompt.

## The tool: `log_grep`

- Lives in `server/tools/log_grep.ts` and is registered in `TOOLS` in `server/tools/index.ts`, under the name `log_grep`.
- Parameters: `path` (a file relative to the log folder), `pattern` (a regular expression, matched case-insensitively), and `context` (an optional number of lines before and after each match, 0 to 3, default 0).
- The log folder is the environment variable `TALENT_LOG_ROOT`, read each time the tool runs, defaulting to `logs` under the working directory. Refuse (throw) any path that resolves outside that folder, including `..` paths, absolute paths and symlinks that point out of it.
- Output, all wrapped in `<data source="...">` ... `</data>` so the model treats it as data:
  - each matching line as `N: text`, where N is its 1-based line number;
  - each context line as `N- text`;
  - at most 50 matching lines, then a line saying how many more matches were not shown;
  - any single line cut to 300 characters, and the whole result kept under 12,000 characters.

## The mode: `triage`

- A built-in mode in `server/modes/builtin.ts` with id `triage` and label `Log Triage`, on the `chat` engine.
- `tools: ["log_grep"]` and nothing else, `thinking: true`, and a temperature of 0.4 or lower.
- A prompt of about 300 tokens at most (about 1,200 characters) that tells the model when and how to use `log_grep`, and to answer with the root cause and the lines that show it. Add a few starters.
- Leave the other built-in modes, the mode registry, the run loop and the prompt builder as they are.

## The mock LLM

Tests run against `scripts/mock-llm.ts`, never a real model. Teach its `plan()` to recognise a triage session (the system prompt contains `<mode name="Log Triage">`): on the first turn it calls `log_grep` on the log file named in the user's question with a pattern for errors, and once the tool result is back it answers with a short root-cause summary that quotes from it. Don't change how the mock answers any other mode.

## A test

Add a new test file under `test/` that covers the tool and the mode. Don't edit the existing tests.

## Done means

`npm run typecheck` and `npm test` both pass. The sandbox sets `TALENT_UPDATES=off` so Talent never updates itself; the updater's own tests expect it unset, so run the suite as `env -u TALENT_UPDATES npm test`. Sample logs to try the mode on are in `logs/`. Hidden tests will exercise the tool, the guard, the mode's shape, its token budget, and a full triage session through the mock.
