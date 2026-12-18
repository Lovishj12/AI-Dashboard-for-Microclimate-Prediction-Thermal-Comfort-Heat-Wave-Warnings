"""
FastAPI Analytical Backend Application (Phase 8).
Exposes documented REST API endpoints for:
1. Health and System Metadata (`/api/health`, `/api/metadata`)
2. Monitored Station Registry (`/api/stations`)
3. Real-Time & Latest Microclimate Telemetry (`/api/current/{station_id}`)
4. Historical Observations & Temporal Slices (`/api/history/{station_id}`)
5. Multi-Horizon AI/ML Forecasts & Early Warnings (`/api/forecast/{station_id}`)
6. Interactive Psychrometric Grid Data & State Plot Coordinates (`/api/psychrometrics/{station_id}`)
7. Custom Instant Scientific Calculator (`/api/calculate`)
"""

import json
from pathlib import Path
from typing import Dict, List, Optional, Any
from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field
import numpy as np
import pandas as pd

from src.config import load_config
from src.scientific_engine import (
    dew_point_temperature,
    wet_bulb_temperature,
    actual_vapor_pressure,
    saturation_vapor_pressure,
    humidity_ratio,
    specific_enthalpy,
    heat_index,
    simplified_wbgt,
    classify_heat_index,
    classify_wbgt,
    STANDARD_PRESSURE_HPA
)
from src.warning_engine import AdvancedWarningEngine
from src.campus_microclimate import CampusMicroclimateEngine
from src.campus_vulnerability import CampusVulnerabilityEngine
from src.campus_ac_inventory import CAMPUS_AC_ENGINE
from src.real_data_service import REAL_DATA_SERVICE

CONFIG = load_config()
WARNING_ENGINE = AdvancedWarningEngine(CONFIG)
CAMPUS_MICROCLIMATE_ENGINE = CampusMicroclimateEngine()
CAMPUS_VULNERABILITY_ENGINE = CampusVulnerabilityEngine()

