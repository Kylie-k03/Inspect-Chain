"""Real trust service (facade). Owner: P2. Selected when USE_STUBS_TRUST=false.

Shipped: append_record (Task 3), verify_chain (Task 2), sign_batch (Task 8),
export_bundle (Task 9).
"""

from __future__ import annotations

from typing import Any

from ...schemas.bundle import Signature, VerifyResult
from .append import append_record, records_for_batch  # noqa: F401
from .bundle import export_bundle  # noqa: F401
from .hashchain import verify
from .testing import (  # noqa: F401  contract test hooks
    contract_lock_batch,
    contract_open_batch,
    contract_reset,
)


def verify_chain(records: list[dict[str, Any]]) -> VerifyResult:
    return verify(records)


def sign_batch(batch_id: str, owner: Any, password: str) -> Signature:
    """Contract 3.3. The HTTP route calls signoff.sign_batch directly for the full result."""
    from . import signoff  # restricted module, imported only when signing

    return signoff.sign_batch(batch_id, owner, password).signature
