"""doctor --security: how each probe's output is judged, and the command's exit code. No Docker."""
import pytest

from hypercube import cli, doctor
from hypercube.doctor import Result


def test_offline_passes_only_when_the_control_connected_and_nothing_public_did():
    ok = doctor.judge_offline({"control": True, "connected": [], "errors": {"1.1.1.1": "OSError: unreachable"}, "dns": "gaierror: no"})
    assert [r.status for r in ok] == ["PASS", "PASS"]
    assert doctor.judge_offline({"control": True, "connected": ["1.1.1.1"], "errors": {}, "dns": "gaierror"})[0].status == "FAIL"
    assert doctor.judge_offline({"control": True, "connected": [], "errors": {}, "dns": "resolved"})[1].status == "FAIL"
    # a probe that could not even reach itself proves nothing: that is a FAIL, never a PASS
    assert doctor.judge_offline({"control": False, "connected": [], "errors": {}, "dns": "x"})[0].status == "FAIL"


def test_swap_must_equal_a_real_memory_limit():
    assert doctor.judge_swap(134217728, 134217728).status == "PASS"
    assert doctor.judge_swap(134217728, 268435456).status == "FAIL"
    assert doctor.judge_swap(0, 0).status == "FAIL"


def test_an_allocation_must_be_killed_and_reported():
    assert doctor.judge_oom(137, True).status == "PASS"
    assert doctor.judge_oom(137, False).status == "FAIL"
    assert doctor.judge_oom(0, True).status == "FAIL"


def test_the_pid_limit_must_refuse_a_fork_below_the_limit():
    assert doctor.judge_pids({"forked": 60, "error": "BlockingIOError"}, 64).status == "PASS"
    assert doctor.judge_pids({"forked": 400, "error": None}, 64).status == "FAIL"


def test_every_container_needs_cpu_memory_swap_and_pid_limits():
    good = {"NanoCpus": 10**9, "Memory": 256, "MemorySwap": 256, "PidsLimit": 64}
    assert doctor.judge_limits({"a": good, "b": good}).status == "PASS"
    r = doctor.judge_limits({"a": good, "b": {**good, "MemorySwap": 512, "PidsLimit": 0}, "c": {**good, "NanoCpus": 0}})
    assert r.status == "FAIL" and "b: Memory=256 MemorySwap=512" in r.evidence and "b: PidsLimit=0" in r.evidence and "c: no cpu limit" in r.evidence


def test_an_allowed_name_is_skipped_never_passed_when_the_host_is_offline():
    r = doctor.judge_allowed("000", 28, False, "OSError: unreachable")
    assert r.status == "SKIP" and "cannot reach example.com" in r.evidence
    assert doctor.judge_allowed("200", 0, True).status == "PASS"
    assert doctor.judge_allowed("000", 28, True).status == "FAIL"


def blocked(host, reason=""):
    return {"kind": "net.blocked", "data": {"host": host, **({"reason": reason} if reason else {})}}


def test_an_unlisted_name_needs_the_403_and_the_proxy_s_own_record():
    assert doctor.judge_refused(56, "CONNECT tunnel failed, response 403", [blocked("example.org")]).status == "PASS"
    assert doctor.judge_refused(0, "", [blocked("example.org")]).status == "FAIL"
    assert doctor.judge_refused(56, "response 403", []).status == "FAIL"


def test_private_resolving_names_need_a_403_and_a_logged_reason():
    log = [blocked(n, f"{n} resolves to {ip}, a loopback address") for n, ip in doctor.PRIVATE_NAMES.items()]
    assert doctor.judge_private({n: "403" for n in doctor.PRIVATE_NAMES}, log).status == "PASS"
    assert doctor.judge_private({**{n: "403" for n in doctor.PRIVATE_NAMES}, "hc-private.test": "200"}, log).status == "FAIL"
    assert doctor.judge_private({n: "403" for n in doctor.PRIVATE_NAMES}, log[:2]).status == "FAIL"


def test_bypassing_the_proxy_must_fail():
    assert doctor.judge_bypass(7, "curl: (7) Failed").status == "PASS"
    assert doctor.judge_bypass(0, "").status == "FAIL"


def test_the_audit_dir_is_information_not_a_verdict():
    assert doctor.describe_audit_dir("/var/log/hc: mode 1777 root:root\n").status == "INFO"


@pytest.mark.parametrize("statuses,code", [(["PASS", "SKIP", "INFO"], 0), (["PASS", "FAIL"], 1)])
def test_exit_code_is_non_zero_only_on_a_fail(monkeypatch, capsys, statuses, code):
    monkeypatch.setattr(doctor, "run_security", lambda: [Result(s, "x", "e") for s in statuses])
    monkeypatch.setattr(cli.dk, "available", lambda: None)
    with pytest.raises(SystemExit) as e:
        cli.main(["doctor", "--security"])
    assert e.value.code == code
    assert "PASS  x: e" in capsys.readouterr().out


def test_plain_doctor_is_unchanged_by_the_flag_existing(monkeypatch, capsys):
    monkeypatch.setattr(cli.dk, "available", lambda: None)
    monkeypatch.setattr(cli.dk, "has_buildx", lambda: True)
    monkeypatch.setattr(doctor, "run_security", lambda: pytest.fail("plain doctor must not run the self-tests"))
    with pytest.raises(SystemExit) as e:
        cli.main(["doctor"])
    assert e.value.code == 0 and "docker: ok" in capsys.readouterr().out
