"""P1 Tasks 2, 4, 5: PatchCore, held-out calibration, sample health (tiny-random backbone)."""

from __future__ import annotations

from decimal import Decimal

import numpy as np
import pytest

from backend.app.core.errors import DomainError
from backend.app.services.trust import testing as trust_testing
from backend.app.services.vision import calibration, health, impl, patchcore, store
from backend.app.services.vision.patchcore import PatchSettings
from tests.p1.synth import jpeg, make_product, make_scene

TINY = PatchSettings(backbone="tiny-random", input_size=128, coreset_ratio=0.25)


# ---- pure pieces ------------------------------------------------------------------------------

def test_thresholds_need_ten_samples():
    with pytest.raises(DomainError) as e:
        calibration.thresholds_from([0.3] * 9, "P", "pm-x")
    assert e.value.code.value == "TOO_FEW_SAMPLES" and e.value.details == {"have": 9, "need": 10}


def test_thresholds_are_ordered_with_documented_margin_and_band():
    held = [0.30, 0.31, 0.32, 0.33, 0.34, 0.35, 0.36, 0.37, 0.38, 0.40]
    t = calibration.thresholds_from(held, "P", "pm-x")
    spread = 0.10
    assert t.heldout_max == "0.400000"
    assert Decimal(t.margin) == Decimal(f"{max(0.05 * spread, 0.02 * 0.40):.6f}")  # 0.008 floor wins
    assert Decimal(t.band) == Decimal(f"{0.5 * spread:.6f}")
    assert Decimal(t.threshold_pass) == Decimal("0.408000")
    assert Decimal(t.threshold_unsure) == Decimal("0.458000")
    assert t.status == "provisional" and t.warning is None and t.n_samples == 10


def test_identical_scores_still_give_ordered_thresholds_and_a_warning():
    t = calibration.thresholds_from([0.5] * 12, "P", "pm-x")
    assert Decimal("0") < Decimal(t.threshold_pass) < Decimal(t.threshold_unsure)
    assert Decimal(t.margin) > 0 and Decimal(t.band) > 0
    assert "not meaningful" in t.warning


@pytest.mark.parametrize("score, expected", [
    ("0.100000", "pass"), ("0.410000", "pass"),  # equality goes to the better band
    ("0.410001", "unsure"), ("0.550000", "unsure"),
    ("0.550001", "fail"), ("9.000000", "fail"),
])
def test_band_boundaries(score, expected):
    assert calibration.band(score, "0.410000", "0.550000") == expected


def test_coreset_size_origin_and_model_version():
    rng = np.random.default_rng(0)
    feats = rng.normal(size=(4, 16, 8)).astype(np.float32)
    bank = patchcore.build_bank(feats, (4, 4), PatchSettings(backbone="tiny-random", coreset_ratio=0.25), ["a", "b", "c", "d"])
    assert bank.memory.shape == (16, 8) and bank.origin.shape == (16,)
    flat = feats.reshape(-1, 8)
    for row, o in zip(bank.memory, bank.origin):  # every row really comes from its origin sample
        assert any(np.array_equal(row, f) for f in feats[o])
    again = patchcore.build_bank(feats, (4, 4), bank.settings, [])
    assert again.model_version == bank.model_version and bank.model_version.startswith("pm-")
    other = patchcore.build_bank(flat.reshape(4, 16, 8) + 1, (4, 4), bank.settings, [])
    assert other.model_version != bank.model_version


def test_masked_score_ignores_glare_and_locks_when_mostly_hidden():
    amap = np.zeros((10, 10), np.float32)
    amap[0, 0] = 5.0  # a hot spot under glare
    amap[9, 9] = 1.0
    glare = np.zeros((10, 10), bool)
    glare[0, 0] = True
    assert patchcore.masked_score(amap, None) == 5.0
    assert patchcore.masked_score(amap, glare) == 1.0
    glare[:6] = True
    assert patchcore.masked_score(amap, glare) is None


def test_regions_report_boxes_and_percent_of_roi():
    amap = np.zeros((100, 100), np.float32)
    amap[10:20, 30:50] = 1.0
    [(box, pct)] = patchcore.regions(amap, 0.5, None)
    assert box == (30, 10, 20, 10) and pct == pytest.approx(2.0)


