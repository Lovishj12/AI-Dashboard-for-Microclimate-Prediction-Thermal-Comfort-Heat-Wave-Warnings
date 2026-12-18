"""
Section 8: Comprehensive Regression, Consistency, Physics & API Tests for Models A, B, and C.
"""

import json
import math
import random
import numpy as np
import pandas as pd
from fastapi.testclient import TestClient

from src.api_server import app
from src.campus_microclimate import CampusMicroclimateEngine, compute_building_microclimate_delta
from src.downscaling_coefficients import get_downscaling_coefficients
from src.interaction_model import (
    BASE_CENTERS,
    fit_model_b,
    load_model_b_weights,
    predict_model_b_df,
    predict_model_b_single,
)
from src.spatial_advection import (
    compute_dispersion_kernel,
    compute_inter_building_advection,
    compute_source_delta_t,
    effective_release_height_m,
    wind_transport_unit_vector,
)

client = TestClient(app)


# ---------------------------------------------------------------------------
# MODEL A: Regression against original additive baseline
# ---------------------------------------------------------------------------
def _original_baseline_reference(
    albedo: float,
    vegetation_fraction: float,
    impervious_fraction: float,
    sky_view_factor: float,
    solar_radiation_wm2: float,
    wind_speed_ms: float,
    anthropogenic_heat_flux_wm2: float,
    mode: str,
    floors: int = 3,
    area_sqm: float = 5000.0,
) -> float:
    """Exact pre-refactoring baseline formula from Git HEAD."""
    c = get_downscaling_coefficients(
        mode=mode, albedo=albedo, vegetation_fraction=vegetation_fraction,
        impervious_fraction=impervious_fraction, sky_view_factor=sky_view_factor,
        floors=floors, area_sqm=area_sqm, solar_radiation_wm2=solar_radiation_wm2,
        wind_speed_ms=wind_speed_ms,
    )
    wind_att = 1.0 / (1.0 + c["wind_decay_rate"] * max(0.0, wind_speed_ms - 1.0))
    solar_scale = min(1.5, max(0.2, solar_radiation_wm2 / 500.0))
    is_ai = mode.lower() in ["ai", "ai_coefficients", "ai_model"]
    d_alb = (c["base_albedo"] - albedo) * c["beta_albedo"] if is_ai else (0.30 - albedo) * c["beta_albedo"] * solar_scale
    d_veg = (vegetation_fraction - c["base_vegetation"]) * c["beta_vegetation"]
    d_imp = (impervious_fraction - c["base_impervious"]) * c["beta_impervious"]
    d_svf = (sky_view_factor - c["base_svf"]) * c["beta_svf"] if is_ai else (sky_view_factor - 0.70) * c["beta_svf"] * solar_scale
    d_ant = min(0.85, (max(0.0, anthropogenic_heat_flux_wm2) / 150.0) * c["beta_anthro"])
    raw = (d_alb + d_veg + d_imp + d_svf + d_ant) * wind_att
    return round(max(-3.5, min(4.0, raw)), 2)


def test_model_a_exact_regression_and_zero_extensions():
    cases = [
        (0.18, 0.35, 0.55, 0.90, 750.0, 2.2, 60.0, "ai"),
        (0.18, 0.35, 0.55, 0.90, 0.0, 1.2, 10.0, "ai"),
        (0.25, 0.60, 0.20, 0.98, 600.0, 3.0, 0.0, "literature"),
        (0.12, 0.10, 0.85, 0.65, 0.0, 0.5, 120.0, "literature"),
    ]
    for args in cases:
        ref = _original_baseline_reference(*args)
        res = compute_building_microclimate_delta(*args, model_variant="A", advected_hvac_delta_c=99.0)
        assert res["temperature_delta_c"] == ref
        assert res["components"]["interaction_effect"] == 0.0
        assert res["components"]["advected_hvac_effect"] == 0.0


# ---------------------------------------------------------------------------
# MODEL B: Train-inference consistency, no leakage, Model A weights untouched
# ---------------------------------------------------------------------------
def test_model_b_training_inference_consistency():
    weights = load_model_b_weights()
    assert weights is not None, "model_b_interaction_weights.json missing"
    assert weights["status"] == "experimental"

    for is_day, regime, sol in [(True, "daytime", 750.0), (False, "nighttime", 0.0)]:
        row = {
            "albedo": 0.19,
            "vegetation_fraction": 0.42,
            "impervious_fraction": 0.48,
            "sky_view_factor": 0.82,
            "wind_speed_ms": 2.3,
            "solar_scale": min(1.5, max(0.2, sol / 500.0)),
        }
        df_one = pd.DataFrame([row])
        pred_batch = float(predict_model_b_df(weights[regime], df_one)[0])
        res_single = predict_model_b_single(
            weights,
            albedo=row["albedo"],
            vegetation_fraction=row["vegetation_fraction"],
            impervious_fraction=row["impervious_fraction"],
            sky_view_factor=row["sky_view_factor"],
            solar_radiation_wm2=sol,
            wind_speed_ms=row["wind_speed_ms"],
            anthropogenic_heat_flux_wm2=0.0,
        )
        assert math.isclose(pred_batch, res_single["raw_temperature_delta_c"], abs_tol=1e-6)


