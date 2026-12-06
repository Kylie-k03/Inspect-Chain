"""Pre-generate the operator screen's spoken prompts with Sarvam text-to-speech (P3 Task 10).

    python scripts/gen_voice_clips.py --dry-run            what would be generated, no network
    python scripts/gen_voice_clips.py --lang en            generate the English clips
    python scripts/gen_voice_clips.py                      every REVIEWED language

The words come from the operator screen itself (frontend/src/operator/i18n.ts), so a clip can
never say something the screen does not. Only the keys in CLIPS are voiced.

Native-speaker review comes BEFORE generating: scripts/voice_review.json lists, per language,
whether a native speaker has approved the current text and the sha256 of the text they
approved. A language that is not reviewed, or whose text changed since the review, is skipped
with a message. English is reviewed by the team.

Resumable: frontend/public/voice/manifest.json records the text hash of every clip written; a
clip whose file exists and whose text is unchanged is skipped, so a run that stops half-way
(network, credits) continues where it left off and never pays twice.

Needs SARVAM_API_KEY in .env (used once, here only; the app never calls Sarvam). The Sarvam call
is in one function, sarvam_tts(); if their API changes, change only that.
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import json
import re
import sys
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
I18N = ROOT / "frontend" / "src" / "operator" / "i18n.ts"
REVIEW = ROOT / "scripts" / "voice_review.json"
OUT = ROOT / "frontend" / "public" / "voice"
SARVAM_URL = "https://api.sarvam.ai/text-to-speech"
LANG_CODES = {"en": "en-IN", "hi": "hi-IN", "kn": "kn-IN"}
CLIPS = ("verdict_pass", "verdict_fail", "verdict_unsure", "verdict_rejected", "removeItem", "saved",
         "msg_card", "msg_clipped", "msg_dark", "msg_bright", "msg_colour", "msg_sharp", "msg_shadow",
         "msg_glare", "msg_steady")

_BLOCK = re.compile(r"^const (en|hi|kn)\b[^=]*=\s*\{(.*?)^\};", re.M | re.S)
_ENTRY = re.compile(r'^\s*(\w+):\s*"((?:[^"\\]|\\.)*)",?\s*$', re.M)


def load_texts(path: Path = I18N) -> dict[str, dict[str, str]]:
    """{lang: {key: text}} from the operator screen's i18n.ts."""
    src = path.read_text(encoding="utf-8")
    out: dict[str, dict[str, str]] = {}
    for lang, body in _BLOCK.findall(src):
        out[lang] = {k: json.loads(f'"{v}"') for k, v in _ENTRY.findall(body)}
    return out


def text_sha(texts: dict[str, str]) -> str:
    """Hash of the voiced lines of one language, as a reviewer approves them."""
    return hashlib.sha256(json.dumps({k: texts.get(k, "") for k in CLIPS}, ensure_ascii=False,
                                     sort_keys=True).encode("utf-8")).hexdigest()


def reviewed(lang: str, texts: dict[str, str], review: dict) -> tuple[bool, str]:
    r = review.get(lang) or {}
    if not r.get("reviewed"):
        return False, f"{lang}: not reviewed by a native speaker yet (scripts/voice_review.json)"
    if r.get("text_sha256") != text_sha(texts):
        return False, f"{lang}: the text changed since it was reviewed; review it again and update text_sha256"
    return True, ""


def sarvam_tts(text: str, lang: str, api_key: str, timeout: int = 30) -> bytes:
    """One clip as WAV bytes. The only Sarvam-specific code."""
    body = json.dumps({"inputs": [text], "target_language_code": LANG_CODES[lang]}).encode("utf-8")
    req = urllib.request.Request(SARVAM_URL, data=body, method="POST",
                                 headers={"api-subscription-key": api_key, "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310 - fixed https URL
        reply = json.loads(resp.read().decode("utf-8"))
    return base64.b64decode(reply["audios"][0])


def plan(texts: dict[str, dict[str, str]], review: dict, langs: list[str], manifest: dict,
         out_dir: Path = OUT) -> tuple[list[tuple[str, str, str, Path]], list[str]]:
    """(clips to generate: (lang, key, text, path)), messages). Pure: no network, no writes."""
    todo, notes = [], []
    for lang in langs:
        t = texts.get(lang)
        if t is None:
            notes.append(f"{lang}: no text in i18n.ts")
            continue
        ok, why = reviewed(lang, t, review)
        if not ok:
            notes.append(why)
            continue
        for key in CLIPS:
            if key not in t:
                notes.append(f"{lang}: no text for {key}")
                continue
            path = out_dir / lang / f"{key}.wav"
            sha = hashlib.sha256(t[key].encode("utf-8")).hexdigest()
            if path.exists() and manifest.get(lang, {}).get(key) == sha:
                continue  # already generated from this exact text
            todo.append((lang, key, t[key], path))
    return todo, notes


def _api_key() -> str:
    sys.path.insert(0, str(ROOT))
    from backend.app.config import get_settings

    return get_settings().SARVAM_API_KEY


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--lang", choices=sorted(LANG_CODES), action="append", help="default: every language")
    ap.add_argument("--dry-run", action="store_true", help="list what would be generated; no network")
    args = ap.parse_args()
    texts = load_texts()
    review = json.loads(REVIEW.read_text(encoding="utf-8")) if REVIEW.exists() else {}
    manifest_path = OUT / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8")) if manifest_path.exists() else {}
    todo, notes = plan(texts, review, args.lang or sorted(LANG_CODES), manifest)
    for n in notes:
        print(f"skip  {n}")
    if args.dry_run or not todo:
        for lang, key, text, _ in todo:
            print(f"would {lang}/{key}: {text}")
        print(f"{len(todo)} clip(s) to generate")
        return 0
    key = _api_key()
    if not key:
        print("SARVAM_API_KEY is not set in .env: nothing generated")
        return 2
    done = 0
    for lang, k, text, path in todo:
        try:
            wav = sarvam_tts(text, lang, key)
        except (urllib.error.URLError, KeyError, ValueError, TimeoutError) as exc:
            print(f"stop  {lang}/{k}: {type(exc).__name__}; run again to continue")
            break
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(wav)
        manifest.setdefault(lang, {})[k] = hashlib.sha256(text.encode("utf-8")).hexdigest()
        manifest_path.parent.mkdir(parents=True, exist_ok=True)
        manifest_path.write_text(json.dumps(manifest, indent=2, sort_keys=True), encoding="utf-8")  # after every clip
        done += 1
        print(f"wrote {path.relative_to(ROOT)}")
    print(f"{done} of {len(todo)} clip(s) generated")
    return 0 if done == len(todo) else 1


if __name__ == "__main__":
    raise SystemExit(main())