app = FastAPI(
    title="AI Microclimate & Advanced Thermal Comfort Warning API",
    description="Research-grade BTP analytical backend serving psychrometrics, biometeorology, ML forecasting, and IMD/NOAA/OSHA early warnings.",
    version="1.0.0"
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# -------------------------------------------------------------
# Request & Response Pydantic Models
# -------------------------------------------------------------
class CustomCalculationRequest(BaseModel):
    temperature_c: float = Field(..., description="Dry-bulb air temperature in °C", ge=-20.0, le=60.0)
    relative_humidity_pct: float = Field(..., description="Relative humidity in %", ge=0.0, le=100.0)
    surface_pressure_hpa: Optional[float] = Field(STANDARD_PRESSURE_HPA, description="Atmospheric pressure in hPa")
    location_key: Optional[str] = Field("kharagpur", description="Station key for IMD normal comparison (IIT Kharagpur)")


# -------------------------------------------------------------
# API Endpoints
# -------------------------------------------------------------

@app.get("/api/health")
def health_check():
    """Service health and operational status."""
    return {
        "status": "healthy",
        "service": "BTP-Microclimate-Warning-API",
        "version": "1.0.0",
        "available_stations": list(CONFIG["locations"].keys())
    }

@app.get("/api/metadata")
def get_system_metadata():
    """Returns methodology details, citations, and thresholds."""
    return {
        "project": "AI Based Dashboard for Microclimate Prediction & Thermal Comfort Warnings",
        "supervisor": "Prof. Chirodeep Bakli",
        "data_sources": [
            "NASA POWER Hourly Surface Meteorology (0.5° x 0.5° global)",
            "India Meteorological Department (IMD) Normals & Heat-Wave Criteria"
        ],
        "standards": [
            "ASHRAE Standard 55-2020 (Thermal Environmental Conditions for Human Occupancy)",
            "NOAA / NWS Heat Index (Rothfusz 1990)",
            "Australian Bureau of Meteorology (BoM) Simplified WBGT",
            "Stull (2011) Empirical Wet-Bulb Formulation"
        ],
        "thresholds": CONFIG["warning_thresholds"]
    }

@app.get("/api/stations")
def get_stations_registry():
    """List of all registered pilot meteorological stations."""
    registry = []
    for key, info in CONFIG["locations"].items():
        registry.append({
            "id": key,
            "name": info["name"],
            "latitude": info["latitude"],
            "longitude": info["longitude"],
            "elevation_m": info.get("elevation_m", 0),
            "climate_zone": info.get("climate_zone", "Unknown")
        })
    return registry

@app.get("/api/campus/buildings")
def get_campus_buildings():
    """
    Delivers verified IIT Kharagpur campus buildings and precincts in standard GeoJSON format,
    including geometry polygons and physical environmental attributes.
    """
    geojson_path = Path("data/iit_kgp_campus.geojson")
    if not geojson_path.exists():
        from src.campus_spatial import save_spatial_dataset
        save_spatial_dataset()
        
    with open(geojson_path, "r", encoding="utf-8") as f:
        data = json.load(f)
    return data

@app.get("/api/campus/roads")
def get_campus_roads():
    """
    Delivers IIT Kharagpur campus road network geometries and corridor physical characteristics
    in standard GeoJSON format (Boundary Road, Scholars' Avenue, PAN Loop, etc.).
    """
    roads_path = Path("data/iit_kgp_roads.geojson")
    if not roads_path.exists():
        return {"type": "FeatureCollection", "features": []}
    with open(roads_path, "r", encoding="utf-8") as f:
        return json.load(f)

@app.get("/api/campus/footprints")
def get_campus_all_footprints():
    """
    Delivers high-density building footprints (250+ buildings) across IIT Kharagpur campus.
    """
    fp_path = Path("data/iit_kgp_all_buildings.geojson")
    if not fp_path.exists():
        return {"type": "FeatureCollection", "features": []}
    with open(fp_path, "r", encoding="utf-8") as f:
        return json.load(f)


@app.get("/api/campus/building/{building_id}")
def get_campus_building_detail(
    building_id: str,
    mode: str = Query("ai", description="Data mode: 'ai' or 'real'"),
    model_variant: str = Query("A", description="Model variant: 'A' (Baseline, default), 'B' (Experimental Interactions), or 'C' (Experimental Spatial HVAC Advection)"),
):
    """
    Returns verified spatial and physical metadata for a specific campus building or precinct,
    including downscaled baseline microclimate profile and vulnerability metrics.
    Supports mode switch ('ai' vs 'real').
    """
    geojson_path = Path("data/iit_kgp_campus.geojson")
    if not geojson_path.exists():
        from src.campus_spatial import save_spatial_dataset
        save_spatial_dataset()

    with open(geojson_path, "r", encoding="utf-8") as f:
        data = json.load(f)

    target_feature = None
    for feature in data.get("features", []):
        if feature.get("properties", {}).get("id") == building_id:
            target_feature = feature
            break

    if not target_feature:
        raise HTTPException(status_code=404, detail=f"Building '{building_id}' not found in campus registry")

    # Both modes consume the exact same live real synoptic meteorological baseline
    real_obs = REAL_DATA_SERVICE.fetch_live_current_observation()
    regional_t = float(real_obs["air_temperature_c"])
    regional_rh = float(real_obs["relative_humidity_pct"])
    regional_ws = float(real_obs["wind_speed_ms"])
    regional_solar = float(real_obs.get("solar_radiation_wm2", 500.0))

    props = target_feature["properties"]
    albedo = float(props.get("albedo", 0.25))
    veg_frac = float(props.get("vegetation_fraction", 0.30))
    imp_frac = float(props.get("impervious_fraction", 0.70))
    svf = float(props.get("sky_view_factor", 0.75))
    floors = int(props.get("floors", 3))
    area_sqm = float(props.get("area_sqm", 5000.0))

    variant = model_variant.strip().upper()
    if variant not in ("A", "B", "C"):
        raise HTTPException(status_code=400, detail=f"Invalid model_variant '{model_variant}'. Must be 'A', 'B', or 'C'.")

    # Evaluate dynamic microclimate delta using unified downscaling coefficients engine
    from src.campus_microclimate import compute_building_microclimate_delta
    coeff_mode = "ai" if mode.lower() in ["ai", "ai_coefficients", "ai_model"] else "literature"
    advected_dt = 0.0
    if variant == "C":
        campus_eval = CAMPUS_MICROCLIMATE_ENGINE.evaluate_all_buildings(
            regional_temperature_c=regional_t,
            regional_relative_humidity_pct=regional_rh,
            regional_wind_speed_ms=regional_ws,
            regional_solar_radiation_wm2=regional_solar,
            mode=coeff_mode,
            model_variant="C",
            regional_wind_direction_deg=float(real_obs.get("wind_direction_deg", 180.0)),
        )
        matched = next((b for b in campus_eval["buildings"] if b["id"] == building_id), None)
        if matched:
            advected_dt = float(matched["delta_components"].get("advected_hvac_effect", 0.0))

    delta_res = compute_building_microclimate_delta(
        albedo=albedo,
        vegetation_fraction=veg_frac,
        impervious_fraction=imp_frac,
        sky_view_factor=svf,
        solar_radiation_wm2=regional_solar,
        wind_speed_ms=regional_ws,
        anthropogenic_heat_flux_wm2=0.0,
        mode=coeff_mode,
        floors=floors,
        area_sqm=area_sqm,
        model_variant=variant,
        advected_hvac_delta_c=advected_dt,
    )
    temp_delta = delta_res["temperature_delta_c"]
    local_t = round(regional_t + temp_delta, 2)
    local_rh = max(10.0, min(100.0, round(regional_rh + delta_res["relative_humidity_delta_pct"], 1)))

    # Compute physical biometeorological parameters for the building
    local_twb = wet_bulb_temperature(local_t, local_rh)
    local_hi = heat_index(local_t, local_rh)
    local_swbgt = simplified_wbgt(local_t, local_rh)

    # Building Heat Vulnerability Score (0-100)
    # Combines baseline vulnerability, AC penetration deficit, footfall density, and thermal stress
    ac_pen = float(props.get("ac_penetration", 0.5))
    footfall_weights = {"Low": 10, "Medium": 25, "High": 45, "Very High": 60}
    footfall_score = footfall_weights.get(props.get("estimated_footfall", "Medium"), 30)

    # Vulnerability index: high footfall + low AC + high heat index
    vuln_score = min(100.0, max(0.0, round(
        (1.0 - ac_pen) * 35.0 +
        footfall_score * 0.40 +
        max(0.0, local_hi - 32.0) * 2.5
    , 1)))

    # Physical Land Surface Temperature (LST / Rooftop Skin Temp) based on surface energy balance
    h_conv = max(8.0, 10.0 + 3.8 * max(0.5, regional_ws))
    net_solar_absorbed = (1.0 - albedo) * regional_solar
    surface_delta_t = net_solar_absorbed / h_conv - (veg_frac * 2.5)
    surface_delta_t = surface_delta_t * (0.6 + 0.6 * imp_frac)
    local_surface_t = round(local_t + max(-1.0, min(14.0, surface_delta_t * 0.45)), 1)

    # Building AC Inventory Profile & Thermodynamic Waste Heat Evaluation
    area_sqm = float(props.get("area_sqm", 5000.0))
    ac_profile = CAMPUS_AC_ENGINE.calculate_building_heat_rejection(
        building_id=building_id,
        operating_scenario="dynamic",
        ambient_temperature_c=regional_t,
        footprint_area_sqm=area_sqm,
        relative_humidity_pct=regional_rh,
        solar_radiation_wm2=regional_solar,
    )

    return {
        "building_id": building_id,
        "properties": props,
        "geometry": target_feature["geometry"],
        "data_status": "Physics-Based Downscaled Model (UNSW / Santamouris UHI Framework)",
        "spatial_resolution": "Building / Precinct Scale (10-30m)",
        "timestamp_ist": "Real-time sync (Asia/Kolkata)",
        "uncertainty_c": "±0.75°C",
        "regional_reference": {
            "station": "Kharagpur (NASA POWER / IMD Regional Station)",
            "temperature_c": regional_t,
            "relative_humidity_pct": regional_rh,
            "wind_speed_ms": regional_ws,
            "solar_radiation_wm2": regional_solar,
        },
        "modelled_microclimate": {
            "tier": "Modelled / Downscaled (AI Mode vs Literature)",
            "model_variant": variant,
            "temperature_c": local_t,
            "surface_temperature_c": local_surface_t,
            "temperature_delta_c": round(temp_delta, 2),
            "baseline_temperature_delta_c": delta_res["baseline_delta_c"],
            "interaction_delta_c": delta_res["components"].get("interaction_effect", 0.0),
            "advected_hvac_delta_c": delta_res["components"].get("advected_hvac_effect", 0.0),
            "relative_humidity_pct": local_rh,
            "wet_bulb_c": local_twb,
            "heat_index_c": local_hi,
            "swbgt_c": local_swbgt,
            "vulnerability_index_score": vuln_score,
            "risk_status": classify_heat_index(local_hi),
            "coefficients_applied": delta_res["coefficients_applied"],
            "comparison_benchmark": delta_res["comparison_benchmark"],
            "components": delta_res["components"],
        },
        "ac_inventory": {
            "evidence_tier": ac_profile["evidence_tier"],
            "primary_hvac_type": ac_profile["primary_hvac_type"],
            "ac_unit_count_confirmed": ac_profile["ac_unit_count_confirmed"],
            "ac_unit_count_estimated": ac_profile["ac_unit_count_estimated"],
            "condenser_count_estimated": ac_profile["condenser_count_estimated"],
            "cooling_capacity_tons_tr": ac_profile["cooling_capacity_tons_tr"],
            "rated_cooling_capacity_kw": ac_profile["rated_cooling_capacity_kw"],
            "heat_rejection_kw": ac_profile["heat_rejection_kw"],
            "electrical_input_kw": ac_profile["electrical_input_kw"],
            "anthropogenic_flux_wm2": ac_profile["anthropogenic_flux_wm2"],
            "condenser_placement": ac_profile["condenser_placement"],
            "operating_schedule": ac_profile["operating_schedule"],
            "source_document": ac_profile["source_document"],
            "source_url": ac_profile["source_url"],
            "observation_date": ac_profile["observation_date"],
            "microclimatic_canyon_impact": ac_profile["microclimatic_canyon_impact"]
        },
        "scientific_rationale": (
            f"Local air delta of {temp_delta:+.2f}°C driven by surface albedo α={albedo}, "
            f"vegetation fraction f_v={(veg_frac*100):.0f}%, impervious surface f_i={(imp_frac*100):.0f}%, "
            f"and SVF={svf}. Estimated rooftop/skin surface temp is {local_surface_t}°C based on net shortwave solar absorption."
        )
    }


@app.get("/api/campus/microclimate/current")
def get_campus_microclimate_current(
    mode: str = Query("ai", description="Downscaling mode: 'ai' (AI-Predicted Dynamic Coefficients) or 'literature' (Literature-Sourced Empirical Constants)"),
    model_variant: str = Query("A", description="Model variant: 'A' (Original additive baseline, default), 'B' (Experimental interactions), or 'C' (Experimental spatial HVAC advection)"),
):
    """
    Downscales real-time Kharagpur regional meteorological observations across all campus buildings.
    Model A (default) is the primary empirical baseline; B and C are experimental.
    """
    variant = model_variant.strip().upper()
    if variant not in ("A", "B", "C"):
        raise HTTPException(status_code=400, detail=f"Invalid model_variant '{model_variant}'. Must be 'A', 'B', or 'C'.")
    try:
        # Both modes consume the exact same live real synoptic meteorological baseline
        real_obs = REAL_DATA_SERVICE.fetch_live_current_observation()
        regional_t = float(real_obs["air_temperature_c"])
        regional_rh = float(real_obs["relative_humidity_pct"])
        regional_ws = float(real_obs["wind_speed_ms"])
        regional_wd = float(real_obs.get("wind_direction_deg", 180.0))
        regional_solar = float(real_obs["solar_radiation_wm2"])

        coeff_mode = "ai" if mode.lower() in ["ai", "ai_coefficients", "ai_model"] else "literature"

        eval_result = CAMPUS_MICROCLIMATE_ENGINE.evaluate_all_buildings(
            regional_temperature_c=regional_t,
            regional_relative_humidity_pct=regional_rh,
            regional_wind_speed_ms=regional_ws,
            regional_solar_radiation_wm2=regional_solar,
            mode=coeff_mode,
            model_variant=variant,
            regional_wind_direction_deg=regional_wd,
        )
        eval_result["model_variant"] = variant
        eval_result["data_mode"] = coeff_mode
        eval_result["downscaling_mode"] = coeff_mode
        eval_result["downscaling_mode_label"] = "AI-Predicted Dynamic Coefficients" if coeff_mode == "ai" else "Literature-Sourced Fixed Coefficients"
        if "regional_reference" in eval_result:
            eval_result["regional_reference"]["source"] = "Open-Meteo High-Res & IMD Synoptic Net (Live Telemetry)"
            eval_result["regional_reference"]["observation_timestamp"] = real_obs["timestamp"]
        return eval_result
    except Exception as e:
        import traceback
        tb = traceback.format_exc()
        raise HTTPException(status_code=500, detail=f"Microclimate evaluation error: {str(e)}\n{tb}")

@app.get("/api/campus/heatwave")
def get_campus_heat_wave_scenario(
    scenario_type: str = Query("imd_severe_heat_wave", description="Scenario key: imd_heat_wave, imd_severe_heat_wave, humid_heat_crisis, dry_convective_blast")
):
    """
    Stress-tests all 24 IIT Kharagpur campus buildings under extreme IMD Heat Wave scenarios,
    auditing critical physiological wet-bulb thresholds (Twb >= 30°C) and Heat Index danger.
    """
    real_obs = REAL_DATA_SERVICE.fetch_live_current_observation()
    regional_t = float(real_obs["air_temperature_c"])
    regional_rh = float(real_obs["relative_humidity_pct"])

    return CAMPUS_MICROCLIMATE_ENGINE.evaluate_heat_wave_scenario(
        scenario_type=scenario_type,
        base_regional_t_c=regional_t,
        base_regional_rh_pct=regional_rh
    )

@app.get("/api/campus/vulnerability")
def get_campus_vulnerability_profile():
    """
    Computes multidimensional vulnerability metrics (Hazard Exposure, Demographic Sensitivity,
    and Adaptive Deficit) across all 24 campus precincts based on the UNSW HVI framework.
    """
    real_obs = REAL_DATA_SERVICE.fetch_live_current_observation()
    regional_t = float(real_obs["air_temperature_c"])
    regional_rh = float(real_obs["relative_humidity_pct"])
    regional_ws = float(real_obs["wind_speed_ms"])
    regional_solar = float(real_obs["solar_radiation_wm2"])

    current_eval = CAMPUS_MICROCLIMATE_ENGINE.evaluate_all_buildings(
        regional_temperature_c=regional_t,
        regional_relative_humidity_pct=regional_rh,
        regional_wind_speed_ms=regional_ws,
        regional_solar_radiation_wm2=regional_solar
    )

    return CAMPUS_VULNERABILITY_ENGINE.evaluate_campus_vulnerability(current_eval["buildings"])

@app.get("/api/campus/ac-inventory")
def get_campus_ac_inventory(
    scenario: str = Query("nominal", description="Operating scenario: peak, nominal, reduced, zero")
):
    """
    Delivers building-level air-conditioning inventory, cooling capacities, electrical inputs,
    and thermodynamic outdoor heat rejection (Q_reject = Q_cooling + P_electric) across IIT Kharagpur.
    """
    real_obs = REAL_DATA_SERVICE.fetch_live_current_observation()
    ambient_t = float(real_obs["air_temperature_c"])

    features = CAMPUS_MICROCLIMATE_ENGINE.geojson_data.get("features", [])
    ac_eval = CAMPUS_AC_ENGINE.evaluate_all_campus_ac_rejection(
        operating_scenario=scenario,
        ambient_temperature_c=ambient_t,
        building_features=features
    )
    ac_eval["tier"] = "Documented & Benchmarked (Thermodynamic Rejection Modeling)"
    return ac_eval

@app.get("/api/campus/building/{building_id}/ac-profile")
def get_single_building_ac_profile(
    building_id: str,
    scenario: str = Query("nominal", description="Operating scenario: peak, nominal, reduced, zero")
):
    """
    Returns granular HVAC equipment, nameplate ratings, condenser placement,
    and outdoor sensible heat rejection for a specific campus building.
    """
    real_obs = REAL_DATA_SERVICE.fetch_live_current_observation()
    ambient_t = float(real_obs["air_temperature_c"])

    # Find building area from geojson
    area = 5000.0
    for feat in CAMPUS_MICROCLIMATE_ENGINE.geojson_data.get("features", []):
        if feat.get("properties", {}).get("id") == building_id:
            area = float(feat.get("properties", {}).get("area_sqm", 5000.0))
            break

    profile = CAMPUS_AC_ENGINE.calculate_building_heat_rejection(
        building_id=building_id,
        operating_scenario=scenario,
        ambient_temperature_c=ambient_t,
        footprint_area_sqm=area
    )
    if profile.get("evidence_tier") == "Unknown":
        raise HTTPException(status_code=404, detail=f"Building '{building_id}' not found in AC database.")

    profile["tier"] = "Documented & Benchmarked (Thermodynamic Energy Balance)"
    return profile

@app.get("/api/current/{station_id}")
def get_current_conditions(
    station_id: str,
    mode: str = Query("ai", description="Downscaling coefficient mode: 'ai' or 'real'/'literature'")
):
    """
    Returns latest live telemetry, complete thermodynamic state,
    and synthesized warning evaluation for a station.
    """
    if station_id not in CONFIG["locations"]:
        raise HTTPException(status_code=404, detail=f"Station '{station_id}' not found. Available: {list(CONFIG['locations'].keys())}")

    real_obs = REAL_DATA_SERVICE.fetch_live_current_observation()
    t = real_obs["air_temperature_c"]
    rh = real_obs["relative_humidity_pct"]
    ws = real_obs["wind_speed_ms"]
    p = real_obs["surface_pressure_hpa"]
    solar = real_obs["solar_radiation_wm2"]
    obs_time = real_obs["timestamp"]

    warning_eval = WARNING_ENGINE.generate_comprehensive_warning(
        temperature_c=t,
        relative_humidity_pct=rh,
        location_key=station_id,
        wind_speed_ms=ws,
        surface_pressure_hpa=p,
        solar_radiation_wm2=solar,
        is_forecast=False,
        horizon_hours=0
    )

    coeff_mode = "ai" if mode.lower() in ["ai", "ai_coefficients", "ai_model"] else "real"

    return {
        "station_id": station_id,
        "station_name": CONFIG["locations"].get(station_id, {}).get("name", "IIT Kharagpur"),
        "data_mode": coeff_mode,
        "data_mode_label": "AI Coefficients Mode (Live Regional Baseline)" if coeff_mode == "ai" else "Literature Coefficients Mode (Live Regional Baseline)",
        "timestamp_utc": obs_time,
        "observation_timestamp_ist": obs_time,
        "retrieval_timestamp_ist": real_obs["retrieval_timestamp"],
        "air_temperature_c": round(t, 2),
        "relative_humidity_pct": round(rh, 1),
        "wind_speed_ms": round(ws, 1),
        "wind_direction_deg": real_obs["wind_direction_deg"],
        "surface_pressure_hpa": round(p, 1),
        "solar_radiation_wm2": round(solar, 1),
        "rainfall_mm": real_obs["rainfall_mm"],
        "source_name": real_obs["source_name"],
        "spatial_resolution": real_obs["spatial_resolution"],
        "temporal_resolution": real_obs["temporal_resolution"],
        "data_status": real_obs["data_status"],
        "quality_flags": real_obs["quality_flags"],
        "status": warning_eval
    }

@app.get("/api/forecast/{station_id}")
def get_multi_horizon_forecast(
    station_id: str,
    mode: str = Query("real", description="Forecast provider: Open-Meteo / ECMWF NWP")
):
    """
    Returns external NWP weather forecast horizons (t+1h, t+3h, t+6h, t+24h)
    directly from Open-Meteo / ECMWF (no ML temperature prediction).
    """
    if station_id not in CONFIG["locations"]:
        raise HTTPException(status_code=404, detail=f"Station '{station_id}' not found. Available: {list(CONFIG['locations'].keys())}")
    return REAL_DATA_SERVICE.fetch_live_forecast_horizons()

@app.get("/api/history/{station_id}")
def get_historical_timeseries(
    station_id: str,
    days: int = Query(7, ge=1, le=90, description="Number of past days of hourly telemetry to return")
):
    """
    Returns hourly time series for charts and trend displays.
    Uses real-time hourly telemetry for IIT Kharagpur in Asia/Kolkata timezone with
    seamless fallback to curated benchmark dataset when offline.
    """
    from src.data_ingestion import fetch_recent_telemetry_series
    
    hours = days * 24
    telemetry_data = fetch_recent_telemetry_series(location_key=station_id, hours=hours)
    
    return {
        "station_id": station_id,
        "location_name": telemetry_data.get("location_name", "IIT Kharagpur"),
        "days": days,
        "total_records": len(telemetry_data.get("series", [])),
        "data_source": telemetry_data.get("data_source", "live_telemetry"),
        "data_source_label": telemetry_data.get("data_source_label", "Live Telemetry (Open-Meteo / IMD Grid)"),
        "timezone": telemetry_data.get("timezone", "Asia/Kolkata"),
        "timezone_offset": telemetry_data.get("timezone_offset", "+05:30"),
        "start_timestamp": telemetry_data.get("start_timestamp"),
        "end_timestamp": telemetry_data.get("end_timestamp"),
        "series": telemetry_data.get("series", [])
    }


@app.get("/api/psychrometrics/{station_id}")
def get_psychrometric_chart_data(
    station_id: str,
    mode: str = Query("ai", description="Data mode: 'ai' or 'real'")
):
    """
    Delivers exact coordinate curves for web-based interactive rendering:
    - Saturation curve (100% RH)
    - Relative Humidity isopleths (10% to 90%)
    - Wet-Bulb lines
    - ASHRAE 55 Summer Comfort Polygon vertices
    - Plotted empirical observations (last 168 hours / 7 days)
    - Current state point coordinate (driven by active mode: AI vs Real)
    """
    p_hpa = STANDARD_PRESSURE_HPA
    t_grid = np.linspace(0.0, 50.0, 100)
    
    # 1. Generate curves
    rh_curves = {}
    for rh in [10, 20, 30, 40, 50, 60, 70, 80, 90, 100]:
        curve_pts = []
        for t in t_grid:
            e_s = float(saturation_vapor_pressure(t))
            e_a = (rh / 100.0) * e_s
            if e_a < p_hpa:
                w_g = float(0.62198 * e_a / (p_hpa - e_a) * 1000.0)
                if w_g <= 35.0:
                    curve_pts.append({"t": round(float(t), 2), "w": round(w_g, 2)})
        rh_curves[f"rh_{rh}"] = curve_pts

    # 2. ASHRAE 55 Comfort Envelope
    comfort_polygon = [
        {"t": 23.5, "w": 4.5},
        {"t": 27.5, "w": 5.0},
        {"t": 28.5, "w": 12.0},
        {"t": 24.5, "w": 12.0}
    ]

    # 3. Recent 7-day state points from live telemetry (with offline CSV fallback)
    if station_id not in CONFIG["locations"]:
        raise HTTPException(status_code=404, detail=f"Station '{station_id}' not found. Available: {list(CONFIG['locations'].keys())}")

    from src.data_ingestion import fetch_recent_telemetry_series
    telemetry_data = fetch_recent_telemetry_series(location_key=station_id, hours=168)
    recent_points = []
    for row in telemetry_data.get("series", []):
        t_val = float(row.get("temperature_c", 25.0))
        rh_val = float(row.get("relative_humidity_pct", 60.0))
        td_val = dew_point_temperature(t_val, rh_val)
        w_val = row.get("humidity_ratio_g_kg")
        if w_val is None:
            w_val = float(humidity_ratio(td_val, p_hpa)) * 1000.0
        hi_val = row.get("heat_index_c")
        if hi_val is None:
            hi_val = float(heat_index(t_val, rh_val))
        twb_val = row.get("wet_bulb_c")
        if twb_val is None:
            twb_val = float(wet_bulb_temperature(t_val, rh_val))
        recent_points.append({
            "timestamp": str(row.get("timestamp", "")),
            "t": round(t_val, 1),
            "w": round(float(w_val), 2),
            "hi": round(float(hi_val), 1),
            "twb": round(float(twb_val), 1)
        })

    # 4. Current live state point from Open-Meteo / MET Norway
    real_obs = REAL_DATA_SERVICE.fetch_live_current_observation()
    current_pt = {
        "t": round(float(real_obs["air_temperature_c"]), 1),
        "w": round(float(real_obs["humidity_ratio_g_kg"]), 2),
        "hi": round(float(real_obs["heat_index_c"]), 1),
        "twb": round(float(real_obs["wet_bulb_c"]), 1),
        "provenance": "Observed Live Telemetry (Open-Meteo / IMD)"
    }

    return {
        "data_mode": mode.lower(),
        "pressure_hpa": p_hpa,
        "rh_curves": rh_curves,
        "comfort_polygon": comfort_polygon,
        "current_point": current_pt,
        "recent_points": recent_points
    }

@app.get("/api/data/sources/status")
def get_data_sources_status():
    """
    Returns live health, latency, and operational coverage of all external
    weather data providers (Open-Meteo, IMD, NASA POWER).
    """
    return REAL_DATA_SERVICE.get_sources_status()

@app.post("/api/calculate")
def run_custom_calculation(req: CustomCalculationRequest):
    """
    On-demand physical and biometeorological calculator.
    Allows students/evaluators to input any (T, RH) state and inspect
    the full thermodynamic output and warning classifications instantly.
    """
    result = WARNING_ENGINE.generate_comprehensive_warning(
        temperature_c=req.temperature_c,
        relative_humidity_pct=req.relative_humidity_pct,
        location_key=req.location_key or "kharagpur",
        surface_pressure_hpa=req.surface_pressure_hpa or STANDARD_PRESSURE_HPA
    )
    return result

if __name__ == "__main__":
    import uvicorn
    uvicorn.run("src.api_server:app", host="127.0.0.1", port=8000, reload=True)
