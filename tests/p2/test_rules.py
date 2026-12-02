"""Rules engine, versioned rule sets with owner confirmation, limit samples. P2 Task 6."""

from __future__ import annotations

import pytest

from backend.app.core.errors import DomainError
from backend.app.db.models_core import RuleSetRow
from backend.app.db.session import WriteSession
from backend.app.schemas.detection import DetectionResult, GateResult, Region
from backend.app.schemas.rule_set import Rule, RuleSet
from backend.app.services import vision
from backend.app.services.rules import engine, store
from backend.app.services.trust.canonical import canonical_sha256, sha256_hex
from tests.p2.test_batches import ROI, FakeVision


def _rs(*rules: Rule, version: str = "v3") -> RuleSet:
    return RuleSet(version=version, provenance="buyer", source_sha256="0" * 64, rules=list(rules))


STAIN = Rule(defect_type="stain", action="reject", max_area_pct="2.000000", max_count=None,
             source="buyer")
TEAR = Rule(defect_type="tear", action="reject", max_area_pct=None, max_count=None, source="buyer")
SCRATCH = Rule(defect_type="scratch", action="flag", max_area_pct="1.000000", max_count=2,
               source="buyer")
SPOT = Rule(defect_type="spot", action="reject", max_area_pct="9.500000", max_count=None,
            source="owner_confirmed")
LENIENT = Rule(defect_type="dust", action="accept", max_area_pct="0.500000", max_count=None,
               source="buyer")
RULES = _rs(STAIN, TEAR, SCRATCH, SPOT, LENIENT)


# ---- engine -------------------------------------------------------------------------------

@pytest.mark.parametrize("defect, sev, prior, action, reason", [
    ("stain", "1.999999", [], "accept", "WITHIN_LIMITS"),
    ("stain", "2.000000", [], "accept", "WITHIN_LIMITS"),          # at the limit is within
    ("stain", "2.000001", [], "reject", "AREA_OVER_LIMIT"),
    ("tear", "0.000000", [], "reject", "NO_LIMITS"),                # always (C-021)
    ("scratch", "0.500000", ["scratch"], "accept", "WITHIN_LIMITS"),  # 2nd scratch, limit 2
    ("scratch", "0.500000", ["scratch", "scratch"], "flag", "COUNT_OVER_LIMIT"),
    ("scratch", "1.500000", ["scratch", "scratch"], "flag", "AREA_OVER_LIMIT+COUNT_OVER_LIMIT"),
    ("scratch", "0.500000", ["stain", "tear"], "accept", "WITHIN_LIMITS"),  # other types
    ("spot", "10.000000", [], "reject", "AREA_OVER_LIMIT"),         # "10" < "9.5" as text!
    ("spot", "9.000000", [], "accept", "WITHIN_LIMITS"),
    ("dust", "3.000000", [], "accept", "AREA_OVER_LIMIT"),          # rule says accept anyway
    ("crease", "0.100000", [], "flag", "NO_RULE_FOR_TYPE"),         # never silently accepted
])
def test_apply_decision_table(defect, sev, prior, action, reason):
    r = engine.apply(RULES, defect, sev, prior)
    assert (r.action, r.reason) == (action, reason)
    assert r.rule_id == (None if reason == "NO_RULE_FOR_TYPE" else f"R-{defect}-v3")


@pytest.mark.parametrize("bad", [2.5, "2.5", "2", "-1.000000", "1e1", None, "2,500000"])
def test_severity_must_be_a_six_decimal_string(bad):
    with pytest.raises(DomainError) as e:
        engine.apply(RULES, "stain", bad, [])
    assert e.value.code.value == "BAD_SHAPE"


def test_missing_rule_set():
    with pytest.raises(DomainError) as e:
        engine.apply(None, "stain", "1.000000", [])
    assert e.value.code.value == "RULESET_MISSING"


@pytest.mark.parametrize("action, decision, final", [
    ("reject", "pass", "fail"), ("accept", "fail", "pass"),
    ("flag", "fail", "fail"), ("flag", "pass", "pass"), (None, "fail", "fail"),
])
def test_final_verdict_proposal(action, decision, final):
    assert engine.final_verdict(action, decision) == final


# ---- rule sets over the API ---------------------------------------------------------------

RULES_BODY = [
    {"defect_type": "stain", "action": "reject", "max_area_pct": "2.000000"},
    {"defect_type": "tear", "action": "reject"},
]


def _create(w, pid, rules=RULES_BODY, who="A_owner", **extra):
    body = {"provenance": "buyer", "source_text": "ACME spec rev 3", "rules": rules, **extra}
    return w.client.post(f"/products/{pid}/rule-sets", json=body, headers=w.auth(who))


def _new_product(w, who="A_owner") -> str:
    pid = w.client.post("/products", json={"name": "Carton"}, headers=w.auth(who)).json()["product_id"]
    w.client.put(f"/products/{pid}/roi", json=ROI, headers=w.auth(who))
    return pid


