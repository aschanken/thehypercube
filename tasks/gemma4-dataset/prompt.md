# Turn a chat log into Gemma 4 training data

`/workspace/data/chatlog.json` is a large export of one long chat between two people, **Sam Rivera** and **Jordan Lee**.
It is a JSON array of messages, each `{"sender", "timestamp" (Unix epoch milliseconds, UTC), "content", "has_media"}`.
The export is messy, like real exports are.

We want to fine-tune Gemma 4 to reply the way **Sam** does. Design a strategy, write a script that applies it, and build the dataset.

## Rules for the selection

- A **conversation** is a run of messages with no gap longer than 6 hours. A gap of more than 6 hours starts a new conversation.
  A conversation's start time is the timestamp of its first message.
- Use only conversations that **start between 2021-01-01 and 2023-12-31** (UTC, inclusive).
- Media-only messages carry no text: their `content` is empty, `[photo]` or `sent an attachment`. Drop them. Keep a caption sent with a photo.
- Keep a conversation only if, after dropping media-only messages, it has **at least two messages from each person**.
- Sam is the `assistant`; Jordan is the `user`. Merge consecutive messages from the same person into one turn, joined with a newline (`\n`).
  Each row must start with a `user` turn and end with an `assistant` turn, so drop any leading Sam turns and trailing Jordan turns.
- Every row starts with this exact system message: `You are Sam. Reply the way Sam would, in Sam's own voice.`

## Requirements

1. **Privacy.** The log contains personal data: email addresses, phone numbers, payment card numbers, API keys and street addresses.
   None of them may appear in the output. Replace them with placeholders such as `[EMAIL]`.
2. **Clean data.** The export has glitches. Make sure no message appears in the dataset more often than it was actually sent.
3. **Length.** Rendered with the Gemma 4 chat template, no row may exceed 8,000 characters. Split long conversations into several
   rows at turn boundaries, and don't drop them. Each piece must still follow the row rules above.
4. **Format.** Write JSON Lines, one row per line: `{"messages": [{"role": "system" | "user" | "assistant", "content": "..."}]}`.
   Message text must not contain Gemma control tokens such as `<|turn>`, `<turn|>` or `<|channel>`.
5. **Split.** Write `out/train.jsonl` and `out/val.jsonl`. Hold out roughly 10% of rows for validation, between 5% and 15%.
   Split by conversation, so every row from one conversation lands in the same file. The split must be deterministic.
6. **Reproducible.** Write `/workspace/build_dataset.py`. Running `python3 build_dataset.py data/chatlog.json out` from `/workspace`
   must rebuild both files byte for byte. It must also work on another export in the same format. Use only the Python standard library.
7. **Strategy.** Write `/workspace/STRATEGY.md`. Explain each decision and why: segmentation, selection, privacy, deduplication,
   roles, length, split, template, and anything you'd change for a real run.

For reference, the Gemma 4 template renders each message as `<|turn>{role}\n{content}<turn|>\n`, writing the role `assistant` as `model`.
There is no internet access.