def test_outlier_rule_uses_mad_with_a_floor():
    ids = [f"s{i}" for i in range(10)]
    tight = [0.300000] * 9 + [0.304]  # tiny absolute variation: floor keeps it quiet
    assert health.outliers(ids, tight) == []
    held = [0.30, 0.31, 0.29, 0.30, 0.32, 0.31, 0.30, 0.29, 0.31, 0.90]
    [flag] = health.outliers(ids, held)
    assert flag.sample_id == "s9" and flag.reason == "outlier" and Decimal(flag.robust_z) > 3


def test_near_duplicates_by_embedding_and_by_bytes():
    rng = np.random.default_rng(1)
    feats = rng.normal(size=(5, 6, 4)).astype(np.float32)
    feats[3] = feats[1] + 1e-4
    ids = ["a", "b", "c", "d", "e"]
    flags = health.near_duplicates(ids, feats, ["h1", "h2", "h3", "h4", "h1"])
    got = {(f.sample_id, f.duplicate_of) for f in flags}
    assert ("e", "a") in got and ("d", "b") in got and len(got) == 2


# ---- the real service on synthetic rig photos -------------------------------------------------

PRODUCT = "P-DET"


@pytest.fixture(scope="module")
def trained():
    trust_testing.wipe()
    make_product(PRODUCT, input_size=128)
    for i in range(12):
        impl.add_sample("U-TEST", PRODUCT, jpeg(make_scene(seed=200 + i)), "owner")
    t = impl.train(PRODUCT)
    yield t
    trust_testing.wipe()


def test_bad_sample_photo_is_refused_and_not_stored(trained):
    before = len(impl.list_samples(PRODUCT))
    with pytest.raises(DomainError) as e:
        impl.add_sample("U-TEST", PRODUCT, jpeg(make_scene(seed=1, blur=21)), "owner")
    assert e.value.code.value == "GATE_FAILED" and e.value.details["messages"]
    assert len(impl.list_samples(PRODUCT)) == before


def test_too_few_samples_for_a_model():
    make_product("P-FEW")
    for i in range(3):
        impl.add_sample("U-TEST", "P-FEW", jpeg(make_scene(seed=300 + i)), "owner")
    with pytest.raises(DomainError) as e:
        impl.train("P-FEW")
    assert e.value.code.value == "TOO_FEW_SAMPLES"


def test_training_gives_a_current_pinnable_model(trained):
    pin = impl.current_model(PRODUCT)
    assert pin["model_version"] == trained.model_version and pin["status"] == "provisional"
    assert Decimal(trained.threshold_pass) < Decimal(trained.threshold_unsure)
    assert trained.n_samples == 12


def test_good_item_scores_low_and_stain_scores_high(trained):
    good = impl.detect([jpeg(make_scene(seed=777))], PRODUCT)
    bad = impl.detect([jpeg(make_scene(seed=777, defect="stain", defect_size=60))], PRODUCT)
    assert good.ok and bad.ok
    assert Decimal(bad.score) > Decimal(good.score)
    assert calibration.band(good.score, good.threshold_pass, good.threshold_unsure) == "pass"
    assert calibration.band(bad.score, bad.threshold_pass, bad.threshold_unsure) == "fail"
    assert bad.regions and Decimal(bad.regions[0].area_pct_of_roi) > 0
    assert bad.anomaly_map_path and (store.data_dir() / bad.anomaly_map_path).exists()


def test_scoring_is_deterministic_and_multi_frame_uses_the_median(trained):
    frames = [jpeg(make_scene(seed=s)) for s in (801, 802, 803)]
    singles = [Decimal(impl.detect([f], PRODUCT).score) for f in frames]
    combined = impl.detect(frames, PRODUCT)
    assert Decimal(combined.score) == sorted(singles)[1]
    assert impl.detect(frames, PRODUCT).score == combined.score


