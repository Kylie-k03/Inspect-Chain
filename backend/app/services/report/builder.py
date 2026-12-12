"""Audit report. Owner: P3. P3 Tasks 1-3.

build(batch_id) -> Path          contract 3.3, called by P2 AFTER the signing commit (C-039)

Page 1 (summary, dispatch decision, rule results, integrity) is rendered from the SIGNED
manifest (signatures.manifest_json), never from a fresh recount, so it always shows what the
owner signed. Before rendering, the stored manifest and the pinned rule set are re-hashed and
compared with the signature's covers, and the stored records are re-chained and compared with
the signed root; any mismatch is VERIFY_FAILED.

The later sections come from those same signed records: defect cards (cards.py, overlays.py),
charts (charts.py), clean-batch evidence, the gallery, the AQL block and the mid-shift alerts
(evidence.py). Photos and heatmaps are P1's working files on this server, shown only when their
hash matches the record; a missing one is a placeholder and a flag, never a failed report.

Output, both under <DATA_DIR>/reports/<unit_id>/:
    <batch_id>.html     always written; the HTML is deterministic (no clock; the random gallery
                        uses the seed stored in the reports row)
    <batch_id>.pdf      printed from the HTML by headless Edge / Chrome (pdf.py) when available
build() returns the PDF path, or the HTML path when no PDF could be made; the reports row
records which renderer ran ("edge-headless", "chrome-headless", ... or "html").
jinja2, segno and Pillow are imported inside functions, so stub mode and app start-up never need them.
"""

from __future__ import annotations

import json
import re
from decimal import Decimal
from pathlib import Path
from typing import Any

from sqlalchemy import select

from ...config import get_settings
from ...core.errors import DomainError
from ...db.models_buyer import ReportRow
from ...db.models_core import Batch, SignatureRow
from ...db.session import SessionLocal, WriteSession
from ...schemas.common import utc_now_ms
from ...schemas.rule_set import Rule, RuleSet
from ..rules.dispatch import pct
from ..rules.store import pinned_rule_set  # the real store: the rules stub would print fake rules
from ..trust.append import records_for_batch
from ..trust.canonical import canonical_sha256
from ..trust.hashchain import verify as verify_chain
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


def report_path(unit_id: str, batch_id: str, suffix: str = ".html") -> Path:
    """Where build() writes the report: <DATA_DIR>/reports/<unit_id>/<batch_id>.html (or .pdf)."""
    if not all(isinstance(v, str) and _SAFE_ID.match(v) for v in (unit_id, batch_id)):
        raise DomainError("BAD_SHAPE", "unit_id and batch_id cannot be used in a file path")
    if suffix not in (".html", ".pdf"):
        raise DomainError("BAD_SHAPE", "a report is .html or .pdf")
    return get_settings().DATA_DIR / "reports" / unit_id / f"{batch_id}{suffix}"


def verifier_url(root: str, fingerprint: str) -> str:
    """C-044 link that pre-fills the buyer's copy of the root and key fingerprint."""
    if not _ROOT.match(root) or not _FP.match(fingerprint):
        raise DomainError("BAD_SHAPE", "root must be 64 lower-case hex and fingerprint 16 upper-case hex")
    s = get_settings()
    page = s.VERIFIER_URL.strip() or f"{s.PUBLIC_BASE_URL.rstrip('/')}/verifier/index.html"  # R-24
    return f"{page.split('#', 1)[0]}#root={root}&fp={fingerprint}"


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
                signed_at: str, sections: dict[str, Any] | None = None) -> str:
    """Pure function: the report as HTML from a signed manifest and its rule set. `sections`
    (from report_sections()) adds the cards, charts, evidence, gallery and alerts; without it
    the result is page 1 only."""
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
        s=sections,
        aql_status=AQL_STATUS,
    )


