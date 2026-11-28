"""Generate tests/p2/golden_vectors.json. Owner: P2.

Run once after changing the cases below:  python tests/p2/make_golden_vectors.py
The JSON file is committed. Python (tests/p2/test_chain.py) and JavaScript
(verifier/tests/golden_vectors.test.mjs) must both reproduce every canonical string and hash.

Each case targets a known Python/JavaScript difference: key order, number-like keys,
__proto__, escapes of control characters, non-ASCII text, integer limits.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT))

from backend.app.services.trust.canonical import canonical, sha256_hex  # noqa: E402

OUT = Path(__file__).with_name("golden_vectors.json")

ACCEPT: list[tuple[str, object]] = [
    ("empty_object", {}),
    ("empty_array", []),
    ("null", None),
    ("true", True),
    ("false", False),
    ("zero", 0),
    ("empty_string", ""),
    ("key_order_ascii", {"b": 1, "a": 2, "_": 3, "A": 4, "aa": 5, "a_b": 6, "": 7}),
    ("number_like_keys", {"10": "ten", "9": "nine", "a": "a", "1": "one", "-1": "minus"}),
    ("proto_key", {"__proto__": {"x": 1}, "constructor": "c", "toString": "t"}),
    ("nested", {"z": {"y": [1, {"b": None, "a": []}]}, "a": {}, "m": [[], [[]], {}]}),
    ("integers", [0, -1, 1, 123456789, 9007199254740991, -9007199254740991]),
    ("booleans_and_null_in_list", [True, False, None, "null", "true"]),
    ("six_decimal_strings", {"score": "0.312500", "pct": "100.000000", "zero": "0.000000"}),
    ("hindi", {"label": "निरीक्षण"}),
    ("kannada", {"label": "ತಪಾಸಣೆ"}),
    ("emoji_astral", {"box": "📦", "mix": "a📦b"}),
    ("latin_nfc", {"name": "Café Müller"}),
    ("escapes", {"s": 'quote" backslash\\ slash/ nl\n tab\t cr\r bs\b ff\f'}),
    ("control_chars", {"s": "\u0000\u0001\u001f\u007f"}),
    ("separators_inside_strings", {"a": "x,y:z{}[]", "b": ' spaced "out" '}),
    ("html_and_line_separators", {"s": "</script>&<>'", "ls": "  "}),
    ("deep", [[[[[{"k": [[[]]]}]]]]]),
    (
        "scan_record",
        {
            "serial_id": "B014-0057", "batch_id": "B-014", "operator_id": "op3",
            "timestamp": "2026-11-26T09:14:03.120Z",
            "image_sha256_full": "a" * 64, "image_sha256_inference_input": "b" * 64,
            "detector_score": "0.312500", "threshold_pass": "0.410000",
            "threshold_unsure": "0.550000", "model_version": "pm-3",
            "ai_verdict": "pass", "human_override": None, "second_opinion": None,
            "defect_type": None, "severity_pct": "0.000000", "rule_id": None,
            "rule_result": None, "lighting_score": "0.820000", "glare_masked_pct": "1.400000",
            "gate_results": {"sharpness": "pass"}, "lot_card_match": True,
            "camera_id": "cam-laptop-1", "final_verdict": "pass",
            "prev_record_hash": "0" * 64,
        },
    ),
]

# JSON texts that canonical() must refuse. js_skip: JavaScript cannot detect it after
# JSON.parse (it sees 1.0 as the integer 1); the Python side still refuses it.
REJECT: list[dict[str, object]] = [
    {"name": "float", "json": '{"score": 0.3125}', "why": "floats are not allowed"},
    {"name": "float_integral", "json": '{"score": 1.0}', "why": "floats are not allowed",
     "js_skip": True},
    {"name": "exponent", "json": '{"n": 1e3}', "why": "floats are not allowed",
     "js_skip": True},
    {"name": "int_2_pow_53", "json": '{"n": 9007199254740992}', "why": "beyond 2^53 - 1"},
    {"name": "int_too_big", "json": '{"n": 9007199254740993}', "why": "beyond 2^53 - 1"},
    {"name": "nfd_string", "json": '{"s": "e\\u0301"}', "why": "not NFC"},
    {"name": "non_ascii_key", "json": '{"caf\\u00e9": 1}', "why": "keys must be ASCII"},
    {"name": "lone_surrogate", "json": '{"s": "\\ud800"}', "why": "lone surrogate"},
    {"name": "nan", "json": '{"n": NaN}', "why": "NaN (not valid JSON)"},
]


def build() -> dict:
    accept = []
    for name, value in ACCEPT:
        text = canonical(value).decode("utf-8")
        accept.append({"name": name, "input": value, "canonical": text,
                       "sha256": sha256_hex(text.encode("utf-8"))})
    return {
        "version": 1,
        "about": "Canonical JSON test vectors. Python and the JS verifier must match every "
                 "canonical string and sha256, and refuse every reject case.",
        "accept": accept,
        "reject": REJECT,
    }


def render() -> str:
    return json.dumps(build(), indent=2, ensure_ascii=False) + "\n"


if __name__ == "__main__":
    OUT.write_text(render(), encoding="utf-8", newline="\n")
    print(f"wrote {OUT.relative_to(REPO_ROOT)} ({len(ACCEPT)} accept, {len(REJECT)} reject)")
