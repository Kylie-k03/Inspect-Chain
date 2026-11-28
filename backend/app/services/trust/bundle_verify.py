"""Verify a signed bundle in Python: the same checks as verifier/src/verify.js. Owner: P2.

Safe for anyone to import (no private key). P3's history importer must refuse any bundle for
which verify_bundle(...).ok is False. tests/p2/test_verifier.py runs both implementations on
the same bundles and requires identical check ids, statuses, failed index and label.

Every hash is recomputed from the bundle content; nothing shipped in the bundle is trusted.
"""

from __future__ import annotations

import hashlib
import re
from typing import Any

from ...schemas.bundle import BundleCheck, BundleReport
from ...schemas.common import GENESIS_HASH
from .canonical import CanonicalError, canonical, canonical_sha256
from .keys import amendment_message, fingerprint, format_fingerprint, verify_bytes

HEX64 = re.compile(r"^[0-9a-f]{64}$")
HEX128 = re.compile(r"^[0-9a-f]{128}$")
COUNT_FIELDS = ("scanned", "pass", "fail", "unsure_resolved", "defect_rate")


def ratio6(num: int, den: int) -> str:
    """num/den as a six-decimal string, banker's rounding, exact integer arithmetic."""
    n, d = num * 1_000_000, den
    q, r = divmod(n, d)
    if 2 * r > d or (2 * r == d and q % 2 == 1):
        q += 1
    s = str(q).rjust(7, "0")
    return f"{s[:-6]}.{s[-6:]}"


def recompute_counts(records: list[dict[str, Any]]) -> dict[str, Any]:
    fail = sum(r.get("final_verdict") == "fail" for r in records)
    return {
        "scanned": len(records),
        "pass": sum(r.get("final_verdict") == "pass" for r in records),
        "fail": fail,
        "unsure_resolved": sum(r.get("ai_verdict") == "unsure" for r in records),
        "defect_rate": ratio6(fail, len(records)) if records else None,
    }


def _label(records: list[Any], i: int) -> str:
    serial = records[i].get("serial_id") if isinstance(records[i], dict) else None
    return f"record {i}" + (f" ({serial})" if serial else "")


def _flag_text(f: Any) -> str:
    if isinstance(f, dict):
        return f"{f.get('code')}" + (f": {f['count']}" if "count" in f else "")
    return str(f)


