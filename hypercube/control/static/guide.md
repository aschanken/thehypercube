# Running a series as a campaign

A **campaign** is one launch: one subject, a list of rooms, a number of attempts per room. Everything it starts
is tied together under one id, which is what makes two series comparable afterwards.

Use a campaign whenever the question is "how does X do", "is X better than Y" or "did the change help". Use a
bare `hypercube run` only to try a single room by hand.

## What a campaign gives you that loose runs do not

- **One page for the series**: progress room by room, a stop button, the console.
- **A report when it ends**: the Warden reads every attempt, judges what the graders could not, and files it.
- **A clean comparison**: the archive compares campaigns of the same subject against each other, and subjects
  against each other, room by room. Loose runs with the same label are lumped together and cannot be told apart
  as series.
- **One at a time**: campaigns queue, so two series never fight over the machine and skew each other's timings.

## Three ways to start one

**From this page.** Open the [Launch bay](#/launch), load a preset or an earlier launch, describe the series to the Operator, or fill the form, and
press launch.

**From a terminal on the machine** (this is the one for scripts and for other Claude sessions):

```
# name the subject: the program (--harness) and the model (--model)
hypercube campaign start all --harness pi --model sonnet \
  --agent-cmd 'pi -p "$(cat {prompt_file})" --model sonnet' \
  --repeat 3 --notes "after the prompt change"

# and, where something else differs, a setup:
hypercube campaign start all --harness locallad --model bonsai-2.5 --setup remote \
  --agent-cmd './run-locallad.sh {prompt_file}' --repeat 3
```

```
# recommended for agent CLIs: the agent inside the room on a recorded terminal (docs/agents-and-kits.md),
# with every model call logged:
hypercube campaign start all --harness locallad --model bonsai-2.5 --setup in-room \
  --agent console --agent-kit locallad --agent-relay 8091 \
  --agent-cmd 'lad --endpoint http://model-host:8091/v1 --prompt-file {prompt_file}' --repeat 3
```

A campaign takes the diagnostics flags of `hypercube run` too: `--diagnose` (or `--checkpoints`, `--phases`,
`--grader-detail`) and `--model-log <model server>`. A console series and a hatch series measure different
things: give them different setups, and compare like with like.

`all` runs every room; name rooms instead to run a few (`calc-web nginx-proxy`). Add `--wait` to block until it
ends and print the result. `hypercube campaign list` and `hypercube campaign status <id>` read them back.

**Over HTTP**, from anything that can reach the control room:

```
curl -s -X POST {BASE}/api/campaigns -H 'content-type: application/json' -d '{
  "subject": {"harness": "pi", "model": "sonnet", "setup": []}, "tasks": ["all"], "repeat": 3,
  "agent": {"adapter": "command", "command": "pi -p \"$(cat {prompt_file})\" --model sonnet"},
  "notes": "after the prompt change"
}'
```

The answer carries the campaign's `id`; `GET {BASE}/api/campaigns/<id>` follows it. `POST
{BASE}/api/campaigns/validate` checks a config without starting anything.

## Making series comparable

1. **Name the subject by its three parts, not by one mashed label.** *Harness* is the program that drives the
   model (`pi`, `claude`, `locallad`), *model* is what is being tested (`haiku`, `bonsai-2.5`), *setup* is
   whatever else is different (`remote`, `low effort`) and is usually empty. The control room reads harness and
   model from the agent command when it names them, so often there is nothing to type. Give them yourself with
   `--harness`, `--model` and `--setup` when the command does not say. Never put a counter, a round or a date in
   a name (`-2`, `r2`, `-nov`): the series is the campaign, and it numbers itself.
2. **Change one thing per series**, and say what in `--notes`. The notes are shown beside the series everywhere.
3. **Run the same rooms.** `all` is the safe choice. A series that skipped rooms can only be compared on the
   rooms both ran.
4. **Repeat at least 3 times** when the difference you are looking for is small. One attempt per room tells you
   whether something works, not how reliably.
5. **Leave `parallel` at 1** if you care about timings or resource figures.
6. **Do not start loose runs under a campaign's label.** They would be counted with the subject but belong to no
   series.

## Is B better than A? Run an experiment, not two campaigns

When the question is whether a change helps (a pull request against main, one prompt against another), start one
**A/B experiment** rather than two campaigns:

```
hypercube ab start all --harness locallad --model bonsai-2.5 --setup mirror \
  --a-cmd './run-locallad.sh {prompt_file} --root main' --a-setup main \
  --b-cmd './run-locallad.sh {prompt_file} --root pr-218' --b-setup pr-218 \
  --repeat 3 --notes "PR 218's remedies make calc-web pass more often"
```

It files each arm as its own campaign (an ordinary series, with its own report), but runs them as one: room by
room and attempt by attempt, A's attempt and B's attempt one after the other, so whatever the machine was doing at
that time (heat, caches, the model server drifting) falls on both arms alike. Two campaigns run one after the other
put all of that on one arm. Give each arm its own setup word: arms that would be filed as the same subject are
refused, because the archive could not tell them apart. `hypercube ab report <id>` gives the archive's comparison
and the statistics only pairing allows (each attempt of A against the attempt of B that ran beside it). Holding,
pausing and a lost model stop and resume both arms together, at the next unfinished attempt of the schedule.

## Your own rooms and presets

Rooms and presets you add are files in `local/rooms/` and `local/presets/`. The [Dock](#/dock) lists them, takes a
dropped or pasted file, and installs a room by proving it in the cube.

```
hypercube room guide                          # the whole method for a room, on one page
hypercube room new parcel-sort --template answer
hypercube room check parcel-sort              # do what NEXT says until it ends with PROVEN

hypercube preset save my-agent <the flags of campaign start>
hypercube preset check my-agent --smoke       # one attempt in room 0, the antechamber
hypercube campaign start --preset my-agent
```

`all` means the stock rooms, so series stay comparable from one machine to the next. `added` means every proven
room of your own; name rooms to mix the two. A campaign refuses a room whose seal is missing or broken.

## Reading the result

- [The archive](#/archive) has four lenses: a floor plan per subject, a matrix of subjects by rooms, the campaigns
  with their reports, and every attempt. To compare, press **A** on one series and **B** on another (several in a
  bay are pooled), then **Compare**: it says whether the difference is signal or within noise, and which traps
  flipped.
- A campaign's page shows its rooms and links to its report.
- A report compares the subject's attempts with every other subject's latest attempt in the same rooms.

## Pausing and picking up again

Hold the cube (the Hold control, or `hypercube pause`) before shutting the control room or the machine down. The
attempt under way finishes and is graded, nothing new starts, and the hold stays through a restart. Release it
(`hypercube resume`) and the campaign carries on from its next unfinished attempt. `hypercube pause --now` cuts
the attempt under way off instead; it is run again from the start, never scored. If the machine goes down without
a pause, the campaign picks itself up once Docker is back.

## For agents working in this repository

If you are a Claude session asked to evaluate, compare or benchmark something with TheHypercube, start a
campaign with `hypercube campaign start` (or the HTTP call above), not a loop of `hypercube run`. Report the
campaign id and its page (`{BASE}/#/campaign/<id>`) back to the person.
