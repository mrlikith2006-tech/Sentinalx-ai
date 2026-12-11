# tests/reports — generated run evidence

`pytest_terminal_summary` in `tests/conftest.py` writes `latest-run.json`
here after every run: revision, Python/platform, environment, seed, and
pass/fail/skip/error counts with duration.

Generated files are gitignored — commit evidence by copying into
`docs/developer/` verification notes or CI artifacts, not by committing
run output.