def test_gate_failure_and_glare_lock_are_not_scored(trained):
    blurred = impl.detect([jpeg(make_scene(seed=5, blur=21))], PRODUCT)
    assert not blurred.ok and blurred.reason == "gate_failed" and blurred.score is None
    glare = impl.detect([jpeg(make_scene(seed=5, glare_frac=0.4))], PRODUCT)
    assert not glare.ok and glare.reason == "glare_lock" and glare.gate.messages


def test_recalibration_keeps_history_and_removal_rebuilds(trained):
    again = impl.calibrate(PRODUCT)
    assert again.model_version == trained.model_version
    assert again.threshold_pass == trained.threshold_pass  # same samples, same held-out scores
    [info] = [m for m in impl.model_history(PRODUCT) if m["model_version"] == trained.model_version]
    assert len(info["calibrations"]) >= 2

    first = impl.list_samples(PRODUCT)[0]["sample_id"]
    impl.set_sample(PRODUCT, first, status="removed")
    rebuilt = impl.calibrate(PRODUCT)
    assert rebuilt.model_version != trained.model_version and rebuilt.n_samples == 11
    # scans of batches pinned to the old model still score with it
    old = impl.rescan_score([jpeg(make_scene(seed=777))], trained.model_version)
    assert old.model_version == trained.model_version
    impl.set_sample(PRODUCT, first, status="active")
    impl.calibrate(PRODUCT)


def test_health_check_flags_duplicates_and_odd_samples_and_respects_keep(trained):
    dup = impl.add_sample("U-TEST", PRODUCT, jpeg(make_scene(seed=200)), "owner")  # same photo again
    odd = impl.add_sample("U-TEST", PRODUCT, jpeg(make_scene(seed=999, defect="stain", defect_size=70)), "owner")
    flags = impl.health_check(PRODUCT)
    by_id = {f.sample_id: f for f in flags}
    assert by_id[dup["sample_id"]].reason == "near_duplicate"
    assert by_id[odd["sample_id"]].reason == "outlier"
    impl.set_sample(PRODUCT, odd["sample_id"], kept=True)
    assert odd["sample_id"] not in {f.sample_id for f in impl.health_check(PRODUCT)}
    for s in (dup, odd):
        impl.set_sample(PRODUCT, s["sample_id"], status="removed")


def test_a_changed_bank_file_is_refused(trained):
    row = impl._current_row(PRODUCT)
    path = store.data_dir() / row.path / "bank.npz"
    original = path.read_bytes()
    with np.load(path) as z:
        memory, origin, grid = z["memory"].copy(), z["origin"], z["grid"]
    memory[0, 0] += 1.0
    np.savez(path, memory=memory, origin=origin, grid=grid)
    store.load.cache_clear()
    try:
        with pytest.raises(DomainError) as e:
            impl.detect([jpeg(make_scene(seed=777))], PRODUCT)
        assert e.value.code.value == "NO_MODEL"
    finally:
        path.write_bytes(original)
        store.load.cache_clear()


def test_a_changed_inspection_region_needs_a_new_model():
    from backend.app.db.models_core import Product
    from backend.app.db.session import WriteSession
    from backend.app.schemas.batch import RoiTemplate

    make_product("P-ROI", input_size=128)
    for i in range(10):
        impl.add_sample("U-TEST", "P-ROI", jpeg(make_scene(seed=500 + i)), "owner")
    first = impl.train("P-ROI")
    with WriteSession.begin() as s:
        s.get(Product, "P-ROI").roi_json = RoiTemplate(x=250, y=130, w=460, h=460, ref_width=960,
                                                       ref_height=720).model_dump_json()
    with pytest.raises(DomainError) as e:
        impl.detect([jpeg(make_scene(seed=777))], "P-ROI")
    assert e.value.code.value == "NO_MODEL" and "region changed" in e.value.message
    rebuilt = impl.calibrate("P-ROI")
    assert rebuilt.model_version != first.model_version
    assert impl.detect([jpeg(make_scene(seed=777))], "P-ROI").ok


def test_unknown_product_has_no_model():
    with pytest.raises(DomainError) as e:
        impl.current_model("P-NOTHING")
    assert e.value.code.value == "NO_MODEL"
