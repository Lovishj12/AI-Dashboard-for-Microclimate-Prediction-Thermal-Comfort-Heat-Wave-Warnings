"""
Unit & Integration Tests for:
  1. Inter-Building Spatial Advection Dispersion Kernel (src/spatial_advection.py)
  2. Grid-Based Neighbourhood Coupling
  3. Daytime Albedo x Vegetation Interaction & Toggle Compatibility
  4. API Backward Compatibility (/api/campus/microclimate/current)
"""

import math
import numpy as np
from fastapi.testclient import TestClient

from src.api_server import app
from src.campus_microclimate import CampusMicroclimateEngine, compute_building_microclimate_delta
from src.spatial_advection import (
    compute_dispersion_kernel,
    compute_inter_building_advection,
    compute_source_delta_t,
    effective_release_height_m,
    evaluate_grid_advection,
    wind_transport_unit_vector,
)

client = TestClient(app)


def test_wind_transport_unit_vector_meteorological_convention():
    # 0 deg = wind FROM North -> blows South (0, -1)
    wx, wy = wind_transport_unit_vector(0.0)
    assert math.isclose(wx, 0.0, abs_tol=1e-9)
    assert math.isclose(wy, -1.0, abs_tol=1e-9)

    # 270 deg = wind FROM West -> blows East (+1, 0)
    wx, wy = wind_transport_unit_vector(270.0)
    assert math.isclose(wx, 1.0, abs_tol=1e-9)
    assert math.isclose(wy, 0.0, abs_tol=1e-9)

    # 360 deg wraps identically to 0 deg
    wx360, wy360 = wind_transport_unit_vector(360.0)
    assert math.isclose(wx360, 0.0, abs_tol=1e-9)
    assert math.isclose(wy360, -1.0, abs_tol=1e-9)


def test_dispersion_kernel_downwind_gt_upwind_and_distance_decay():
    # Wind from West (270 deg) -> blows East (+x)
    k_down_near = compute_dispersion_kernel(
        dx_m=80.0, dy_m=0.0, wind_speed_ms=2.5, wind_direction_deg=270.0,
        source_area_sqm=4000.0, release_height_m=3.0,
    )
    k_down_far = compute_dispersion_kernel(
        dx_m=200.0, dy_m=0.0, wind_speed_ms=2.5, wind_direction_deg=270.0,
        source_area_sqm=4000.0, release_height_m=3.0,
    )
    k_upwind = compute_dispersion_kernel(
        dx_m=-80.0, dy_m=0.0, wind_speed_ms=2.5, wind_direction_deg=270.0,
        source_area_sqm=4000.0, release_height_m=3.0,
    )
    assert k_down_near > k_down_far > 0.0
    assert k_down_near > 10.0 * k_upwind


def test_dispersion_kernel_self_and_cutoff_and_calm_wind():
    # Self-interaction excluded
    assert compute_dispersion_kernel(0.0, 0.0, 2.0, 180.0, 3000.0, 3.0) == 0.0
    # Beyond cutoff radius
    assert compute_dispersion_kernel(600.0, 0.0, 2.0, 270.0, 3000.0, 3.0, max_distance_m=500.0) == 0.0
    # Calm wind (0.0 m/s) must not divide by zero
    dt_calm = compute_source_delta_t(sensible_heat_kw=500.0, source_area_sqm=4000.0, wind_speed_ms=0.0)
    assert math.isfinite(dt_calm) and dt_calm > 0.0


def test_release_height_attenuation():
    h_wall = effective_release_height_m(15.0, release_height_factor=1.0)
    h_roof = effective_release_height_m(15.0, release_height_factor=0.7)
    assert h_wall == 3.0 and h_roof == 16.5

    k_wall = compute_dispersion_kernel(60.0, 0.0, 2.0, 270.0, 3000.0, h_wall)
    k_roof = compute_dispersion_kernel(60.0, 0.0, 2.0, 270.0, 3000.0, h_roof)
    assert k_wall > k_roof


