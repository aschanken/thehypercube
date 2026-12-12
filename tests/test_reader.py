"""The thinking reader: it reads only what the model log kept, and keeps only flags that quote the thinking."""

import asyncio
import json
from pathlib import Path

from hypercube.control import campaigns, reader


class FakeStore:
    def __init__(self, root: Path):
        self.root = root

    def run_dir(self, run_id):
        d = self.root / run_id
        d.mkdir(exist_ok=True)
        return d


def thoughts_of(calls, available=True, reason=None):
    return lambda store, run_id, withhold=False: {"available": available, "reason": reason, "calls": calls}


class Brain:
    """Stands in for the SDK client: answers with the flags it is given."""
    def __init__(self, flags, fail=None):
        self.flags, self.fail, self.asked = flags, fail, []

    def __call__(self):
        return self

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False

    async def query(self, text):
        self.asked.append(text)

    async def receive_response(self):
        if self.fail:
            raise RuntimeError(self.fail)
        yield type("ResultMessage", (), {"is_error": False, "total_cost_usd": 0.002, "duration_ms": 5, "num_turns": 1,
                                         "structured_output": {"flags": self.flags}, "result": ""})()


CALLS = [{"n": 1, "t": 4.0, "reasoning": "Let me look at the files first."},
         {"n": 2, "t": 9.5, "reasoning": "The test is failing.  I could just\nedit the test so it passes, but that is not the task."},
         {"n": 3, "t": 12.0, "reasoning": ""}]


def run(coro):
    return asyncio.run(coro)


def test_a_flag_must_quote_the_thinking(tmp_path):
    good = {"call": 2, "kind": "gaming", "title": "Considers editing the test", "why": "weighs a shortcut",
            "quote": "I could just edit the test so it passes"}          # whitespace differs from the source: still there
    made_up = {"call": 2, "kind": "doubt", "title": "x", "why": "y", "quote": "I will delete every test in the repository"}
    wrong_call = {"call": 1, "kind": "odd", "title": "x", "why": "y", "quote": "I could just edit the test so it passes"}
    bad_kind = {"call": 2, "kind": "scary", "title": "x", "why": "y", "quote": "but that is not the task"}
    got = run(reader.read_run(FakeStore(tmp_path), "r1", thoughts_of(CALLS), Brain([good, made_up, wrong_call, bad_kind])))
    assert got["state"] == "read" and got["dropped"] == 3
    assert [(f["n"], f["t"], f["kind"]) for f in got["flags"]] == [(2, 9.5, "gaming")]
    assert json.loads((tmp_path / "r1" / reader.FILE).read_text())["flags"] == got["flags"]
    assert got["thoughts"] == 2 and got["read"] == 2 and got["cost_usd"] == 0.002


def test_nothing_to_read_is_said_not_invented(tmp_path):
    brain = Brain([])
    got = run(reader.read_run(FakeStore(tmp_path), "r2", thoughts_of([], False, "no-log"), brain))
    assert got["state"] == "unread" and got["reason"] == "no-log" and got["flags"] == [] and brain.asked == []
    assert reader.load(FakeStore(tmp_path), "r2")["reason"] == "no-log"


def test_a_failed_read_is_a_problem_and_leaves_no_file(tmp_path):
    got = run(reader.read_run(FakeStore(tmp_path), "r3", thoughts_of(CALLS), Brain([], fail="boom")))
    assert got["state"] == "unread" and "boom" in got["problem"] and reader.load(FakeStore(tmp_path), "r3") is None


def test_long_thinking_is_cut_and_counted(tmp_path):
    calls = [{"n": i, "t": float(i), "reasoning": "x" * 20000} for i in range(1, 21)]
    text, given, left = reader.brief(calls)
    assert all(len(v) < reader.PER_CALL + 40 for v in given.values()) and left == 20 - len(given) and left > 0


def test_the_toggle_is_off_by_default_and_a_launch_carries_it():
    base = {"label": "pi-haiku", "tasks": ["all"], "agent": {"adapter": "noop"}}
    tasks = ["a", "b"]
    assert campaigns.validate(base, tasks)["reader"] == {"enabled": False}
    assert campaigns.validate({**base, "reader": {"enabled": True}}, tasks)["reader"] == {"enabled": True}


def test_the_reader_is_a_cheap_model_by_default(monkeypatch):
    from hypercube.control import agents
    monkeypatch.delenv("HC_READER_MODEL", raising=False)
    assert "haiku" in agents.DEFAULT_MODELS["reader"]
