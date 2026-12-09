# Development and release checks

From the repository root, install the project and its development/documentation
extras:

```bash
python -m pip install -e ".[dev,docs]"
```

Run the local checks:

```bash
pytest -q
ruff check .
mypy verdictledger
python -m sphinx -W --keep-going -b html docs docs/_build/html
```

A release build also uses:

The development extra requires Twine 7 or later because built artifacts use
Core Metadata 2.5.

```bash
python -m build
python -m twine check dist/*
```

Build and inspect artifacts in a clean worktree. Install the wheel into a
fresh virtual environment rather than testing only the source checkout:

```bash
python -m venv /tmp/verdictledger-wheel-smoke
/tmp/verdictledger-wheel-smoke/bin/python -m pip install dist/verdictledger-*.whl
/tmp/verdictledger-wheel-smoke/bin/verdictledger --help
/tmp/verdictledger-wheel-smoke/bin/python -c '
from importlib.resources import files
assert files("verdictledger").joinpath("skills/verdictledger/SKILL.md").is_file()
'
```

The skill resource assertion applies to release artifacts that include the
packaged skill. Run supported-Python checks and verify wheel and source
distribution contents separately. A release must have the intended version
and pass the project release gate before tagging or publication.
