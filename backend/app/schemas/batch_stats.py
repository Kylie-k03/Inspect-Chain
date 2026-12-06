"""BatchStats: one quality-history row per imported batch. Owner: P3 (P3 Task 9).

Returned by history.import_bundle(path) (contract 3.3). Built from a bundle that passed
verify_bundle(), upserted by (batch_id, bundle_sha256). Counts are ints and come from final
verdicts; rates are six-decimal fractions. `seeded` has no default: every row must say
whether it is seeded data, so charts and tables can label it.
"""

from __future__ import annotations

from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field

from .common import Sha256Hex, SixDec, UtcTimestamp

Count = Annotated[int, Field(ge=0, le=2**53 - 1)]


class BatchStats(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, populate_by_name=True)

    batch_id: str = Field(min_length=1, max_length=64)
    lot_id: str
    product_id: str | None
    bundle_sha256: Sha256Hex  # sha256 of the imported bundle.json bytes
    root: Sha256Hex  # signed chain root
    key_fingerprint: str
    signed_at: UtcTimestamp

    scanned: Count
    pass_: Count = Field(alias="pass")
    fail: Count
    unsure_resolved: Count
    defect_rate: SixDec | None  # None only when nothing was scanned
    defect_mix: dict[str, Count]  # FAIL items per defect type

    model_version: str  # chart annotations: model and rule changes
    rule_set_version: str | None
    rules_sha256: Sha256Hex

    seeded: bool
