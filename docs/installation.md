# Installation

## Requirements

Reviewledger requires Python 3.10 or later and Git. The package installs
Ledgercore as a required dependency. The optional Taskledger integration is
installed separately.

## Install the CLI

```bash
python -m pip install reviewledger
reviewledger --help
```

To resolve goals from Taskledger tasks and plans, install the optional extra:

```bash
python -m pip install "reviewledger[taskledger]"
```

Without that extra, use an inline goal, a goal file, or an explicit generic
review. See {doc}`taskledger-integration` for the dependency boundary and goal
selection rules.

## Install the agent skill

The repository contains the skill at `skills/reviewledger/SKILL.md`. When
installed from a wheel that includes the skill, a Python harness can locate the
resource with:

```python
from importlib.resources import files

skill = files("reviewledger").joinpath("skills/reviewledger/SKILL.md")
print(skill)
```

Use the harness's normal skill installation mechanism to copy or link that file.
The skill provides review procedure and formatting guidance. It does not
replace the CLI or cause Reviewledger to perform review reasoning.

## Development installation

From a source checkout, install the development and documentation dependencies:

```bash
python -m pip install -e ".[dev,docs]"
```

Supported package metadata starts at Python 3.10. Consult the release workflow
for the interpreter versions exercised by a particular release.
