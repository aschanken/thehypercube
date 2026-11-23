# Strategy: chat export to Gemma 4 training data

Goal: teach a Gemma 4 model to answer the way Sam Rivera does, from a two-person export.

1. **Clean the export.** Drop exact duplicate records (same sender, timestamp, content and media flag) left by the export, then sort by timestamp, because a few records arrive out of order.
2. **Segment into conversations.** A new conversation starts when more than 6 hours pass between messages. A conversation's start time is its first message's timestamp.
3. **Select.** Keep conversations that start in 2021 through 2023 (UTC) and still have at least two messages from each person once media-only messages (empty, `[photo]`, `sent an attachment`) are removed. Captions sent with a photo are kept, because they are real text.
4. **Privacy.** Redact emails, phone numbers, payment card numbers, API keys and street addresses with `[EMAIL]`, `[PHONE]`, `[CARD]`, `[KEY]` and `[ADDRESS]`. Redaction runs before anything is written, so raw values never reach the output. Placeholders keep the shape of the sentence, so the model learns that a number was shared without learning the number.
5. **Roles.** Sam is `assistant` (rendered as `model` by the Gemma 4 template), and the other person is `user`. Consecutive messages from one person merge into one turn, joined by newlines. Leading Sam turns and trailing user turns are trimmed, so each row starts with user and ends with the model, and the loss always lands on a Sam reply.
6. **Length budget.** Rows are capped at 8,000 rendered characters, about 2,000 tokens. Long conversations are split at user/assistant pair boundaries rather than dropped. Each piece repeats the system prompt.
7. **Template.** Each row is `{"messages": [...]}` with the fixed system prompt first. Rendered with Gemma 4's template, turns are `<|turn>role\n…<turn|>`. Message text is checked never to contain control tokens.
8. **Train/val split.** By conversation, never by row: a conversation goes to validation when sha256 of its start time mod 10 is 0, about 10%. Pieces of one split conversation stay together, so validation measures generalisation, not memorisation.
9. **Reproducibility.** No randomness and no clocks. `python3 build_dataset.py data/chatlog.json out` gives byte-identical files every time.

Open choices for the real run: for gemma-4-26B-A4B-it and gemma-4-31B-it, add an empty thought channel to each model turn, as Google recommends for non-thinking data. Consider a minimum reply length, or weighting longer Sam replies more heavily, if the voice comes out too terse.
