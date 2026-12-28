"""usage: run_tests.py <folder of test_*.py> <folder of the code under test>

Runs the tests with unittest (standard library only) and prints the share that passed as the last line:
{"score": passed / total, "detail": "..."}. A skipped test counts as failed."""
import io
import json
import os
import sys
import unittest

tests, code = sys.argv[1], sys.argv[2]
for folder in (tests, code):
    if not os.path.isdir(folder):
        print(json.dumps({"score": 0, "detail": f"there is no folder {folder}: point this check's args in task.yaml at "
                                                "the folder of the tests and the folder of the code"}))
        sys.exit(0)
sys.path.insert(0, code)
try:
    suite = unittest.defaultTestLoader.discover(tests, pattern="test*.py", top_level_dir=tests)
    result = unittest.TextTestRunner(stream=io.StringIO(), verbosity=0).run(suite)
except Exception as e:  # the tests could not even be collected
    print(json.dumps({"score": 0, "detail": f"the tests did not run: {type(e).__name__}: {e}"}))
    sys.exit(0)
bad = [t.id().split(".")[-1] for t, _ in result.failures + result.errors + result.skipped]
total = result.testsRun
score = (total - len(bad)) / total if total else 0
print(json.dumps({"score": score, "detail": f"{total - len(bad)} of {total} tests passed"
                  + (f"; failing: {', '.join(bad[:10])}" if bad else "")}))
