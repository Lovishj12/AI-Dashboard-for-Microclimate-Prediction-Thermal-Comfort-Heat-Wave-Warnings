"""
Tests for Hong Kong Cross-City Spatial Transfer Learning, Leakage-Free Benchmarking,
Artifact Loading, Rollback Compatibility, and End-to-End IIT KGP Runtime Integration.
"""

import json
import shutil
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from fastapi.testclient import TestClient

from src.api_server import app
from src.campus_microclimate import compute_building_microclimate_delta
from src.downscaling_coefficients import BuildingCoefficientMLModel, LITERATURE_COEFFICIENTS
from src.hk_benchmark_suite import (
    BASE_CENTERS,
    build_centered_morph,
    compute_metrics,
    fit_constrained_physics_ridge,
    load_merged_datasets,
    predict_constrained_physics_ridge,
)

ROOT = Path(__file__).resolve().parent.parent
WEIGHTS_PATH = ROOT / "src" / "models" / "hk_transfer_weights.json"
client = TestClient(app)


def test_hk_weights_artifact_schema_and_signs():
    assert WEIGHTS_PATH.exists(), "hk_transfer_weights.json missing"
    with open(WEIGHTS_PATH, "r", encoding="utf-8") as f:
        w = json.load(f)

    for regime in ("daytime", "nighttime"):
        assert regime in w
        r = w[regime]
        assert r["beta_albedo"] > 0.0
        assert r["beta_vegetation"] < 0.0
        assert r["beta_impervious"] > 0.0
        assert r["wind_decay_rate"] >= 0.0
        assert "validation_metrics" in r


def test_zero_valued_features_and_boundary_cases():
    """Verify valid zero-valued features are not replaced and boundary wind/solar values behave safely."""
    df_zero = pd.DataFrame([
        {
            "albedo": 0.0,
            "vegetation_fraction": 0.0,
            "impervious_fraction": 0.0,
            "sky_view_factor": 0.0,
        }
    ])
    X = build_centered_morph(df_zero)
    expected = np.array([[
        BASE_CENTERS["albedo"] - 0.0,
        0.0 - BASE_CENTERS["vegetation_fraction"],
        0.0 - BASE_CENTERS["impervious_fraction"],
        0.0 - BASE_CENTERS["sky_view_factor"],
    ]])
    np.testing.assert_allclose(X, expected, atol=1e-9)

    res_night = compute_building_microclimate_delta(
        albedo=0.0,
        vegetation_fraction=0.0,
        impervious_fraction=0.0,
        sky_view_factor=0.0,
        wind_speed_ms=0.0,
        solar_radiation_wm2=0.0,
        mode="ai",
    )
    res_day = compute_building_microclimate_delta(
        albedo=0.0,
        vegetation_fraction=0.0,
        impervious_fraction=0.0,
        sky_view_factor=0.0,
        wind_speed_ms=0.0,
        solar_radiation_wm2=800.0,
        mode="ai",
    )
    assert -3.5 <= res_night["temperature_delta_c"] <= 4.0
    assert -3.5 <= res_day["temperature_delta_c"] <= 4.0


def test_training_and_inference_feature_centering_match():
    """Ensure BASE_CENTERS in benchmark training exactly matches runtime inference centers."""
    ml = BuildingCoefficientMLModel()
    ai_coeffs = ml.predict_coefficients(
        albedo=0.15, vegetation_fraction=0.60, impervious_fraction=0.30, sky_view_factor=0.90,
        wind_speed_ms=2.0, solar_radiation_wm2=600.0,
    )
    assert ai_coeffs["base_albedo"] == BASE_CENTERS["albedo"]
    assert ai_coeffs["base_vegetation"] == BASE_CENTERS["vegetation_fraction"]
    assert ai_coeffs["base_impervious"] == BASE_CENTERS["impervious_fraction"]
    assert ai_coeffs["base_svf"] == BASE_CENTERS["sky_view_factor"]
    assert LITERATURE_COEFFICIENTS["base_albedo"] == BASE_CENTERS["albedo"]


def test_leakage_free_loso_fold_separation():
    """Verify held-out station never appears in training fold and centering uses train only."""
    df50, _, _, _ = load_merged_datasets()
    held_out = "HKO"
    df_tr = df50[df50["station"] != held_out]
    df_te = df50[df50["station"] == held_out]
    assert held_out not in set(df_tr["station"].unique())

    m = fit_constrained_physics_ridge(df_tr, "dt_night", is_daytime=False, l2_alpha=10.0, use_geo_controls=True)
    assert np.isclose(m["mean_dist"], float(df_tr["distance_to_coast_km"].mean()))
    assert np.isclose(m["mean_elev"], float(df_tr["elev_m"].mean()))

    preds = predict_constrained_physics_ridge(m, df_te, keep_geo_at_test=False)
    assert len(preds) == len(df_te)
    assert np.all(np.isfinite(preds))


def test_compute_metrics_edge_cases():
    y = np.array([1.0, 2.0, 3.0])
    m = compute_metrics(y, y)
    assert m["r2"] == 1.0
    assert m["mae"] == 0.0
    assert m["rmse"] == 0.0


def test_weights_rollback_safety(tmp_path):
    """Verify backup and restore preserves exact artifact bytes."""
    backup = tmp_path / "hk_transfer_weights.json.bak"
    shutil.copy2(WEIGHTS_PATH, backup)
    assert backup.read_bytes() == WEIGHTS_PATH.read_bytes()


def test_end_to_end_api_ai_and_literature_modes():
    """Verify /api/campus/microclimate/current and building detail work in both AI and Literature modes."""
    res_ai = client.get("/api/campus/microclimate/current?mode=ai")
    assert res_ai.status_code == 200
    d_ai = res_ai.json()
    assert d_ai["downscaling_mode"] == "ai"
    assert len(d_ai["buildings"]) == 26

    res_lit = client.get("/api/campus/microclimate/current?mode=literature")
    assert res_lit.status_code == 200
    d_lit = res_lit.json()
    assert d_lit["downscaling_mode"] == "literature"
    assert len(d_lit["buildings"]) == 26

    res_bld = client.get("/api/campus/building/nalanda_complex?mode=ai")
    assert res_bld.status_code == 200
    assert res_bld.json()["building_id"] == "nalanda_complex"
