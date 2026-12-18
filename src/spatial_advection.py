"""
Inter-Building Spatial Coupling & Atmospheric Heat Advection Module (Part 3).

Models wind-driven transport of HVAC anthropogenic waste heat between neighbouring
buildings and across spatial grid cells using a steady-state Gaussian-plume /
advection-diffusion dispersion kernel:

    ΔT(i -> j) = ΔT_source,i * K(d_ij, u, θ, h_i, G)
    ΔT_HVAC_advected,j = sum_{i != j} ΔT(i -> j)

Design principles:
- Explicitly separates local self-heating (ΔT_anthro_local,j) from advected
  neighbouring HVAC heat (ΔT_HVAC_advected,j) to prevent double-counting.
- Exact dimensional consistency: Q_sens (W) / (rho * c_p * 2*pi * u_eff * sigma_y * sigma_z) -> [K / °C].
- Smooth handling of calm winds (u -> 0 via u_eff = sqrt(u^2 + u_calm^2)) and
  upwind/downwind transitions without singularities or discontinuities.
- Parameterized physics-based module, explicitly modular and separate from the
  Hong Kong morphology-calibration model (since HKO lacks building-level HVAC data).
"""

import math
from typing import Any, Dict, List, Optional, Tuple
import numpy as np

# Physical constants for dry/moist air at ~30-40 °C
RHO_CP_AIR_J_M3_K = 1200.0  # rho (~1.15 kg/m^3) * c_p (~1005-1040 J/(kg·K))
RECEPTOR_HEIGHT_M = 1.5     # Pedestrian-level receptor height
DEFAULT_U_CALM_MS = 0.5     # Background convective/turbulent mixing floor (m/s)
DEFAULT_MAX_DIST_M = 500.0  # Spatial cutoff radius (m)
DEFAULT_MAX_ADVECTED_DT_C = 1.5  # Physical cap on cumulative advected plume (°C)

# Reference origin for local planar projection (IIT Kharagpur)
REF_LAT_DEG = 22.3149
REF_LON_DEG = 87.3105
METERS_PER_DEG_LAT = 110750.0
METERS_PER_DEG_LON = 111320.0 * math.cos(math.radians(REF_LAT_DEG))


def latlon_to_local_xy_m(
    lat: float,
    lon: float,
    ref_lat: float = REF_LAT_DEG,
    ref_lon: float = REF_LON_DEG,
) -> Tuple[float, float]:
    """Convert (lat, lon) in degrees to local planar (x_east_m, y_north_m)."""
    m_per_lon = 111320.0 * math.cos(math.radians(ref_lat))
    x_east = (lon - ref_lon) * m_per_lon
    y_north = (lat - ref_lat) * METERS_PER_DEG_LAT
    return float(x_east), float(y_north)


def wind_transport_unit_vector(wind_direction_deg: float) -> Tuple[float, float]:
    """
    Convert meteorological wind direction (degrees clockwise from North, direction
    wind blows FROM) into the downwind transport unit vector (wx, wy) in (East, North).
    Example:
      - wind_direction_deg = 0 (North wind, from N) -> blows South -> (0, -1)
      - wind_direction_deg = 270 (West wind, from W) -> blows East -> (+1, 0)
    """
    to_deg = (float(wind_direction_deg) + 180.0) % 360.0
    rad = math.radians(to_deg)
    return math.sin(rad), math.cos(rad)


def effective_release_height_m(
    building_height_m: float,
    release_height_factor: float = 1.0,
) -> float:
    """
    Estimate condenser plume release height h_i (m):
    - Wall-mounted / ground splits (release_height_factor >= 0.95): ~3.0 m
    - Rooftop chillers / VRF (release_height_factor < 0.95): building_height_m + 1.5 m
    """
    if release_height_factor >= 0.95:
        return 3.0
    return max(4.0, float(building_height_m) + 1.5)


