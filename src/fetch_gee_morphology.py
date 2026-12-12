"""
Google Earth Engine (GEE) & 2.5D Geometry Morphology Pipeline for IIT Kharagpur.

Replaces hardcoded building/surface morphology parameters in data/iit_kgp_campus.geojson
with real satellite & geometry-derived values WITHOUT modifying any polygon geometries:
- height_m & floors: GOOGLE/Research/open-buildings-temporal/v1 (75th pct where presence > 0.5)
- albedo: COPERNICUS/S2_SR_HARMONIZED 6-month cloud-masked median (Liang 2001 broadband)
- vegetation_fraction: Sentinel-2 L2A NDVI > 0.30 within 50m buffer
- impervious_fraction: ESA/WorldCover/v200 class 50 (Built-up) within 50m buffer
- area_sqm: Exact polygon area in UTM Zone 45N (EPSG:32645)
- latitude, longitude: Exact polygon centroid in WGS84 (EPSG:4326)
- sky_view_factor: Local 36-ray azimuth ray-casting (100m radius) using real building heights
"""

import json
import math
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import ee

GEOJSON_PATH = Path("data/iit_kgp_campus.geojson")
LAT_TO_M = 111320.0
LON_TO_M = 111320.0 * math.cos(math.radians(22.3175))


def init_gee() -> None:
    """Initializes Google Earth Engine with the configured project ID."""
    project_id = os.getenv("GEE_PROJECT_ID", "iit-kgp-microclimate")
    ee.Initialize(project=project_id)


def _mask_s2_scl(image: ee.Image) -> ee.Image:
    """Masks clouds, cloud shadows, and cirrus in Sentinel-2 SR using the SCL band."""
    scl = image.select("SCL")
    clear_mask = (
        scl.neq(3)   # Cloud shadows
        .And(scl.neq(8))   # Cloud medium probability
        .And(scl.neq(9))   # Cloud high probability
        .And(scl.neq(10))  # Thin cirrus
        .And(scl.neq(11))  # Snow / ice
    )
    return image.updateMask(clear_mask)


def _ray_segment_intersection_dist(
    dx: float, dy: float,
    x1: float, y1: float,
    x2: float, y2: float
) -> Optional[float]:
    """
    Finds distance t > 0 along unit ray (dx, dy) from origin (0, 0)
    to line segment (x1, y1)-(x2, y2). Returns None if no intersection.
    """
    sx = x2 - x1
    sy = y2 - y1
    denom = dx * sy - dy * sx
    if abs(denom) < 1e-9:
        return None
    t = (x1 * sy - y1 * sx) / denom
    u = (x1 * dy - y1 * dx) / denom
    if t > 0.5 and 0.0 <= u <= 1.0:
        return t
    return None


def _extract_local_segments(
    geom: Dict[str, Any],
    origin_lat: float,
    origin_lon: float
) -> List[Tuple[float, float, float, float]]:
    """Converts a GeoJSON Polygon/MultiPolygon into local (x1, y1, x2, y2) meter segments."""
    gtype = geom.get("type")
    coords = geom.get("coordinates", [])
    polys = [coords] if gtype == "Polygon" else (coords if gtype == "MultiPolygon" else [])
    segments: List[Tuple[float, float, float, float]] = []
    for poly in polys:
        if not poly:
            continue
        ring = poly[0]
        for i in range(len(ring) - 1):
            x1 = (ring[i][0] - origin_lon) * LON_TO_M
            y1 = (ring[i][1] - origin_lat) * LAT_TO_M
            x2 = (ring[i + 1][0] - origin_lon) * LON_TO_M
            y2 = (ring[i + 1][1] - origin_lat) * LAT_TO_M
            segments.append((x1, y1, x2, y2))
    return segments


def compute_sky_view_factor_36ray(
    target_idx: int,
    features: List[Dict[str, Any]],
    heights_m: List[float],
    radius_m: float = 100.0,
    n_rays: int = 36
) -> float:
    """
    Computes Sky View Factor (SVF) via 36-ray azimuth ray-casting (100m radius)
    using surrounding buildings' real heights: SVF = 1 - mean(sin^2(max_elevation_angle)).
    """
    target_props = features[target_idx]["properties"]
    o_lat = float(target_props["latitude"])
    o_lon = float(target_props["longitude"])

    # Precompute segments for nearby buildings within ~150m
    nearby_buildings: List[Tuple[float, List[Tuple[float, float, float, float]]]] = []
    for j, feat in enumerate(features):
        if j == target_idx:
            continue
        h_j = float(heights_m[j])
        if h_j <= 0.5:
            continue
        j_props = feat["properties"]
        d_approx = math.hypot(
            (float(j_props["latitude"]) - o_lat) * LAT_TO_M,
            (float(j_props["longitude"]) - o_lon) * LON_TO_M
        )
        if d_approx > radius_m + 180.0:
            continue
        segs = _extract_local_segments(feat["geometry"], o_lat, o_lon)
        if segs:
            nearby_buildings.append((h_j, segs))

    sin2_list: List[float] = []
    for k in range(n_rays):
        theta = 2.0 * math.pi * k / n_rays
        dx = math.cos(theta)
        dy = math.sin(theta)
        max_sin2 = 0.0
        for h_j, segs in nearby_buildings:
            for x1, y1, x2, y2 in segs:
                t = _ray_segment_intersection_dist(dx, dy, x1, y1, x2, y2)
                if t is not None and t <= radius_m:
                    sin2 = (h_j * h_j) / (h_j * h_j + t * t)
                    if sin2 > max_sin2:
                        max_sin2 = sin2
        sin2_list.append(max_sin2)

    svf = 1.0 - (sum(sin2_list) / len(sin2_list))
    return round(max(0.25, min(0.98, svf)), 3)


