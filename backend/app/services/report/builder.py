"""Audit report, page 1: summary, dispatch decision, rule results. Owner: P3. P3 Task 1.

build(batch_id) -> Path          contract 3.3, called by P2 AFTER the signing commit (C-039)

The page is rendered from the SIGNED manifest (signatures.manifest_json), never from a fresh
recount, so it always shows what the owner signed. Before rendering, the stored manifest and
the pinned rule set are re-hashed and compared with the signature's covers; a mismatch is
VERIFY_FAILED. Every number on the page comes from that manifest.

Until the PDF step (Task 3) the result is an HTML file:
    <DATA_DIR>/reports/<unit_id>/<batch_id>.html
Rendering is deterministic (no clock, no randomness): two builds give identical bytes.
jinja2 and segno are imported inside functions, so stub mode and app start-up never need them.
"""

from __future__ import annotations

import json
import re
from decimal import Decimal
from pathlib import Path
from typing import Any

from ...config import get_settings
from ...core.errors import DomainError
from ...db.models_core import Batch, SignatureRow
from ...db.session import SessionLocal
from ...schemas.rule_set import Rule, RuleSet
from ..rules.dispatch import pct
from ..rules.store import pinned_rule_set  # the real store: the rules stub would print fake rules
from ..trust.canonical import canonical_sha256
from ..trust.keys import format_fingerprint

TEMPLATES = Path(__file__).resolve().parent / "templates"
SIGNED_STATUSES = ("signed", "amended")
REQUIRED = ("batch_id", "lot_id", "batch_size", "scanned", "coverage", "pass", "fail",
            "unsure_resolved", "overrides", "defect_rate", "defect_mix", "dispatch", "flags",
            "rule_set_version", "rules_sha256", "model_version", "threshold_pass", "threshold_unsure",
            "threshold_status", "generator")
_SAFE_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$")
_ROOT = re.compile(r"^[0-9a-f]{64}$")
_FP = re.compile(r"^[0-9A-F]{16}$")

DECISIONS = {"ready": "READY TO DISPATCH", "hold": "HOLD", "re_inspect": "RE-INSPECT"}
ACTIONS = {"reject": "reject", "flag": "hold for review", "accept": "accept"}
FLAG_LABELS = {
    "DUPLICATE_IMAGE": "Repeated photo (same image hash as another scan)",
    "LOT_CARD_UNREADABLE": "Lot card could not be read",
    "LOT_CARD_MISMATCH": "Lot card shows a different lot",
    "ALIGNMENT_FAILED": "Item could not be aligned to the template",
    "RULE_FLAG": "Item flagged by a buyer rule for review",
}


def report_path(unit_id: str, batch_id: str) -> Path:
    """Where build() writes page 1: <DATA_DIR>/reports/<unit_id>/<batch_id>.html."""
    if not all(isinstance(v, str) and _SAFE_ID.match(v) for v in (unit_id, batch_id)):
        raise DomainError("BAD_SHAPE", "unit_id and batch_id cannot be used in a file path")
    return get_settings().DATA_DIR / "reports" / unit_id / f"{batch_id}.html"


def verifier_url(root: str, fingerprint: str) -> str:
    """C-044 link that pre-fills the buyer's copy of the root and key fingerprint."""
    if not _ROOT.match(root) or not _FP.match(fingerprint):
        raise DomainError("BAD_SHAPE", "root must be 64 lower-case hex and fingerprint 16 upper-case hex")
    base = get_settings().PUBLIC_BASE_URL.rstrip("/")  # R-24: a VERIFIER_URL setting is requested
    return f"{base}/verifier/index.html#root={root}&fp={fingerprint}"


def _pct(six_dec: str) -> str:
    return pct(Decimal(six_dec))


def _limit(rule: Rule) -> str:
    parts = []
    if rule.max_area_pct is not None:
        parts.append(f"area up to {_pct_of_roi(rule.max_area_pct)} of the inspection region")
    if rule.max_count is not None:
        parts.append(f"at most {rule.max_count} per item")
    return "; ".join(parts) or "any size"


def _pct_of_roi(six_dec: str) -> str:
    return f"{Decimal(six_dec).normalize():f}%"


def _qr_svg(url: str) -> str:
    import segno

    return segno.make(url, error="m").svg_inline(scale=3, border=2, title="Verifier link")


def render_page(manifest: dict[str, Any], rules: RuleSet, root: str, fingerprint: str,
                signed_at: str) -> str:
    """Pure function: page 1 as HTML from a signed manifest and its rule set."""
    from jinja2 import Environment, FileSystemLoader, StrictUndefined

    missing = [f for f in REQUIRED if f not in manifest]
    if missing:
        raise DomainError("BAD_SHAPE", "the signed manifest has no report numbers (was it signed with "
                          "the report stub?)", {"missing": missing})
    url = verifier_url(root, fingerprint)
    env = Environment(loader=FileSystemLoader(TEMPLATES), autoescape=True, undefined=StrictUndefined,
                      keep_trailing_newline=True)
    ruled = {r.defect_type for r in rules.rules}
    return env.get_template("report.html").render(
        m=manifest,
        rules=rules.rules,
        other_defects=sorted((t, n) for t, n in manifest["defect_mix"].items() if t not in ruled),
        decision_label=DECISIONS[manifest["dispatch"]["decision"]],
        signed_at=signed_at,
        root=root,
        fingerprint_grouped=format_fingerprint(fingerprint),
        manifest_sha256=canonical_sha256(manifest),
        verifier_url=url,
        qr_svg=_qr_svg(url),
        pct=_pct,
        action_label=lambda a: ACTIONS.get(a, a),
        limit_label=_limit,
        flag_label=lambda c: FLAG_LABELS.get(c, c),
    )


def build(batch_id: str) -> Path:
    """Render page 1 of a signed batch's report and return the HTML file's path."""
    if not isinstance(batch_id, str) or not _SAFE_ID.match(batch_id):
        raise DomainError("BAD_SHAPE", "batch_id must be 1-64 letters, digits, '-' or '_'")
    with SessionLocal() as s:
        batch = s.get(Batch, batch_id)
        if batch is None:
            raise DomainError("NOT_FOUND", f"batch {batch_id} not found")
        sig = s.get(SignatureRow, batch_id)
        if batch.status not in SIGNED_STATUSES or sig is None:
            raise DomainError("BAD_TRANSITION", f"batch {batch_id} is {batch.status}: a report is built "
                              "only for a signed batch", {"status": batch.status})
        unit_id = batch.unit_id
        manifest = json.loads(sig.manifest_json)
        covers = json.loads(sig.covers_json)
        fingerprint, signed_at = sig.fingerprint, sig.signed_at

    if canonical_sha256(manifest) != covers["manifest"]:
        raise DomainError("VERIFY_FAILED", "the stored report manifest does not match the signature")
    rules = pinned_rule_set(batch_id)
    if rules is None or canonical_sha256(rules.model_dump(mode="json")) != covers["rules"]:
        raise DomainError("VERIFY_FAILED", "the pinned rule set does not match the signature")

    path = report_path(unit_id, batch_id)
    html = render_page(manifest, rules, covers["root"], fingerprint, signed_at)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(html.encode("utf-8"))
    return path