def test_inter_building_advection_and_grid_coupling():
    bldgs = [
        {
            "id": "source_a", "name": "Source A",
            "latitude": 22.3149, "longitude": 87.3105,
            "area_sqm": 5000.0, "height_m": 12.0,
            "sky_view_factor": 0.9, "impervious_fraction": 0.7,
            "heat_rejection_kw": 1200.0, "sensible_fraction": 1.0, "release_height_factor": 1.0,
        },
        {
            "id": "east_forest", "name": "East Forest",
            "latitude": 22.3149, "longitude": 87.3115,  # ~103 m East
            "area_sqm": 4000.0, "height_m": 3.0,
            "sky_view_factor": 0.95, "impervious_fraction": 0.1,
            "heat_rejection_kw": 0.0, "sensible_fraction": 1.0, "release_height_factor": 1.0,
        },
        {
            "id": "west_hostel", "name": "West Hostel",
            "latitude": 22.3149, "longitude": 87.3095,  # ~103 m West
            "area_sqm": 4000.0, "height_m": 10.0,
            "sky_view_factor": 0.9, "impervious_fraction": 0.5,
            "heat_rejection_kw": 0.0, "sensible_fraction": 1.0, "release_height_factor": 1.0,
        },
    ]
    # Wind from West (270 deg) -> East Forest is downwind, West Hostel is upwind
    res = compute_inter_building_advection(bldgs, wind_speed_ms=2.0, wind_direction_deg=270.0)
    assert res["advected_delta_c"]["east_forest"] > res["advected_delta_c"]["west_hostel"]
    assert res["advected_delta_c"]["source_a"] == 0.0  # No self-heating in advection

    grid = evaluate_grid_advection(bldgs, wind_speed_ms=2.0, wind_direction_deg=270.0, cell_size_m=50.0)
    assert grid["n_cells"] > 0


def test_interaction_and_spatial_coupling_toggles():
    d_a = compute_building_microclimate_delta(
        albedo=0.15, vegetation_fraction=0.60, impervious_fraction=0.30, sky_view_factor=0.85,
        solar_radiation_wm2=700.0, wind_speed_ms=2.0, anthropogenic_heat_flux_wm2=60.0,
        mode="ai", model_variant="A", advected_hvac_delta_c=0.05,
    )
    d_b = compute_building_microclimate_delta(
        albedo=0.15, vegetation_fraction=0.60, impervious_fraction=0.30, sky_view_factor=0.85,
        solar_radiation_wm2=700.0, wind_speed_ms=2.0, anthropogenic_heat_flux_wm2=60.0,
        mode="ai", model_variant="B", advected_hvac_delta_c=0.05,
    )
    d_c = compute_building_microclimate_delta(
        albedo=0.15, vegetation_fraction=0.60, impervious_fraction=0.30, sky_view_factor=0.85,
        solar_radiation_wm2=700.0, wind_speed_ms=2.0, anthropogenic_heat_flux_wm2=60.0,
        mode="ai", model_variant="C", advected_hvac_delta_c=0.05,
    )
    assert d_a["components"]["interaction_effect"] == 0.0
    assert d_a["components"]["advected_hvac_effect"] == 0.0
    assert d_b["components"]["interaction_effect"] != 0.0
    assert d_b["components"]["advected_hvac_effect"] == 0.0
    assert d_c["components"]["interaction_effect"] == 0.0
    assert d_c["components"]["advected_hvac_effect"] == 0.05
    assert d_a["components"]["anthropogenic_ac_effect"] == d_c["components"]["anthropogenic_ac_effect"]


def test_campus_engine_and_api_toggles():
    engine = CampusMicroclimateEngine()
    res_a = engine.evaluate_all_buildings(
        39.0, 55.0, 1.5, 750.0, mode="ai", model_variant="A", regional_wind_direction_deg=180.0,
    )
    res_c = engine.evaluate_all_buildings(
        39.0, 55.0, 1.5, 750.0, mode="ai", model_variant="C", regional_wind_direction_deg=180.0,
    )
    assert res_c["model_config"]["spatial_coupling_enabled"] is True
    assert res_a["model_config"]["spatial_coupling_enabled"] is False
    assert all(b["delta_components"]["advected_hvac_effect"] == 0.0 for b in res_a["buildings"])
    assert any(b["delta_components"]["advected_hvac_effect"] > 0.0 for b in res_c["buildings"])

    r = client.get("/api/campus/microclimate/current?mode=ai&model_variant=C")
    assert r.status_code == 200
    payload = r.json()
    assert "buildings" in payload and "campus_summary" in payload
    assert payload["model_config"]["model_variant"] == "C"