def _confirm_all(w, rs, who="A_owner"):
    for r in rs["rules"]:
        resp = w.client.post(f"/rule-sets/{rs['rule_set_id']}/rules/{r['defect_type']}/confirm",
                             headers=w.auth(who))
        assert resp.status_code == 200, resp.text
    return resp.json()


def test_create_draft_version_with_hashes(world):
    pid = _new_product(world)
    r = _create(world, pid)
    assert r.status_code == 201, r.text
    rs = r.json()
    assert rs["version"] == "v1" and rs["status"] == "draft" and not rs["all_confirmed"]
    assert rs["source_sha256"] == sha256_hex(b"ACME spec rev 3")
    expected = _rs(Rule(**{"max_area_pct": "2.000000", "max_count": None, "source": "buyer",
                           "defect_type": "stain", "action": "reject"}),
                   Rule(defect_type="tear", action="reject", max_area_pct=None, max_count=None,
                        source="buyer"), version="v1").model_copy(
        update={"source_sha256": rs["source_sha256"]})
    assert rs["sha256"] == canonical_sha256(expected.model_dump(mode="json"))
    assert [x["rule_id"] for x in rs["rules"]] == ["R-stain-v1", "R-tear-v1"]


def test_activation_needs_every_rule_confirmed(world):
    pid = _new_product(world)
    rs = _create(world, pid).json()
    r = world.client.post(f"/rule-sets/{rs['rule_set_id']}/activate", headers=world.auth("A_owner"))
    assert r.status_code == 403 and r.json()["error"]["code"] == "NOT_APPROVED"
    assert r.json()["error"]["details"]["unconfirmed"] == ["stain", "tear"]

    out = _confirm_all(world, rs)
    assert out["all_confirmed"]
    r = world.client.post(f"/rule-sets/{rs['rule_set_id']}/activate", headers=world.auth("A_owner"))
    assert r.status_code == 200 and r.json()["status"] == "active" and r.json()["activated_at"]
    prod = world.client.get(f"/products/{pid}", headers=world.auth("A_owner")).json()
    assert prod["active_rule_set_version"] == "v1"


def test_new_version_retires_old_and_batches_keep_their_pin(world, monkeypatch):
    fv = FakeVision()
    monkeypatch.setattr(vision, "current_model", fv.current_model)
    pid = _new_product(world)
    v1 = _create(world, pid).json()
    _confirm_all(world, v1)
    world.client.post(f"/rule-sets/{v1['rule_set_id']}/activate", headers=world.auth("A_owner"))
    batch = world.client.post("/batches", json={"product_id": pid, "lot_id": "L1", "size": 10},
                              headers=world.auth("A_owner")).json()

    looser = [{"defect_type": "stain", "action": "reject", "max_area_pct": "5.000000"},
              {"defect_type": "tear", "action": "reject"}]
    v2 = _create(world, pid, rules=looser).json()
    assert v2["version"] == "v2" and v2["sha256"] != v1["sha256"]
    _confirm_all(world, v2)
    world.client.post(f"/rule-sets/{v2['rule_set_id']}/activate", headers=world.auth("A_owner"))

    versions = {r["version"]: r["status"] for r in world.client.get(
        f"/products/{pid}/rule-sets", headers=world.auth("A_operator")).json()}
    assert versions == {"v1": "retired", "v2": "active"}
    pinned = store.pinned_rule_set(batch["batch_id"])
    assert pinned.version == "v1" and pinned.get("stain").max_area_pct == "2.000000"


def test_active_and_retired_sets_are_immutable(world):
    rs_id = world.ids["rule_set_id"]  # active in the world fixture
    for path in (f"/rule-sets/{rs_id}/rules/stain/confirm", f"/rule-sets/{rs_id}/activate"):
        r = world.client.post(path, headers=world.auth("A_owner"))
        assert r.status_code == 409 and r.json()["error"]["code"] == "BAD_TRANSITION"


def test_confirming_an_unknown_type_is_404(world):
    rs = _create(world, _new_product(world)).json()
    r = world.client.post(f"/rule-sets/{rs['rule_set_id']}/rules/crease/confirm",
                          headers=world.auth("A_owner"))
    assert r.status_code == 404


@pytest.mark.parametrize("rules", [
    [],
    [{"defect_type": "stain", "action": "reject"}] * 2,                    # duplicate type
    [{"defect_type": "Stain!", "action": "reject"}],                       # bad name
    [{"defect_type": "stain", "action": "reject", "max_area_pct": 2.0}],   # float
    [{"defect_type": "stain", "action": "reject", "max_area_pct": "2.5"}],  # not six decimals
    [{"defect_type": "stain", "action": "reject", "max_count": 0}],
    [{"defect_type": "stain", "action": "destroy"}],
])
def test_invalid_rule_sets_are_refused(world, rules):
    assert _create(world, _new_product(world), rules=rules).status_code == 422


def test_source_text_xor_sha(world):
    pid = _new_product(world)
    both = {"provenance": "buyer", "source_text": "x", "source_sha256": "a" * 64,
            "rules": RULES_BODY}
    neither = {"provenance": "buyer", "rules": RULES_BODY}
    for body in (both, neither):
        r = world.client.post(f"/products/{pid}/rule-sets", json=body, headers=world.auth("A_owner"))
        assert r.status_code == 422


