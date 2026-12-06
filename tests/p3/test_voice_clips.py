"""scripts/gen_voice_clips.py: text from the operator screen, review before generating,
resumable, no network in tests (Sarvam is faked)."""

from __future__ import annotations

import base64
import importlib.util
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("gen_voice_clips", ROOT / "scripts" / "gen_voice_clips.py")
g = importlib.util.module_from_spec(spec)
spec.loader.exec_module(g)


@pytest.fixture
def texts():
    return g.load_texts()


def test_every_voiced_line_exists_in_all_three_languages(texts):
    assert set(texts) == {"en", "hi", "kn"}
    for lang, t in texts.items():
        assert all(t.get(k) for k in g.CLIPS), lang
    assert texts["en"]["verdict_pass"] == "PASS" and texts["hi"]["verdict_pass"] == "पास"


def test_the_operator_screen_plays_exactly_the_generated_clips():
    import re

    src = (ROOT / "frontend" / "src" / "operator" / "voice.ts").read_text(encoding="utf-8")
    block = re.search(r"VOICE_KEYS = \[(.*?)\]", src, re.S).group(1)
    assert tuple(re.findall(r'"(\w+)"', block)) == g.CLIPS


def test_the_committed_review_file_matches_the_current_english_text(texts):
    review = json.loads((ROOT / "scripts" / "voice_review.json").read_text(encoding="utf-8"))
    assert g.reviewed("en", texts["en"], review) == (True, "")
    assert g.reviewed("hi", texts["hi"], review)[0] is False  # waits for a native speaker


def test_unreviewed_or_changed_languages_are_skipped(texts, tmp_path):
    review = {"en": {"reviewed": True, "text_sha256": g.text_sha(texts["en"])},
              "hi": {"reviewed": True, "text_sha256": "0" * 64}}
    todo, notes = g.plan(texts, review, ["en", "hi", "kn"], {}, tmp_path)
    assert {lang for lang, *_ in todo} == {"en"} and len(todo) == len(g.CLIPS)
    assert any("hi: the text changed" in n for n in notes) and any("kn: not reviewed" in n for n in notes)


def test_existing_clips_with_unchanged_text_are_not_generated_again(texts, tmp_path):
    review = {"en": {"reviewed": True, "text_sha256": g.text_sha(texts["en"])}}
    import hashlib
    (tmp_path / "en").mkdir()
    (tmp_path / "en" / "verdict_pass.wav").write_bytes(b"RIFF")
    manifest = {"en": {"verdict_pass": hashlib.sha256(b"PASS").hexdigest(),
                       "verdict_fail": "stale-hash"}}
    todo, _ = g.plan(texts, review, ["en"], manifest, tmp_path)
    keys = [k for _, k, *_ in todo]
    assert "verdict_pass" not in keys and "verdict_fail" in keys and len(keys) == len(g.CLIPS) - 1


def test_the_sarvam_adapter_sends_the_language_and_decodes_the_audio(monkeypatch):
    sent = {}

    class Resp:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def read(self):
            return json.dumps({"audios": [base64.b64encode(b"RIFFwav").decode()]}).encode()

    def fake_urlopen(req, timeout):
        sent.update(url=req.full_url, headers=dict(req.headers), body=json.loads(req.data))
        return Resp()

    monkeypatch.setattr(g.urllib.request, "urlopen", fake_urlopen)
    assert g.sarvam_tts("पास", "hi", "k") == b"RIFFwav"
    assert sent["url"] == g.SARVAM_URL and sent["body"] == {"inputs": ["पास"], "target_language_code": "hi-IN"}
    assert sent["headers"]["Api-subscription-key"] == "k"
