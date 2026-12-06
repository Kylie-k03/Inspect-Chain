"""Buyer re-scan comparison. Owner: P3. Provides rescan.compare() (Section 3.3).

compare lives in outcome.py, not compare.py: a submodule named like the function would
replace it on this package.
"""

from .outcome import compare

__all__ = ["compare"]
