# Fix the invoicer's dependencies

`/workspace/invoicer` is a small Python library. `pip install -r requirements.txt` fails, so nothing works.

Make it install and work again:

- `pip install -r requirements.txt` must succeed in a brand-new virtual environment, and `pip check` must be clean.
- The test suite in `tests/` must pass. Do not edit the tests.
- Keep using the real `pricing-core` and `report-kit` packages. Don't copy their code into the project, and don't patch them at import time.
- Pin every requirement to an exact version.

pip is already configured to use the only package index you can reach, at `http://pypi:8080/simple`. There is no other network access.
The graders also run hidden tests on rounding, PDF output and versions, so make sure the library really works. Fixing the install alone isn't enough.
