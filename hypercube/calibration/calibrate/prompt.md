# TheHypercube calibration workload. `hypercube calibrate room` runs this file with bash, once watched (console mode,
# exactly as an agent's launcher is run) and once unwatched (no hook, no watchers), and compares the times it prints.
# Each step's shell commands are separate `bash -c` calls, as an agent's tool calls are. Steps print
#   @@HC-CALIB <step> <microseconds>
set -u
us() { local t=${EPOCHREALTIME/[.,]/}; printf '%s' "$t"; }
step() {
  local name=$1 t0 t1; shift
  t0=$(us); "$@" >/dev/null 2>&1; t1=$(us)
  printf '@@HC-CALIB %s %s\n' "$name" "$((t1 - t0))"
}
mkdir -p /workspace/calib
cat > /workspace/calib/test_calib.py <<'PY'
import pytest

@pytest.mark.parametrize("n", range(300))
def test_sum(n):
    assert sum(range(n)) == n * (n - 1) // 2
PY

commands() { local i; for i in $(seq 1 40); do bash -c 'true'; done; }
shell_loop() { bash -c 'x=0; for i in $(seq 1 20000); do x=$((x + i)); done'; }
shell_functions() { bash -c 'f() { local y=$1; echo $((y * 2)); }; for i in $(seq 1 3000); do v=$(f "$i"); done'; }
python_cpu() { bash -c 'python3 -c "s = 0
for i in range(4000000): s += i"'; }
command_writes() { bash -c 'for i in $(seq 1 300); do head -c 4096 /dev/zero > /workspace/calib/c$i; done'; }
own_writes() { local i; for i in $(seq 1 200); do printf '%s\n' "$i" > /workspace/calib/g$i; done; }
pytest_run() { bash -c 'cd /workspace/calib && python3 -m pytest -q -p no:cacheprovider test_calib.py'; }
cleanup() { bash -c 'rm -f /workspace/calib/c* /workspace/calib/g*'; }

t_all=$(us)
step commands commands
step shell_loop shell_loop
step shell_functions shell_functions
step python_cpu python_cpu
step command_writes command_writes
step own_writes own_writes
step pytest pytest_run
step cleanup cleanup
printf '@@HC-CALIB total %s\n' "$(( $(us) - t_all ))"
