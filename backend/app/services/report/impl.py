"""Real report service (facade). Owner: P3. Selected when USE_STUBS_REPORT=false.

Call it through the package (`from backend.app.services import report`), never directly.

Shipped: manifest (Task 1, manifest_builder.py) and build (Task 1 page 1, builder.py; it
returns an HTML file until the PDF step in Task 3).
"""

from __future__ import annotations

from .builder import build  # noqa: F401
from .manifest_builder import manifest  # noqa: F401