def compute_source_delta_t(
    sensible_heat_kw: float,
    source_area_sqm: float,
    wind_speed_ms: float,
    u_calm_ms: float = DEFAULT_U_CALM_MS,
) -> float:
    """
    Compute reference source plume excess temperature ΔT_source,i (°C) at initial
    building-scale mixing cross-section (sigma_y0 * sigma_z0).
    """
    if sensible_heat_kw <= 0.0:
        return 0.0
    q_watts = float(sensible_heat_kw) * 1000.0
    u_eff = math.hypot(max(0.0, float(wind_speed_ms)), u_calm_ms)
    sigma_y0 = max(5.0, 0.35 * math.sqrt(max(100.0, float(source_area_sqm))))
    sigma_z0 = 2.0
    return q_watts / (RHO_CP_AIR_J_M3_K * 2.0 * math.pi * u_eff * sigma_y0 * sigma_z0)


def compute_dispersion_kernel(
    dx_m: float,
    dy_m: float,
    wind_speed_ms: float,
    wind_direction_deg: float,
    source_area_sqm: float,
    release_height_m: float,
    receiver_svf: float = 0.75,
    receiver_impervious: float = 0.50,
    max_distance_m: float = DEFAULT_MAX_DIST_M,
    u_calm_ms: float = DEFAULT_U_CALM_MS,
) -> float:
    """
    Dimensionless Gaussian-plume / advection-diffusion dispersion kernel K(d_ij, u, θ, h_i, G).

    Properties:
    - Returns 0.0 if d_ij <= 1e-6 (self) or d_ij > max_distance_m.
    - Decreases monotonically with distance downwind.
    - Downwind locations (cos θ > 0) receive substantially higher influence than upwind.
    - Elevated release height h_i reduces pedestrian-level impact at short range.
    - Local geometry G (SVF / imperviousness) modulates canopy penetration.
    """
    dist = math.hypot(dx_m, dy_m)
    if dist <= 1e-6 or dist > max_distance_m:
        return 0.0

    wx, wy = wind_transport_unit_vector(wind_direction_deg)
    # Along-wind projection x_par = d * cos(theta), cross-wind y_perp = d * |sin(theta)|
    x_par = dx_m * wx + dy_m * wy
    y_perp = abs(dx_m * wy - dy_m * wx)

    u = max(0.0, float(wind_speed_ms))
    # Effective plume travel distance for dispersion sigmas
    d_eff = x_par if x_par > 0.0 else dist

    # Briggs (1973) urban dispersion sigmas (neutral-to-unstable)
    sigma_y0 = max(5.0, 0.35 * math.sqrt(max(100.0, float(source_area_sqm))))
    sigma_z0 = 2.0
    sigma_y = sigma_y0 + 0.16 * d_eff * ((1.0 + 0.0004 * d_eff) ** -0.5)
    sigma_z = sigma_z0 + 0.14 * d_eff * ((1.0 + 0.0003 * d_eff) ** -0.5)

    # Cross-wind Gaussian dilution
    cross_wind = math.exp(-(y_perp ** 2) / (2.0 * sigma_y ** 2))

    # Upwind exponential suppression (smooth at x_par = 0, decays rapidly upwind)
    if x_par >= 0.0:
        upwind_factor = 1.0
    else:
        l_upwind = 15.0 / (1.0 + u)
        upwind_factor = math.exp(x_par / l_upwind)

    # Vertical Gaussian plume with ground reflection at z = RECEPTOR_HEIGHT_M
    # Standard Gaussian plume equation: (Q / (2*pi*u*sigma_y*sigma_z)) * [exp(-(z-h)^2/(2*sz^2)) + exp(-(z+h)^2/(2*sz^2))]
    # Note: No 0.5 factor here; at z=0, h=0 the sum equals 2, cancelling the 2 in 2*pi.
    z = RECEPTOR_HEIGHT_M
    h = max(0.5, float(release_height_m))
    vert_reflection = (
        math.exp(-((z - h) ** 2) / (2.0 * sigma_z ** 2))
        + math.exp(-((z + h) ** 2) / (2.0 * sigma_z ** 2))
    )

    # Configurable heuristic canopy/obstruction attenuation G
    # Note: Since IIT KGP GeoJSON currently has uniform SVF=0.98, imperviousness provides
    # the primary spatial porosity differentiation until 3D canopy/building SVF is available.
    imp_clamped = max(0.0, min(1.0, float(receiver_impervious)))
    geom_factor = 1.0 - 0.15 * imp_clamped

    # Dilution ratio relative to initial plume cross-section (sigma_y0 * sigma_z0)
    dilution = (sigma_y0 * sigma_z0) / (sigma_y * sigma_z)

    return dilution * cross_wind * upwind_factor * vert_reflection * geom_factor


