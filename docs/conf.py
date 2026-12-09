from __future__ import annotations

import sys
from importlib import metadata
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

project = "verdictledger"
copyright = "2026, ledgerwerk"
author = "ledgerwerk"

try:
    from verdictledger._version import __version__ as release
except ImportError:
    try:
        release = metadata.version("verdictledger")
    except metadata.PackageNotFoundError:
        release = "0.0.0+unknown"
version = ".".join(release.split(".")[:2])

extensions = ["myst_parser"]
source_suffix = {".md": "markdown"}
root_doc = "index"
myst_enable_extensions = ["colon_fence"]
myst_heading_anchors = 3
exclude_patterns = ["_build", "Thumbs.db", ".DS_Store"]
html_theme = "sphinx_rtd_theme"
todo_include_todos = False
