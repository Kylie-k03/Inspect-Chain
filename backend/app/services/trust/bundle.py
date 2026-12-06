"""Signed bundle export. Owner: P2. P2 Task 9.

build_bundle(batch_id) -> dict      the bundle.json the static verifier loads (contract C-017)
export_bundle(batch_id) -> Path     writes <DATA_DIR>/bundles/<batch_id>/bundle.json + bundle.zip

Everything comes from what was signed: records exactly as hashed (record_json), the stored
signature, the stored report manifest (byte-identical to what covers.manifest hashes), and the
pinned rule set (hash-checked). The bundle is re-verified before it is written: a bundle that
would not pass the verifier is never exported.

bundle.zip holds bundle.json plus the separate files of blueprint 17.3 (manifest, records,
signature, rules, report_manifest, rescan_config, amendments) and a README. Its entries have
fixed timestamps, so the same batch always gives the same zip.
"""

from __future__ import annotations

import io
import json
import math
import zipfile
from decimal import Decimal
from pathlib import Path
from typing import Any

from ...config import get_settings
from ...core.errors import DomainError
from ...db.models_core import Amendment, Batch, RuleSetRow, SignatureRow
from ...db.session import SessionLocal
from ...schemas.bundle import Bundle, BundleManifest
from ...schemas.common import fmt6
from ...schemas.report_manifest import rescan_parameters
from .append import records_for_batch
from .bundle_verify import verify_bundle

ZIP_DATE = (1980, 1, 1, 0, 0, 0)


def shipped_score_summary(records: list[dict[str, Any]]) -> dict[str, Any]:
    """count, median and nearest-rank 95th percentile of FINAL-PASS scores (contract C-012).
    The buyer re-scan compares with the shipped population, not with the whole batch."""
    scores = sorted(Decimal(r["detector_score"]) for r in records if r["final_verdict"] == "pass")
    if not scores:
        return {"count": 0, "median": None, "p95": None}
    mid = len(scores) // 2
    median = scores[mid] if len(scores) % 2 else (scores[mid - 1] + scores[mid]) / 2
    p95 = scores[math.ceil(Decimal("0.95") * len(scores)) - 1]
    return {"count": len(scores), "median": fmt6(median), "p95": fmt6(p95)}


def build_bundle(batch_id: str) -> dict[str, Any]:
    settings = get_settings()
    with SessionLocal() as s:
        b = s.get(Batch, batch_id)
        if b is None:
            raise DomainError("NOT_FOUND", f"batch {batch_id} does not exist")
        if b.status not in ("signed", "amended"):
            raise DomainError("BAD_TRANSITION", "only a signed batch can be exported",
                              {"status": b.status})
        sig_row = s.get(SignatureRow, batch_id)
        rs_row = s.get(RuleSetRow, b.rule_set_id) if b.rule_set_id else None
        if sig_row is None or rs_row is None:
            raise DomainError("VERIFY_FAILED", "the batch is missing its signature or rule set")
        records = records_for_batch(batch_id, s)
        amendments = [{"record": json.loads(a.record_json), "record_hash": a.record_hash,
                       "signature": a.signature, "fingerprint": a.fingerprint}
                      for a in s.query(Amendment).filter(Amendment.batch_id == batch_id)
                      .order_by(Amendment.seq)]

    report_manifest = json.loads(sig_row.manifest_json)
    p0, alpha = rescan_parameters(report_manifest, settings)  # signed values (R-31), else settings
    signature = {"algorithm": sig_row.algorithm, "public_key": sig_row.public_key,
                 "fingerprint": sig_row.fingerprint, "value": sig_row.value,
                 "covers": json.loads(sig_row.covers_json), "signed_at": sig_row.signed_at}
    bundle = Bundle(
        manifest=BundleManifest(batch_id=batch_id, lot_id=b.lot_id, record_count=len(records),
                                key_fingerprint=sig_row.fingerprint, images_included=False),
        records=records,
        signature=signature,
        rules=json.loads(rs_row.rule_set_json),
        report_manifest=report_manifest,
        review=None,  # P3's review output is advisory and not signed; added when P3 stores it
        rescan_config={
            "model_version": b.model_version, "threshold_pass": b.threshold_pass,
            "threshold_unsure": b.threshold_unsure, "rule_set_version": b.rule_set_version,
            "p0": p0, "alpha": alpha, "shipped_scores": shipped_score_summary(records),
        },
        amendments=amendments,
    ).model_dump(mode="json")

    check = verify_bundle(bundle, buyer_root=b.chain_tip)
    if not check.ok:
        failed = [c.detail for c in check.checks if c.status == "fail"]
        raise DomainError("VERIFY_FAILED", "the stored batch does not verify; nothing exported",
                          {"failed": failed})
    return bundle


README = """Inspect Chain signed bundle: batch {batch_id}, lot {lot_id}

How to check it (no account, no server):
1. Open the Inspect Chain verifier page (verifier/index.html) in a browser.
2. Drop bundle.json onto it.
3. Paste the root hash and key fingerprint from the sign-off message you received.
   Root hash:        {root}
   Key fingerprint:  {fingerprint}
   (These two lines come from inside this bundle; the copy in YOUR message is the one to trust.)

"Records Intact" means the records are unchanged since the owner signed them. It does not
certify the goods. Image files are not included in this bundle.
"""


def _zip_bytes(bundle: dict[str, Any]) -> bytes:
    dump = lambda obj: (json.dumps(obj, indent=2, ensure_ascii=False, sort_keys=True) + "\n").encode()  # noqa: E731
    files = {
        "bundle.json": dump(bundle),
        "manifest.json": dump(bundle["manifest"]),
        "records.json": dump(bundle["records"]),
        "signature.json": dump(bundle["signature"]),
        "rules.json": dump(bundle["rules"]),
        "report_manifest.json": dump(bundle["report_manifest"]),
        "rescan_config.json": dump(bundle["rescan_config"]),
        "amendments.json": dump(bundle["amendments"]),
        "README.txt": README.format(
            batch_id=bundle["manifest"]["batch_id"], lot_id=bundle["manifest"]["lot_id"],
            root=bundle["signature"]["covers"]["root"],
            fingerprint=bundle["signature"]["fingerprint"]).encode(),
    }
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for name, data in files.items():
            info = zipfile.ZipInfo(name, date_time=ZIP_DATE)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o644 << 16
            z.writestr(info, data)
    return buf.getvalue()


def export_bundle(batch_id: str, out_dir: Path | None = None) -> Path:
    """Write bundle.json and bundle.zip; return the folder."""
    bundle = build_bundle(batch_id)
    out = out_dir or get_settings().DATA_DIR / "bundles" / batch_id
    out.mkdir(parents=True, exist_ok=True)
    (out / "bundle.json").write_text(
        json.dumps(bundle, indent=2, ensure_ascii=False, sort_keys=True) + "\n",
        encoding="utf-8", newline="\n")
    (out / "bundle.zip").write_bytes(_zip_bytes(bundle))
    return out