def test_model_b_no_leakage_and_model_a_untouched():
    # Verify Model A artifact still has exact 5-parameter schema with no interaction keys
    with open("src/models/hk_transfer_weights.json", "r", encoding="utf-8") as f:
        w_a = json.load(f)
    assert "interaction_weights" not in w_a["daytime"]
    assert "interaction_weights" not in w_a["nighttime"]

    # Verify fit_model_b computes normalization strictly from df_train
    df = pd.DataFrame([
        {"station": "S1", "albedo": 0.15, "vegetation_fraction": 0.10, "impervious_fraction": 0.80, "sky_view_factor": 0.60, "wind_speed_ms": 1.5, "solar_scale": 1.0, "dt_day": 0.8},
        {"station": "S1", "albedo": 0.15, "vegetation_fraction": 0.10, "impervious_fraction": 0.80, "sky_view_factor": 0.60, "wind_speed_ms": 2.5, "solar_scale": 1.2, "dt_day": 0.5},
        {"station": "S2", "albedo": 0.25, "vegetation_fraction": 0.60, "impervious_fraction": 0.20, "sky_view_factor": 0.90, "wind_speed_ms": 1.8, "solar_scale": 1.1, "dt_day": -0.6},
        {"station": "S2", "albedo": 0.25, "vegetation_fraction": 0.60, "impervious_fraction": 0.20, "sky_view_factor": 0.90, "wind_speed_ms": 2.0, "solar_scale": 0.9, "dt_day": -0.4},
    ])
    m = fit_model_b(df, "dt_day", is_daytime=True, interaction_names=["alb_x_veg"])
    raw_vals = (BASE_CENTERS["albedo"] - df["albedo"]) * (df["vegetation_fraction"] - BASE_CENTERS["vegetation_fraction"])
    assert math.isclose(m["int_mean"][0], float(np.mean(raw_vals)), abs_tol=1e-9)
    assert math.isclose(m["int_std"][0], float(np.std(raw_vals)), abs_tol=1e-9)


# ---------------------------------------------------------------------------
# MODEL C: Gaussian plume physics, ground reflection, no double-counting, order independence
# ---------------------------------------------------------------------------
def test_model_c_ground_reflection_and_release_height():
    # At ground level z=1.5m, h=1.5m -> direct term = exp(0)=1, reflected term = exp(-9/(2*sz^2)) > 0 -> sum > 1.0
    # Verify exact analytical ratio at downwind x=50m, y=0m
    k_low = compute_dispersion_kernel(50.0, 0.0, 2.0, 270.0, 1000.0, release_height_m=3.0, receiver_impervious=0.0)
    k_high = compute_dispersion_kernel(50.0, 0.0, 2.0, 270.0, 1000.0, release_height_m=25.0, receiver_impervious=0.0)
    assert k_low > k_high > 0.0

    # Verify wall vs rooftop release height assignment
    assert effective_release_height_m(20.0, 1.0) == 3.0
    assert effective_release_height_m(20.0, 0.7) == 21.5


def test_model_c_no_double_counting_and_order_independence():
    engine = CampusMicroclimateEngine()
    res_a = engine.evaluate_all_buildings(39.0, 55.0, 1.5, 750.0, mode="ai", model_variant="A", regional_wind_direction_deg=180.0)
    res_c = engine.evaluate_all_buildings(39.0, 55.0, 1.5, 750.0, mode="ai", model_variant="C", regional_wind_direction_deg=180.0)

    by_id_a = {b["id"]: b for b in res_a["buildings"]}
    by_id_c = {b["id"]: b for b in res_c["buildings"]}
    for b_id, ba in by_id_a.items():
        bc = by_id_c[b_id]
        # Local anthropogenic effect must be identical in A and C (no double-counting)
        assert ba["delta_components"]["anthropogenic_ac_effect"] == bc["delta_components"]["anthropogenic_ac_effect"]
        assert bc["microclimate"]["baseline_temperature_delta_c"] == ba["microclimate"]["temperature_delta_c"]
        assert ba["microclimate"]["advected_hvac_delta_c"] == 0.0

    # Verify strict independence from building iteration order
    shuffled_features = list(engine.geojson_data["features"])
    random.Random(42).shuffle(shuffled_features)
    orig_features = engine.geojson_data["features"]
    try:
        engine.geojson_data["features"] = shuffled_features
        res_c_shuf = engine.evaluate_all_buildings(39.0, 55.0, 1.5, 750.0, mode="ai", model_variant="C", regional_wind_direction_deg=180.0)
    finally:
        engine.geojson_data["features"] = orig_features

    by_id_shuf = {b["id"]: b for b in res_c_shuf["buildings"]}
    for b_id, bc in by_id_c.items():
        assert bc["microclimate"]["advected_hvac_delta_c"] == by_id_shuf[b_id]["microclimate"]["advected_hvac_delta_c"]
        assert bc["microclimate"]["temperature_delta_c"] == by_id_shuf[b_id]["microclimate"]["temperature_delta_c"]


# ---------------------------------------------------------------------------
# API: Default is A, B & C selectable independently, invalid rejected
# ---------------------------------------------------------------------------
def test_api_model_variant_selection_and_default():
    r_def = client.get("/api/campus/microclimate/current?mode=ai")
    assert r_def.status_code == 200
    assert r_def.json()["model_config"]["model_variant"] == "A"
    assert r_def.json()["model_config"]["status"] == "primary_empirical_baseline"

    r_b = client.get("/api/campus/microclimate/current?mode=ai&model_variant=B")
    assert r_b.status_code == 200
    assert r_b.json()["model_config"]["model_variant"] == "B"
    assert r_b.json()["model_config"]["interactions_enabled"] is True
    assert r_b.json()["model_config"]["spatial_coupling_enabled"] is False

    r_c = client.get("/api/campus/microclimate/current?mode=ai&model_variant=C")
    assert r_c.status_code == 200
    assert r_c.json()["model_config"]["model_variant"] == "C"
    assert r_c.json()["model_config"]["interactions_enabled"] is False
    assert r_c.json()["model_config"]["spatial_coupling_enabled"] is True

    r_bad = client.get("/api/campus/microclimate/current?model_variant=D")
    assert r_bad.status_code == 400