def compute_inter_building_advection(
    buildings: List[Dict[str, Any]],
    wind_speed_ms: float,
    wind_direction_deg: float,
    max_distance_m: float = DEFAULT_MAX_DIST_M,
    max_advected_dt_c: float = DEFAULT_MAX_ADVECTED_DT_C,
    return_matrix: bool = False,
) -> Dict[str, Any]:
    """
    Compute pairwise and cumulative inter-building HVAC heat advection across all buildings.

    Each item in `buildings` should contain:
      - id: str
      - latitude: float
      - longitude: float
      - area_sqm: float
      - height_m: float
      - sky_view_factor: float
      - impervious_fraction: float
      - heat_rejection_kw: float
      - sensible_fraction: float (default 1.0)
      - release_height_factor: float (default 1.0)
    """
    n = len(buildings)
    if n == 0:
        return {"advected_delta_c": {}, "top_contributors": {}, "pair_count_evaluated": 0}

    coords = [latlon_to_local_xy_m(float(b["latitude"]), float(b["longitude"])) for b in buildings]
    advected_totals: Dict[str, float] = {}
    top_contributors: Dict[str, List[Dict[str, Any]]] = {}
    pair_matrix = np.zeros((n, n), dtype=float) if return_matrix else None
    pairs_evaluated = 0

    # Precompute source terms:
    # Sensible heat released to atmosphere = Q_reject * f_sensible (do NOT multiply by
    # release_height_factor here, because elevation attenuation is already modeled physically
    # via h_i in the Gaussian vertical reflection term — avoids double-penalizing rooftop units).
    source_dt = []
    source_h = []
    for b in buildings:
        q_sens_kw = float(b.get("heat_rejection_kw", 0.0)) * float(b.get("sensible_fraction", 1.0))
        area_i = float(b.get("area_sqm", 5000.0))
        source_dt.append(compute_source_delta_t(q_sens_kw, area_i, wind_speed_ms))
        source_h.append(
            effective_release_height_m(
                float(b.get("height_m", 10.0)),
                float(b.get("release_height_factor", 1.0)),
            )
        )

    for j, b_j in enumerate(buildings):
        xj, yj = coords[j]
        svf_j = float(b_j.get("sky_view_factor", 0.75))
        imp_j = float(b_j.get("impervious_fraction", 0.50))
        contribs: List[Dict[str, Any]] = []
        total_j = 0.0

        for i, b_i in enumerate(buildings):
            if i == j or source_dt[i] <= 0.0:
                continue
            xi, yi = coords[i]
            dx = xj - xi
            dy = yj - yi
            dist = math.hypot(dx, dy)
            if dist > max_distance_m:
                continue

            pairs_evaluated += 1
            k_ij = compute_dispersion_kernel(
                dx_m=dx,
                dy_m=dy,
                wind_speed_ms=wind_speed_ms,
                wind_direction_deg=wind_direction_deg,
                source_area_sqm=float(b_i.get("area_sqm", 5000.0)),
                release_height_m=source_h[i],
                receiver_svf=svf_j,
                receiver_impervious=imp_j,
                max_distance_m=max_distance_m,
            )
            dt_ij = source_dt[i] * k_ij
            if pair_matrix is not None:
                pair_matrix[i, j] = dt_ij
            if dt_ij > 1e-4:
                total_j += dt_ij
                contribs.append({
                    "source_id": b_i["id"],
                    "source_name": b_i.get("name", b_i["id"]),
                    "distance_m": round(dist, 1),
                    "delta_t_c": round(dt_ij, 4),
                })

        contribs.sort(key=lambda x: x["delta_t_c"], reverse=True)
        b_id_j = b_j["id"]
        advected_totals[b_id_j] = round(min(max_advected_dt_c, total_j), 4)
        top_contributors[b_id_j] = contribs[:3]

    out: Dict[str, Any] = {
        "advected_delta_c": advected_totals,
        "top_contributors": top_contributors,
        "pair_count_evaluated": pairs_evaluated,
    }
    if return_matrix and pair_matrix is not None:
        out["pair_matrix"] = pair_matrix
    return out