def test_operator_reads_but_cannot_write_rules(world):
    pid = world.ids["product_id"]
    assert world.client.get(f"/products/{pid}/rule-sets", headers=world.auth("A_operator")).status_code == 200
    assert _create(world, pid, who="A_operator").status_code == 403
    assert world.client.get(f"/products/{pid}/rule-sets", headers=world.auth("A_buyer")).status_code == 403


def test_tampered_rule_set_row_is_detected(world):
    rs_id = world.ids["rule_set_id"]
    with WriteSession.begin() as s:
        row = s.get(RuleSetRow, rs_id)
        row.rule_set_json = row.rule_set_json.replace('"2.000000"', '"9.000000"')
    r = world.client.get(f"/rule-sets/{rs_id}", headers=world.auth("A_owner"))
    assert r.status_code == 422 and r.json()["error"]["code"] == "VERIFY_FAILED"


# ---- limit samples ------------------------------------------------------------------------

def _det(score="0.620000", areas=("1.200000", "0.300000"), ok=True, reason=None, version="pm-3"):
    gate = GateResult(ok=ok, messages=[] if ok else ["Hold still"], checks={"sharpness": "pass"},
                      lighting_score="0.820000", sharpness="140.000000")
    return DetectionResult(ok=ok, reason=reason, score=score if ok else None, anomaly_map_path=None,
                           glare_masked_pct="0.000000",
                           regions=[Region(box=(1, 2, 3, 4), area_pct_of_roi=a) for a in areas],
                           model_version=version, threshold_pass="0.410000",
                           threshold_unsure="0.550000", gate=gate)


@pytest.fixture
def fake_detect(monkeypatch):
    state = {"det": _det(), "fv": FakeVision()}
    monkeypatch.setattr(vision, "detect", lambda frames, pid: state["det"])
    monkeypatch.setattr(vision, "current_model", state["fv"].current_model)
    return state


def _upload(w, pid, kind="worst_acceptable", defect="stain", who="A_owner", data=b"jpeg-bytes"):
    return w.client.post(f"/products/{pid}/limit-samples", headers=w.auth(who),
                         data={"defect_type": defect, "kind": kind},
                         files={"image": ("s.jpg", data, "image/jpeg")})


def test_upload_scores_and_checks_against_the_rule(world, fake_detect):
    pid = world.ids["product_id"]  # active rule: stain max 2.0%
    r = _upload(world, pid)
    assert r.status_code == 201, r.text
    ls = r.json()
    assert ls["area_pct"] == "1.500000" and ls["score"] == "0.620000"
    assert ls["image_sha256"] == sha256_hex(b"jpeg-bytes")
    assert ls["agrees_with_rule"] is True and ls["stale"] is False

    fake_detect["det"] = _det(areas=("1.000000",))  # least unacceptable but under the limit
    bad = _upload(world, pid, kind="least_unacceptable").json()
    assert bad["agrees_with_rule"] is False  # the physical boundary contradicts the rule


def test_new_upload_replaces_the_slot_and_staleness_follows_the_model(world, fake_detect):
    pid = world.ids["product_id"]
    first = _upload(world, pid).json()
    second = _upload(world, pid, data=b"other-bytes").json()
    assert second["limit_id"] == first["limit_id"] and second["image_sha256"] != first["image_sha256"]
    fake_detect["fv"].pin = {**fake_detect["fv"].pin, "model_version": "pm-9"}
    listed = world.client.get(f"/products/{pid}/limit-samples", headers=world.auth("A_operator")).json()
    assert {(x["defect_type"], x["kind"]): x["stale"] for x in listed}[("stain", "worst_acceptable")] is True


def test_unscorable_photo_is_refused(world, fake_detect):
    fake_detect["det"] = _det(ok=False, reason="gate_failed")
    r = _upload(world, world.ids["product_id"])
    assert r.status_code == 422 and r.json()["error"]["code"] == "GATE_FAILED"


def test_upload_when_vision_is_unavailable(world, monkeypatch):
    monkeypatch.setattr("backend.app.core.switch.module_name",
                        lambda area, use_stub=None: f"backend.app.services.{area}.not_shipped")
    r = _upload(world, world.ids["product_id"])
    assert r.status_code == 501


def test_upload_to_another_units_product_is_404(world, fake_detect):
    assert _upload(world, world.ids["product_id"], who="B_owner").status_code == 404
    assert _upload(world, world.ids["product_id"], who="A_operator").status_code == 403


@pytest.mark.parametrize("form", [{"defect_type": "Stain", "kind": "worst_acceptable"},
                                  {"defect_type": "stain", "kind": "median"}])
def test_bad_form_fields(world, fake_detect, form):
    r = world.client.post(f"/products/{world.ids['product_id']}/limit-samples", data=form,
                          files={"image": ("s.jpg", b"x", "image/jpeg")},
                          headers=world.auth("A_owner"))
    assert r.status_code == 422
