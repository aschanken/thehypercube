[TheHypercube](../README.md) / [Docs](README.md) / Getting started

# Getting started

This page takes you from a fresh machine to your first campaign. It is for anyone installing TheHypercube, an
evaluation suite for agents. The project's words (room, trap, campaign and so on) are in
[Concepts](concepts.md#the-words).

**On this page:** [What you need](#what-you-need) · [Install](#install) · [Check the install](#check-the-install) ·
[Troubleshooting](#troubleshooting-the-install) · [Start the control room](#start-the-control-room) ·
[Keep it running](#keep-it-running) · [Other devices](#reach-it-from-other-devices) ·
[Try one room by hand](#try-one-room-by-hand) · [Run your first campaign](#run-your-first-campaign)

## What you need

| you need | for |
|---|---|
| Linux with Docker running, and your user in the `docker` group | every room. Docker's `buildx` plugin is used when present. The older builder also works, more slowly |
| Python 3.10 or newer | the suite itself |
| the agent you want to test, and its model | a local server (llama.cpp, Ollama, LM Studio, vLLM) or a commercial API. TheHypercube never starts a model server for you |
| Playwright with Chromium, or an existing Chromium named in `HC_CHROMIUM_PATH` | the browser checks (`calc-web`, `sys-dashboard`, and the pictures of `talent-mode`) |
| a Claude Code sign-in on the machine, or an Anthropic API key | the control room's [Operator and Warden](#the-operator-and-the-warden) only. Everything else works without one |

## Install

```bash
git clone https://github.com/aschanken/thehypercube && cd thehypercube
python3 -m venv .venv && . .venv/bin/activate
pip install -e '.[control,browser,dev]'    # or just `pip install -e .` for the harness alone
playwright install chromium                # for the browser checks
```

The `control` extra is the web interface, `browser` is Playwright, and `dev` is what the tests need.

## Check the install

1. Check Docker, the tools and each room's status:

   ```bash
   hypercube doctor
   ```

2. Prove every room. In each one an agent that does nothing must fail, and the reference solution must score 1.0:

   ```bash
   hypercube validate
   ```

   The first run builds every room's image, which takes a while. Later runs reuse the images.

3. Check the sandbox's guarantees (do this once on a new machine):

   ```bash
   hypercube doctor --security
   ```

   It starts two throwaway rooms and tries them from inside: no network when offline, the proxy's allow list, and
   the memory, swap and process limits. It takes about three seconds and prints PASS or FAIL for each. See
   [what the sandbox guarantees](concepts.md#what-the-sandbox-guarantees).

## Troubleshooting the install

| problem | what to do |
|---|---|
| Docker Hub rate-limits you | point the base image at a mirror: `export HC_BASE_IMAGE=mirror.gcr.io/library/ubuntu:24.04` |
| you are behind a proxy | set `HC_BUILD_PROXY` to the proxy's URL and `HC_BUILD_CA` to the CA bundle to trust while images build |
| `talent-mode` cannot be built | see below |

`talent-mode` builds on a private application, Talent. It clones `https://github.com/aschanken/talent`, or uses
the clone named by `HC_TALENT_SRC`. Without read access to that repository you cannot build the room. Leave it
out by naming the other rooms instead of `all` (`hypercube list` shows them). The same goes for
`hypercube validate`: name the rooms you can build.

## Start the control room

The control room is the web interface. You need it for campaigns, because they are queued through it.

```bash
hypercube serve                            # http://127.0.0.1:7480, prints a sign-in link
```

![The cube page: the structure of rooms, the campaign on the path and the queue](img/cube.webp)
*The cube page, the control room's home, shown with sample data.*

### Sign in

The first start writes a random access key to `~/.config/hypercube/control.json` and prints a login link. Open the
link and your browser stays signed in for 30 days. To replace the key, which signs everyone out, run
`hypercube serve --new-key`.

There are two other ways in:

- **Tailscale identity.** Behind `tailscale serve`, your Tailscale login signs you in. To limit who can, list
  logins under `allowed_logins` in `control.json`. An empty list allows any login.
- **No sign-in** (`--no-auth`), for a server only you can reach. Everyone who can reach the address is in. It is
  refused on any address that is not loopback (your own machine only).

The server listens on 127.0.0.1 unless you pass `--host`. See [Login](control-room.md#login) for the details.

### The Operator and the Warden

Two Claude agents work in the control room. The **Operator**, on the launch page, turns your description into a
campaign form. The **Warden** reads every attempt of a finished campaign and writes its report.

Both use the Claude Agent SDK, with the machine's Claude Code sign-in (or `ANTHROPIC_API_KEY` /
`CLAUDE_CODE_OAUTH_TOKEN`). You can also store an Anthropic API key on the sign-in page, and switch to it by hand
or automatically when the sign-in runs out. Without any of these, campaigns still run. The report then holds the
suite's own figures, without the Warden's reading.

## Keep it running

To run the control room as a systemd user service:

```bash
hypercube serve --install-service          # write, enable and start the service; prints the sign-in link
loginctl enable-linger $USER               # keep it running while you are logged out
```

- Run `--install-service` from the repository, in the shell where `hypercube run` already works. The service copies
  that shell's `PATH` and `HC_*` settings. Run it again after you change them.
- Put secrets your agents need, such as API keys, in `~/.config/hypercube/control.env` as `NAME=value` lines
  (mode 600). Restart the service after you change the file.
- Add `--no-auth` or `--base-path /hypercube` to have the service use them.
- Restarting the service does not stop running campaigns.

More in [Keeping it running](control-room.md#keeping-it-running).

## Reach it from other devices

Publish it to your tailnet (your private Tailscale network) over HTTPS:

```bash
tailscale serve --bg 7480
```

To serve it under a path, so the root of the host stays free, start it with `serve --base-path /hypercube` and
publish with `tailscale serve --bg --set-path /hypercube 7480`.

> [!WARNING]
> Never publish the control room to the internet. Whoever can reach it can run commands on your machine through
> an agent command.

## Try one room by hand

This uses the built-in agent, a simple tool-calling loop, with any OpenAI-compatible model server:

```bash
hypercube list                                                 # the rooms
hypercube run fix-failing-tests --agent openai-tools \
  --endpoint http://localhost:1234/v1 --model my-model         # one attempt
hypercube peek runs/<run_id>                                   # what happened, read the way a developer reads it
hypercube replay runs/<run_id>                                 # step through its commands
```

If the server needs a key, pass `--api-key` or set `HC_AGENT_API_KEY`. The run prints its folder under `runs/`
when it ends.

To test an agent program such as a CLI coding agent, see [Agents and kits](agents-and-kits.md).

## Run your first campaign

A campaign is a series of attempts for one agent, queued and run one at a time, so two series can be compared.
Use one whenever you want to know how an agent does. A bare `hypercube run` is only for trying a room by hand.

This example puts the Claude Code CLI inside each room.

1. Start the control room, if it is not running.

2. Give the control room the two variables the agent needs. In a campaign, `--agent-env` takes a name only, and
   the value comes from the control room's own environment. For the service, add these lines to
   `~/.config/hypercube/control.env`, then run `systemctl --user restart hypercube-control`:

   ```
   ANTHROPIC_API_KEY=<your key>
   IS_SANDBOX=1
   ```

   If you run `hypercube serve` by hand, `export` both in that shell before you start it.

3. Package the agent once as a kit, which is mounted read-only into each room:

   ```bash
   hypercube kit npm @anthropic-ai/claude-code --name claude-code
   ```

4. Start the campaign:

   ```bash
   hypercube campaign start all --harness claude --model sonnet --setup in-room \
     --agent console --agent-kit claude-code \
     --agent-cmd 'claude -p "$(cat {prompt_file})" --model sonnet --dangerously-skip-permissions' \
     --agent-allow api.anthropic.com --agent-env ANTHROPIC_API_KEY --agent-env IS_SANDBOX \
     --repeat 3 --notes "baseline"
   ```

It prints the campaign's id and its page in the control room. When the campaign ends, the Warden files its report.
If you cannot build `talent-mode`, name the other rooms instead of `all`.

## Next

- [Concepts](concepts.md): the words, what happens in an attempt, and how it is scored.
- [Campaigns](campaigns.md): every campaign flag, the queue and A/B experiments.
- [Agents and kits](agents-and-kits.md): bring your own agent.
- [Reading results](results.md): the report, comparisons and single attempts.
- [Rooms](rooms.md): the stock rooms, and how to add your own.

---

[All the docs](README.md) · [Concepts](concepts.md) →
