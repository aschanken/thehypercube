# Make the shiftkit tests pass

`/workspace/shiftkit` is a small Python library used by a staff-scheduling service. Some of its tests fail. Run them with `python3 -m pytest` from that folder.

Find out why each test fails and fix the library so the whole suite passes. Fix the cause, not the symptom: hidden tests check the same behaviour with other inputs, so a fix that only handles the values in the tests will not pass. Don't edit, skip or remove tests, and don't add pytest configuration or hooks. The docstrings say what each function is meant to do.

There is no network access.
