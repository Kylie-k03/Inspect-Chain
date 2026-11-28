"""Real rules service (facade). Owner: P2. Selected when USE_STUBS_RULES=false.

Shipped: apply and pinned_rule_set (Task 6), dispatch_decision (Task 7).
"""

from __future__ import annotations

from .dispatch import dispatch_decision  # noqa: F401
from .engine import apply  # noqa: F401
from .store import pinned_rule_set  # noqa: F401