def evaluate_grid_advection(
    buildings: List[Dict[str, Any]],
    wind_speed_ms: float,
    wind_direction_deg: float,
    cell_size_m: float = 100.0,
    max_distance_m: float = DEFAULT_MAX_DIST_M,
) -> Dict[str, Any]:
    """
    Part 3C: Discretizes campus into spatial grid cells of `cell_size_m` x `cell_size_m`,
    aggregates HVAC sensible heat rejection per cell, and computes cell-to-cell advection.
    """
    if not buildings:
        return {"cell_size_m": cell_size_m, "cells": [], "n_cells": 0}

    xs, ys = zip(*[latlon_to_local_xy_m(float(b["latitude"]), float(b["longitude"])) for b in buildings])
    min_x, max_x = min(xs) - cell_size_m, max(xs) + cell_size_m
    min_y, max_y = min(ys) - cell_size_m, max(ys) + cell_size_m

    nx = max(1, int(math.ceil((max_x - min_x) / cell_size_m)))
    ny = max(1, int(math.ceil((max_y - min_y) / cell_size_m)))

    # Aggregate building properties into grid cells
    cell_map: Dict[Tuple[int, int], Dict[str, Any]] = {}
    for ix in range(nx):
        for iy in range(ny):
            cx = min_x + (ix + 0.5) * cell_size_m
            cy = min_y + (iy + 0.5) * cell_size_m
            cell_map[(ix, iy)] = {
                "ix": ix,
                "iy": iy,
                "x_m": cx,
                "y_m": cy,
                "q_sens_kw": 0.0,
                "buildings": [],
                "svf_list": [],
                "imp_list": [],
            }

    for b, bx, by in zip(buildings, xs, ys):
        ix = min(nx - 1, max(0, int((bx - min_x) / cell_size_m)))
        iy = min(ny - 1, max(0, int((by - min_y) / cell_size_m)))
        cell = cell_map[(ix, iy)]
        q_sens = float(b.get("heat_rejection_kw", 0.0)) * float(b.get("sensible_fraction", 1.0))
        cell["q_sens_kw"] += q_sens
        cell["buildings"].append(b["id"])
        cell["svf_list"].append(float(b.get("sky_view_factor", 0.75)))
        cell["imp_list"].append(float(b.get("impervious_fraction", 0.50)))

    cells = list(cell_map.values())
    cell_area = cell_size_m * cell_size_m
    results = []
    for cj in cells:
        svf_j = float(np.mean(cj["svf_list"])) if cj["svf_list"] else 0.85
        imp_j = float(np.mean(cj["imp_list"])) if cj["imp_list"] else 0.30
        adv_j = 0.0
        for ci in cells:
            if (ci["ix"], ci["iy"]) == (cj["ix"], cj["iy"]) or ci["q_sens_kw"] <= 0.0:
                continue
            dx = cj["x_m"] - ci["x_m"]
            dy = cj["y_m"] - ci["y_m"]
            if math.hypot(dx, dy) > max_distance_m:
                continue
            dt_src = compute_source_delta_t(ci["q_sens_kw"], cell_area, wind_speed_ms)
            k_ij = compute_dispersion_kernel(
                dx_m=dx,
                dy_m=dy,
                wind_speed_ms=wind_speed_ms,
                wind_direction_deg=wind_direction_deg,
                source_area_sqm=cell_area,
                release_height_m=5.0,
                receiver_svf=svf_j,
                receiver_impervious=imp_j,
                max_distance_m=max_distance_m,
            )
            adv_j += dt_src * k_ij

        results.append({
            "ix": cj["ix"],
            "iy": cj["iy"],
            "x_m": round(cj["x_m"], 1),
            "y_m": round(cj["y_m"], 1),
            "q_sens_kw": round(cj["q_sens_kw"], 1),
            "advected_dt_c": round(min(DEFAULT_MAX_ADVECTED_DT_C, adv_j), 4),
            "buildings": cj["buildings"],
        })

    return {
        "cell_size_m": cell_size_m,
        "nx": nx,
        "ny": ny,
        "n_cells": len(results),
        "cells": results,
    }
