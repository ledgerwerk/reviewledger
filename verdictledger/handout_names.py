from __future__ import annotations

import re

_REVIEW_HANDOUT_PATTERN = re.compile(r"review-\d{4,}-v\d{4,}\.md\Z")


def is_review_handout_name(name: str) -> bool:
    return _REVIEW_HANDOUT_PATTERN.fullmatch(name) is not None
