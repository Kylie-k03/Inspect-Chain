"""Real trust service (facade). Owner: P2. Selected when USE_STUBS_TRUST=false.

Shipped so far: append_record (Task 3), verify_chain (Task 2).
Still to come: sign_batch (Task 8), export_bundle (Task 9). Until then the switch reports
NOT_IMPLEMENTED for them; keep USE_STUBS_TRUST=true if you need the stub versions.
"""

from __future__ import annotations

from typing import Any

from ...schemas.bundle import VerifyResult
from .append import append_record, records_for_batch  # noqa: F401
from .hashchain import verify
from .testing import (  # noqa: F401  contract test hooks
    contract_lock_batch,
    contract_open_batch,
    contract_reset,
)


def verify_chain(records: list[dict[str, Any]]) -> VerifyResult:
    return verify(records)
