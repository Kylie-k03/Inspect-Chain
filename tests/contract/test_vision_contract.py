"""Contract tests for vision and capture (P1). The SAME tests run against stub.py and impl.py.

impl.py is skipped until it exists. Real implementations expose test hooks:
  contract_setup(product_id) -> prepares a product with a model (memory bank + thresholds)
  contract_good_frame() / contract_bad_frame() -> encoded image bytes
"""

from __future__ import annotations

import importlib
import re

import pytest

from backend.app.core.errors import DomainError
from backend.app.schemas.batch import ModelPin
from backend.app.schemas.detection import DetectionResult, GateResult, SampleFlag, Thresholds

SIX = re.compile(r"^\d+\.\d{6}$")
JPEG_LIKE = b"\xff\xd8\xff\xe0" + b"stub-frame-bytes" * 8


def _load(area: str, kind: str):
    name = f"backend.app.services.{area}.{kind}"
    try:
        return importlib.import_module(name)
    except ModuleNotFoundError as exc:
        if exc.name == name:
            pytest.skip(f"{name} not shipped yet")
        raise


@pytest.fixture(params=["stub", "impl"])
def vision(request):
    mod = _load("vision", request.param)
    product = "P-CONTRACT"
    if hasattr(mod, "contract_setup"):
        mod.contract_setup(product)
    mod.contract_product = product
    mod.frame = mod.contract_good_frame() if hasattr(mod, "contract_good_frame") else JPEG_LIKE
    return mod


@pytest.fixture(params=["stub", "impl"])
def capture(request):
    return _load("capture", request.param)


def test_detect_returns_six_decimal_strings(vision):
    r = vision.detect([vision.frame], vision.contract_product)
    assert isinstance(r, DetectionResult) and r.ok
    assert SIX.fullmatch(r.score) and SIX.fullmatch(r.threshold_pass) and SIX.fullmatch(r.glare_masked_pct)
    assert all(SIX.fullmatch(reg.area_pct_of_roi) for reg in r.regions)
    assert r.model_version


def test_detect_is_deterministic(vision):
    a = vision.detect([vision.frame], vision.contract_product)
    b = vision.detect([vision.frame], vision.contract_product)
    assert a.score == b.score and a.model_version == b.model_version


def test_unknown_product_has_no_model(vision):
    with pytest.raises(DomainError) as e:
        vision.detect([vision.frame], "NO-MODEL")
    assert e.value.code.value == "NO_MODEL"


def test_current_model_is_a_valid_pin(vision):
    ModelPin.model_validate(vision.current_model(vision.contract_product))


def test_calibrate_gives_ordered_thresholds(vision):
    t = vision.calibrate(vision.contract_product)
    assert isinstance(t, Thresholds) and t.status == "provisional"
    from decimal import Decimal
    assert Decimal("0") < Decimal(t.threshold_pass) < Decimal(t.threshold_unsure)


def test_health_check_returns_flags(vision):
    flags = vision.health_check(vision.contract_product)
    assert isinstance(flags, list) and all(isinstance(f, SampleFlag) for f in flags)


def test_pending_scans_is_a_list_of_serials(vision):
    p = vision.pending_scans("B-CONTRACT")
    assert isinstance(p, list) and all(isinstance(s, str) for s in p)


@pytest.mark.parametrize("bad", [b"", b"not an image", b"\x00" * 50])
def test_quality_gate_never_raises_on_bad_bytes(capture, bad):
    g = capture.quality_gate(bad, "P-CONTRACT")
    assert isinstance(g, GateResult) and g.ok is False and g.messages