def verify_bundle(bundle: Any, buyer_root: str = "", expected_fingerprint: str = "") -> BundleReport:
    checks: list[BundleCheck] = []
    state: dict[str, Any] = {"failed_index": None, "failed_serial": None, "tip": None}

    def add(cid: str, title: str, status: str, detail: str) -> None:
        checks.append(BundleCheck(id=cid, title=title, status=status, detail=detail))

    def report(flags=(), notes=()) -> BundleReport:
        ok = bool(checks) and all(c.status != "fail" for c in checks)
        return BundleReport(ok=ok, label="Records Intact" if ok else "Records NOT intact",
                            checks=checks, flags=list(flags), notes=list(notes), **state)

    if not (isinstance(bundle, dict) and isinstance(bundle.get("records"), list)
            and isinstance(bundle.get("signature"), dict)
            and isinstance(bundle["signature"].get("covers"), dict)):
        add("bundle", "Bundle file", "fail", "This is not an Inspect Chain bundle (records or signature missing).")
        return report()

    records, sig = bundle["records"], bundle["signature"]
    covers = sig["covers"]
    meta = bundle.get("manifest") if isinstance(bundle.get("manifest"), dict) else {}

    def fail_at(i: int) -> None:
        state["failed_index"] = i
        state["failed_serial"] = records[i].get("serial_id") if isinstance(records[i], dict) else None

    # 1. records
    hashes: list[str] = []
    records_ok = True
    for i, r in enumerate(records):
        if not isinstance(r, dict):
            records_ok = False
            fail_at(i)
            add("records", "Record hashes", "fail", f"{_label(records, i)} is not a JSON object.")
            break
        try:
            hashes.append(canonical_sha256(r))
        except CanonicalError as exc:
            records_ok = False
            fail_at(i)
            add("records", "Record hashes", "fail", f"{_label(records, i)} cannot be hashed: {exc}")
            break
    if records_ok:
        add("records", "Record hashes", "pass", f"All {len(records)} record hashes recomputed.")

    # 2. chain
    tip = None
    if not records_ok:
        add("chain", "Hash chain", "skip", "Not checked: a record could not be hashed.")
    else:
        prev, broken = GENESIS_HASH, None
        for i, r in enumerate(records):
            if r.get("prev_record_hash") != prev:
                broken = (0, f"{_label(records, 0)} does not start from the genesis hash.") if i == 0 else \
                    (i - 1, f"{_label(records, i - 1)} was altered: its hash no longer matches the link "
                            f"stored in {_label(records, i)}. Every later record is affected.")
                break
            prev = hashes[i]
        tip = hashes[-1] if records else GENESIS_HASH
        state["tip"] = tip
        if broken:
            fail_at(broken[0])
            add("chain", "Hash chain", "fail", broken[1])
        elif tip != covers.get("root"):
            fail_at(len(records) - 1)
            add("chain", "Hash chain", "fail", f"The chain ends at {tip[:12]}…, but the owner signed root "
                f"{str(covers.get('root'))[:12]}…: the last record was altered.")
        else:
            add("chain", "Hash chain", "pass", f"Chain intact from the genesis hash to the signed root {tip[:12]}…")

    # 3. signature
    problems: list[str] = []
    if not HEX64.match(str(sig.get("public_key", ""))):
        problems.append("public key is malformed")
    if not HEX128.match(str(sig.get("value", ""))):
        problems.append("signature value is malformed")
    for k in ("root", "rules", "manifest"):
        if not HEX64.match(str(covers.get(k, ""))):
            problems.append(f"covers.{k} is malformed")
    if not isinstance(covers.get("lot"), str):
        problems.append("covers.lot is missing")
    if not problems:
        fp = fingerprint(bytes.fromhex(sig["public_key"]))
        if fp != sig.get("fingerprint"):
            problems.append("the key fingerprint does not belong to the public key")
        if "key_fingerprint" in meta and meta["key_fingerprint"] != fp:
            problems.append("manifest.json names a different key fingerprint")
        if "lot_id" in meta and meta["lot_id"] != covers["lot"]:
            problems.append("the signed lot differs from the bundle's lot")
        try:
            message = canonical(covers)
        except CanonicalError as exc:
            problems.append(f"signature could not be checked: {exc}")
        else:
            if not verify_bytes(sig["public_key"], message, sig["value"]):
                problems.append("the Ed25519 signature does not match the signed content")
    if problems:
        add("signature", "Owner signature", "fail", "; ".join(problems) + ".")
    else:
        add("signature", "Owner signature", "pass",
            f"Ed25519 signature valid. Key fingerprint {format_fingerprint(sig['fingerprint'])}, lot {covers['lot']}.")

    # 4. report manifest and rules
    problems = []
    rm = bundle.get("report_manifest")
    try:
        if not isinstance(rm, dict):
            problems.append("the report manifest is missing")
        elif canonical_sha256(rm) != covers.get("manifest"):
            problems.append("the report manifest does not match the signed manifest hash")
        rules = bundle.get("rules")
        if not isinstance(rules, dict) or canonical_sha256(rules) != covers.get("rules"):
            problems.append("the rule set does not match the signed rules hash")
    except CanonicalError as exc:
        problems.append(f"cannot be hashed: {exc}")
    if isinstance(rm, dict) and records_ok:
        counts = recompute_counts(records)
        for f in COUNT_FIELDS:
            if f in rm and rm[f] != counts[f]:
                problems.append(f"manifest {f} is {rm[f]!r} but the records give {counts[f]!r}")
    if problems:
        add("manifest", "Report manifest", "fail", "; ".join(problems) + ".")
    else:
        add("manifest", "Report manifest", "pass",
            "Report numbers and rule set match the signature; counts recomputed from the records.")

    # 5. the buyer's own copy
    want_root = (buyer_root or "").strip().lower()
    want_fp = re.sub(r"\s+", "", expected_fingerprint or "").upper()
    if not want_root and not want_fp:
        add("buyer", "Your copy of the root", "skip",
            "Not compared: enter the root hash (and key fingerprint) from the sign-off message.")
    else:
        problems = []
        if want_root and want_root != tip:
            problems.append(f"the bundle's root {str(tip)[:12]}… differs from your copy {want_root[:12]}…")
        if want_root and want_root != covers.get("root"):
            problems.append("the signed root differs from your copy")
        if want_fp and want_fp != sig.get("fingerprint"):
            problems.append(f"signed with key {format_fingerprint(str(sig.get('fingerprint')))}, "
                            f"your copy says {format_fingerprint(want_fp)}")
        if problems:
            add("buyer", "Your copy of the root", "fail",
                "; ".join(problems) + ". The records were rebuilt or re-signed after sign-off.")
        else:
            add("buyer", "Your copy of the root", "pass",
                "Root hash and key fingerprint match the copy you received at sign-off.")

    # amendments
    amendments = bundle.get("amendments") if isinstance(bundle.get("amendments"), list) else []
    if amendments:
        prev, problem = covers.get("root"), None
        for i, a in enumerate(amendments):
            try:
                h = hashlib.sha256(canonical(a["record"])).hexdigest()
                if h != a.get("record_hash"):
                    problem = f"amendment {i} does not match its hash"
                elif a["record"].get("prev_hash") != prev or a["record"].get("seq") != i:
                    problem = f"amendment {i} is out of order"
                elif not verify_bytes(sig["public_key"], amendment_message(h, covers["root"], covers["lot"]),
                                      a.get("signature", "")):
                    problem = f"amendment {i} signature does not verify"
                prev = h
            except (CanonicalError, KeyError, TypeError, ValueError) as exc:
                problem = f"amendment {i} cannot be checked: {exc}"
            if problem:
                break
        if problem:
            add("amendments", "Amendments", "fail", problem + ".")
        else:
            add("amendments", "Amendments", "pass",
                f"{len(amendments)} signed amendment(s), chained from the signed root.")

    notes = []
    if not meta.get("images_included"):
        notes.append("Image files are not included in this bundle: image hashes were not checked.")
    if bundle.get("review") is not None:
        notes.append("The review section is advisory and is not covered by the signature.")
    flags = rm.get("flags", []) if isinstance(rm, dict) and isinstance(rm.get("flags"), list) else []
    return report([_flag_text(f) for f in flags], notes)