AQL_STATUS = {"not_configured": "No AQL sampling plan is configured for this unit.",
              "invalid_plan": "The configured AQL plan file is not valid, so no AQL result is shown.",
              "lot_not_covered": "The AQL plan has no row for this lot size."}


def report_sections(batch: Batch, manifest: dict[str, Any], records: list[dict[str, Any]],
                    seed: int) -> dict[str, Any]:
    """Everything after page 1, computed from the signed records (no writes)."""
    from . import cards, charts, evidence

    card_list, total_fails = cards.defect_cards(batch, records)
    return {
        "file_uploads": [r["serial_id"] for r in records if r["camera_id"].startswith("source=file ")],
        "cards": card_list,
        "total_fails": total_fails,
        "max_cards": cards.MAX_CARDS,
        "mix_svg": charts.defect_mix_svg(manifest.get("defect_mix") or {}),
        "hourly_svg": charts.hourly_svg(records),
        "evidence": evidence.evidence(batch, manifest, records),
        "gallery": evidence.gallery(batch, records, seed),
        "alerts": evidence.mid_shift_alerts(batch, records),
    }


def _seed_for(unit_id: str, batch_id: str, manifest_sha: str) -> tuple[int, ReportRow | None]:
    """The stored gallery seed of this batch's report, or the default from the manifest hash."""
    from .evidence import gallery_seed

    with SessionLocal() as s:
        row = s.scalar(select(ReportRow).where(ReportRow.unit_id == unit_id, ReportRow.batch_id == batch_id)
                       .order_by(ReportRow.id.desc()))
        if row is not None and row.manifest_sha256 == manifest_sha:
            s.expunge(row)
            return row.gallery_seed, row
    return gallery_seed(manifest_sha), None


def _record(unit_id: str, batch_id: str, manifest_sha: str, seed: int, renderer: str, path: Path) -> None:
    with WriteSession.begin() as s:
        row = s.scalar(select(ReportRow).where(ReportRow.unit_id == unit_id, ReportRow.batch_id == batch_id)
                       .order_by(ReportRow.id.desc()))
        if row is None:
            row = ReportRow(unit_id=unit_id, batch_id=batch_id, created_at=utc_now_ms())
            s.add(row)
        row.manifest_sha256, row.gallery_seed, row.renderer = manifest_sha, seed, renderer
        row.path = path.relative_to(get_settings().DATA_DIR).as_posix()


def build(batch_id: str) -> Path:
    """Render a signed batch's report; return the PDF path, or the HTML path if no PDF was made."""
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
        records = records_for_batch(batch_id, s)
        s.expunge(batch)

    manifest_sha = canonical_sha256(manifest)
    if manifest_sha != covers["manifest"]:
        raise DomainError("VERIFY_FAILED", "the stored report manifest does not match the signature")
    rules = pinned_rule_set(batch_id)
    if rules is None or canonical_sha256(rules.model_dump(mode="json")) != covers["rules"]:
        raise DomainError("VERIFY_FAILED", "the pinned rule set does not match the signature")
    chain = verify_chain(records)
    if not chain.ok or chain.tip != covers["root"]:
        raise DomainError("VERIFY_FAILED", "the stored records do not match the signed root")

    seed, _ = _seed_for(unit_id, batch_id, manifest_sha)
    html = render_page(manifest, rules, covers["root"], fingerprint, signed_at,
                       report_sections(batch, manifest, records, seed))
    html_path = report_path(unit_id, batch_id)
    html_path.parent.mkdir(parents=True, exist_ok=True)
    html_path.write_bytes(html.encode("utf-8"))

    from .pdf import render

    pdf_path = report_path(unit_id, batch_id, ".pdf")
    renderer = render(html_path, pdf_path)
    if renderer is None:
        pdf_path.unlink(missing_ok=True)  # never serve a PDF left over from an earlier build
    out = pdf_path if renderer else html_path
    _record(unit_id, batch_id, manifest_sha, seed, renderer or "html", out)
    return out
