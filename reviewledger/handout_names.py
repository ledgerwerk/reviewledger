from __future__ import annotations

import re

REVIEW_HANDOUT_GIT_GLOB = (
    "review-[0-9][0-9][0-9][0-9]-v[0-9][0-9][0-9][0-9].md"
)
_REVIEW_HANDOUT_PATTERN = re.compile(r"review-\d{4}-v\d{4}\.md\Z")


def is_review_handout_name(name: str) -> bool:
    return _REVIEW_HANDOUT_PATTERN.fullmatch(name) is not None