def fetch_and_update_gee_morphology(geojson_path: Path = GEOJSON_PATH) -> Dict[str, Any]:
    """
    Queries Google Earth Engine for real morphology parameters for every building polygon
    in data/iit_kgp_campus.geojson and updates properties in-place (preserving geometries).
    """
    if not geojson_path.exists():
        raise FileNotFoundError(f"GeoJSON file not found: {geojson_path}")

    with open(geojson_path, "r", encoding="utf-8") as f:
        geojson = json.load(f)

    features = geojson.get("features", [])
    if not features:
        raise ValueError("No features found in GeoJSON.")

    init_gee()

    # Build EE FeatureCollections from finalized geometries (source of truth)
    ee_features = []
    ee_features_buf50 = []
    for feat in features:
        bid = feat["properties"]["id"]
        ee_geom = ee.Geometry(feat["geometry"])
        ee_features.append(ee.Feature(ee_geom, {"id": bid}))
        ee_features_buf50.append(ee.Feature(ee_geom.buffer(50, 2), {"id": bid}))

    fc = ee.FeatureCollection(ee_features)
    fc_buf50 = ee.FeatureCollection(ee_features_buf50)
    campus_bounds = fc.geometry().bounds(5).buffer(200, 5)

    # 1. Exact geometry area (EPSG:32645) and centroid (EPSG:4326)
    print("[GEE 1/4] Computing EPSG:32645 areas & EPSG:4326 centroids...", flush=True)
    def _add_geom_metrics(f: ee.Feature) -> ee.Feature:
        g = f.geometry()
        c = g.centroid(maxError=1).coordinates()
        return f.set({
            "area_sqm": g.area(maxError=1, proj="EPSG:32645"),
            "lon": c.get(0),
            "lat": c.get(1),
        })

    geom_info = fc.map(_add_geom_metrics).getInfo()
    geom_by_id = {
        f["properties"]["id"]: f["properties"]
        for f in geom_info.get("features", [])
    }

    # 2. Building height from GOOGLE/Research/open-buildings-temporal/v1 (latest year)
    print("[GEE 2/4] Fetching Google Open Buildings 2.5D heights...", flush=True)
    ob_col = (
        ee.ImageCollection("GOOGLE/Research/open-buildings-temporal/v1")
        .filterBounds(campus_bounds)
        .filterDate("2022-01-01", "2026-01-01")
    )
    ob_latest = ob_col.sort("system:time_start", False).limit(5).mosaic()
    height_img = ob_latest.select("building_height").updateMask(
        ob_latest.select("building_presence").gt(0.5)
    )
    height_fc = height_img.reduceRegions(
        collection=fc,
        reducer=ee.Reducer.percentile([75]),
        scale=4,
    ).getInfo()
    height_by_id: Dict[str, Optional[float]] = {}
    for f in height_fc.get("features", []):
        props = f["properties"]
        val = props.get("p75")
        if val is None:
            val = props.get("building_height")
        height_by_id[props["id"]] = float(val) if val is not None else None

    # 3. Sentinel-2 L2A 6-month cloud-masked median composite (Albedo + 50m NDVI)
    print("[GEE 3/4] Fetching Sentinel-2 L2A albedo & 50m NDVI vegetation fraction...", flush=True)
    end_date = ee.Date(datetime.now(timezone.utc).strftime("%Y-%m-%d"))
    start_date = end_date.advance(-6, "month")
    s2_col = (
        ee.ImageCollection("COPERNICUS/S2_SR_HARMONIZED")
        .filterBounds(campus_bounds)
        .filterDate(start_date, end_date)
        .filter(ee.Filter.lt("CLOUDY_PIXEL_PERCENTAGE", 20))
        .map(_mask_s2_scl)
    )
    s2_median = s2_col.median()

    b2 = s2_median.select("B2").multiply(0.0001)
    b4 = s2_median.select("B4").multiply(0.0001)
    b8 = s2_median.select("B8").multiply(0.0001)
    b11 = s2_median.select("B11").multiply(0.0001)
    b12 = s2_median.select("B12").multiply(0.0001)

    # Liang (2001) broadband shortwave albedo
    albedo_img = (
        b2.multiply(0.356)
        .add(b4.multiply(0.130))
        .add(b8.multiply(0.373))
        .add(b11.multiply(0.085))
        .add(b12.multiply(0.072))
        .subtract(0.0018)
        .rename("albedo")
    )
    albedo_fc = albedo_img.reduceRegions(
        collection=fc,
        reducer=ee.Reducer.median(),
        scale=10,
    ).getInfo()
    albedo_by_id = {
        f["properties"]["id"]: f["properties"].get("median")
        for f in albedo_fc.get("features", [])
    }

    # Vegetation fraction: NDVI > 0.30 in 50m buffer
    ndvi_img = b8.subtract(b4).divide(b8.add(b4))
    veg_mask = ndvi_img.gt(0.30).rename("veg")
    veg_fc = veg_mask.reduceRegions(
        collection=fc_buf50,
        reducer=ee.Reducer.mean(),
        scale=10,
    ).getInfo()
    veg_by_id = {
        f["properties"]["id"]: f["properties"].get("mean")
        for f in veg_fc.get("features", [])
    }

    # 4. Impervious fraction: ESA WorldCover v200 class 50 (Built-up) in 50m buffer
    print("[GEE 4/4] Fetching ESA WorldCover v200 built-up fraction...", flush=True)
    wc_img = ee.ImageCollection("ESA/WorldCover/v200").first().select("Map")
    built_mask = wc_img.eq(50).rename("built")
    imp_fc = built_mask.reduceRegions(
        collection=fc_buf50,
        reducer=ee.Reducer.mean(),
        scale=10,
    ).getInfo()
    imp_by_id = {
        f["properties"]["id"]: f["properties"].get("mean")
        for f in imp_fc.get("features", [])
    }

    # First pass: update coordinates, area, heights, floors, albedo, veg, impervious
    heights_list: List[float] = []
    for feat in features:
        props = feat["properties"]
        bid = props["id"]

        g_metrics = geom_by_id.get(bid, {})
        if g_metrics.get("lat") is not None and g_metrics.get("lon") is not None:
            props["latitude"] = round(float(g_metrics["lat"]), 6)
            props["longitude"] = round(float(g_metrics["lon"]), 6)
        if g_metrics.get("area_sqm") is not None:
            props["area_sqm"] = round(float(g_metrics["area_sqm"]), 1)

        raw_h = height_by_id.get(bid)
        if raw_h is not None and raw_h > 0.5:
            h_m = round(raw_h, 2)
            floors = max(1, round(h_m / 3.5))
            h_src = "Google Open Buildings 2.5D (GEE)"
        else:
            existing_floors = int(props.get("floors", 1))
            floors = existing_floors
            h_m = round(existing_floors * 3.5, 2) if existing_floors > 0 else 0.0
            h_src = "Open-Air / Ground-Level Geometry (Fallback)" if existing_floors == 0 else "Building Registry Estimate (GEE Uncovered)"

        props["height_m"] = h_m
        props["floors"] = floors
        heights_list.append(h_m)

        raw_alb = albedo_by_id.get(bid)
        if raw_alb is not None:
            props["albedo"] = round(max(0.05, min(0.65, float(raw_alb))), 3)

        raw_veg = veg_by_id.get(bid)
        if raw_veg is not None:
            props["vegetation_fraction"] = round(max(0.0, min(1.0, float(raw_veg))), 3)

        raw_imp = imp_by_id.get(bid)
        if raw_imp is not None:
            props["impervious_fraction"] = round(max(0.0, min(1.0, float(raw_imp))), 3)

        props["_height_source_tmp"] = h_src

    # Second pass: compute 36-ray Sky View Factor using the newly fetched real heights
    for idx, feat in enumerate(features):
        props = feat["properties"]
        h_src = props.pop("_height_source_tmp")
        props["sky_view_factor"] = compute_sky_view_factor_36ray(idx, features, heights_list)
        props["parameter_sources"] = {
            "floors": h_src,
            "height_m": h_src,
            "albedo": "Sentinel-2 L2A 6-mo Median (GEE)",
            "vegetation_fraction": "Sentinel-2 L2A NDVI 50m Buffer (GEE)",
            "impervious_fraction": "ESA WorldCover v200 10m (GEE)",
            "sky_view_factor": "2.5D OSM Ray-Casting (Real Heights)",
            "area_sqm": "OSM Polygon Geometry (EPSG:32645)",
            "coordinates": "OSM Polygon Centroid (EPSG:4326)",
        }

    geojson.setdefault("campus_metadata", {})["morphology_sources"] = (
        "Google Open Buildings Temporal v1, Sentinel-2 L2A, ESA WorldCover v200, EPSG:32645 Geometry, 36-Ray SVF"
    )

    with open(geojson_path, "w", encoding="utf-8") as f:
        json.dump(geojson, f, indent=2)

    print(f"Updated {len(features)} buildings in {geojson_path} with real GEE & geometry morphology.")
    for feat in features[:10]:
        p = feat["properties"]
        print(
            f"  - {p['id']}: h={p['height_m']}m ({p['floors']}F), alb={p['albedo']}, "
            f"veg={p['vegetation_fraction']}, imp={p['impervious_fraction']}, "
            f"svf={p['sky_view_factor']}, area={p['area_sqm']}m²"
        )
    return geojson


if __name__ == "__main__":
    fetch_and_update_gee_morphology()
