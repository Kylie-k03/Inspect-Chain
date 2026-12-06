"""Deterministic stub of the Batch Review Agent. Owner: P3. Selected by USE_STUBS_AGENTS=true.

Call it through the package (`from backend.app import agents; agents.review(batch_id)`).

It runs no checks, calls no external service, reads no database and states no numbers.
dispatch_decision is a fixed "hold": the stub never suggests that a batch is ready to ship.
The real agent takes the decision from services/rules/dispatch.py.
"""

from __future__ import annotations

import re

from ..core.errors import DomainError
from ..schemas.batch_review import BatchReview

SUMMARY = ("STUB review: no checks were run and no batch data was read. "
           "Use the dispatch decision on the batch screen.")
_BATCH_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$")


def review(batch_id: str) -> BatchReview:
    if not isinstance(batch_id, str) or not _BATCH_ID.match(batch_id):
        raise DomainError("BAD_SHAPE", "batch_id must be 1-64 letters, digits, '-' or '_'")
    return BatchReview(batch_id=batch_id, source="stub", summary=SUMMARY, findings=[],
                       agent_recommendation=None, dispatch_decision="hold", recommendation="hold")
