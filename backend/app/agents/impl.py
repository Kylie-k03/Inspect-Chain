"""Real agents (facade). Owner: P3. Selected when USE_STUBS_AGENTS=false.

Call it through the package (`from backend.app import agents; agents.review(batch_id)`).

Shipped: review (Task 5, batch_review.py). There is deliberately no agents/review.py: the
package defines a function `review`, and a submodule of that name would replace it.
"""

from __future__ import annotations

from .batch_review import review  # noqa: F401
