"""
Data Preparation for V2 Hong Kong Cross-City Spatial Transfer Benchmark:
  1. Expands HKO station pool from 20 to 22 low-elevation (<100m) stations (adding HKS & CWB).
  2. Extracts GEE morphology at 50m, 250m, and 500m buffers + water_fraction_1km (ESA WorldCover Class 80).
"""

import os
import urllib.request
from pathlib import Path
from typing import Any, Dict, List

import ee
import pandas as pd

from src.hk_transfer_learning import HKO_LOW_ELEV_STATIONS, _mask_s2_scl

DATA_DIR = Path("data")

HKO_STATIONS_V2: List[Dict[str, Any]] = HKO_LOW_ELEV_STATIONS + [
    {"station": "HKS", "name": "Wong Chuk Hang", "lat": 22.2478, "lon": 114.1736, "elev_m": 5, "zone": "urban"},
    {"station": "CWB", "name": "Clear Water Bay", "lat": 22.2633, "lon": 114.2997, "elev_m": 66, "zone": "coastal"},
]


def prepare_hko_anomalies_v2() -> pd.DataFrame:
    out_path = DATA_DIR / "hk_hko_anomalies_2024_2025_v2.csv"
    if out_path.exists():
        return pd.read_csv(out_path)

    base = pd.read_csv(DATA_DIR / "hk_hko_anomalies_2024_2025.csv")[["date", "station", "t_max", "t_min"]]
    extra_records = []
    for stn in ["HKS", "CWB"]:
        for dtype, col in [("CLMMAXT", "t_max"), ("CLMMINT", "t_min")]:
            url = f"https://data.weather.gov.hk/weatherAPI/opendata/opendata.php?dataType={dtype}&rformat=csv&station={stn}"
            raw = urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "BTP-HK-Transfer/2.0"}), timeout=20).read().decode("utf-8-sig")
            for ln in raw.splitlines():
                parts = [p.strip().strip('"') for p in ln.split(",")]
                if len(parts) < 4 or parts[0] not in ("2024", "2025"):
                    continue
                try:
                    y, m, d = int(parts[0]), int(parts[1]), int(parts[2])
                    val = float(parts[3])
                except ValueError:
                    continue
                extra_records.append({"date": f"{y:04d}-{m:02d}-{d:02d}", "station": stn, "metric": col, "value": val})

    extra_df = pd.DataFrame(extra_records).pivot_table(index=["date", "station"], columns="metric", values="value", aggfunc="first").reset_index()
    extra_df = extra_df.dropna(subset=["t_max", "t_min"])

    combined = pd.concat([base, extra_df[["date", "station", "t_max", "t_min"]]], ignore_index=True)
    ref = combined.groupby("date")[["t_max", "t_min"]].mean().rename(columns={"t_max": "t_max_ref", "t_min": "t_min_ref"})
    combined = combined.merge(ref, on="date", how="left")
    combined["dt_day"] = combined["t_max"] - combined["t_max_ref"]
    combined["dt_night"] = combined["t_min"] - combined["t_min_ref"]
    combined.to_csv(out_path, index=False)
    print(f"Saved V2 anomalies ({len(combined)} rows, {combined['station'].nunique()} stations) -> {out_path}")
    return combined


def extract_gee_v2_all_buffers() -> None:
    ee.Initialize(project=os.getenv("GEE_PROJECT_ID", "iit-kgp-microclimate"))

    ee_pts = [ee.Feature(ee.Geometry.Point([s["lon"], s["lat"]]), {"station": s["station"]}) for s in HKO_STATIONS_V2]
    ee_buf1km = [ee.Feature(ee.Geometry.Point([s["lon"], s["lat"]]).buffer(1000, 5), {"station": s["station"]}) for s in HKO_STATIONS_V2]
    fc_pts = ee.FeatureCollection(ee_pts)
    fc_1km = ee.FeatureCollection(ee_buf1km)
    hk_bounds = fc_1km.geometry().bounds(10).buffer(1000, 10)

    s2 = (
        ee.ImageCollection("COPERNICUS/S2_SR_HARMONIZED")
        .filterBounds(hk_bounds)
        .filterDate("2024-01-01", "2025-12-31")
        .filter(ee.Filter.lt("CLOUDY_PIXEL_PERCENTAGE", 20))
        .map(_mask_s2_scl)
        .median()
    )
    b2, b4, b8, b11, b12 = [s2.select(b).multiply(0.0001) for b in ["B2", "B4", "B8", "B11", "B12"]]
    albedo_img = b2.multiply(0.356).add(b4.multiply(0.130)).add(b8.multiply(0.373)).add(b11.multiply(0.085)).add(b12.multiply(0.072)).subtract(0.0018).rename("albedo")
    ndvi_img = b8.subtract(b4).divide(b8.add(b4))
    wc = ee.ImageCollection("ESA/WorldCover/v200").first().select("Map")
    ghsl = ee.ImageCollection("JRC/GHSL/P2023A/GHS_BUILT_H").first().select("built_height").rename("h_eff")

    # Distance to coast & 1km water fraction (shared across buffer sizes)
    dist_m_img = wc.eq(80).fastDistanceTransform(1000).sqrt().multiply(10.0).rename("dist_m")
    dist_res = dist_m_img.reduceRegions(fc_pts, ee.Reducer.first(), scale=10).getInfo()
    dist_map = {f["properties"]["station"]: f["properties"].get("first") for f in dist_res["features"]}

    wat_res = wc.eq(80).rename("water").reduceRegions(fc_1km, ee.Reducer.mean(), scale=20).getInfo()
    wat_map = {f["properties"]["station"]: f["properties"].get("mean") for f in wat_res["features"]}

    for radius_m in [50, 250, 500]:
        out_path = DATA_DIR / f"hk_stations_morphology_v2_{radius_m}m.csv"
        if out_path.exists():
            print(f"Cache exists: {out_path}")
            continue

        fc_buf = ee.FeatureCollection([
            ee.Feature(ee.Geometry.Point([s["lon"], s["lat"]]).buffer(radius_m, 2), {"station": s["station"]})
            for s in HKO_STATIONS_V2
        ])
        fc_h = ee.FeatureCollection([
            ee.Feature(ee.Geometry.Point([s["lon"], s["lat"]]).buffer(max(100, radius_m), 2), {"station": s["station"]})
            for s in HKO_STATIONS_V2
        ])

        alb_res = albedo_img.reduceRegions(fc_buf, ee.Reducer.median(), scale=10).getInfo()
        alb_map = {f["properties"]["station"]: f["properties"].get("median") for f in alb_res["features"]}

        veg_res = ndvi_img.gt(0.30).rename("veg").reduceRegions(fc_buf, ee.Reducer.mean(), scale=10).getInfo()
        veg_map = {f["properties"]["station"]: f["properties"].get("mean") for f in veg_res["features"]}

        imp_res = wc.eq(50).rename("built").reduceRegions(fc_buf, ee.Reducer.mean(), scale=10).getInfo()
        imp_map = {f["properties"]["station"]: f["properties"].get("mean") for f in imp_res["features"]}

        h_res = ghsl.reduceRegions(fc_h, ee.Reducer.mean(), scale=100).getInfo()
        h_map = {f["properties"]["station"]: f["properties"].get("mean") for f in h_res["features"]}

        rows = []
        for s in HKO_STATIONS_V2:
            c = s["station"]
            alb = float(alb_map[c]) if alb_map.get(c) is not None else 0.18
            veg = float(veg_map[c]) if veg_map.get(c) is not None else 0.30
            imp = float(imp_map[c]) if imp_map.get(c) is not None else 0.0
            h_eff = float(h_map[c]) if h_map.get(c) is not None else 0.0
            d_coast_m = float(dist_map[c]) if dist_map.get(c) is not None else 1000.0
            w_frac = float(wat_map[c]) if wat_map.get(c) is not None else 0.0
            tan_a = h_eff / 25.0
            sin2_a = (tan_a * tan_a) / (1.0 + tan_a * tan_a)
            svf = max(0.30, min(0.98, 1.0 - sin2_a))

            rows.append({
                "station": c,
                "name": s["name"],
                "lat": s["lat"],
                "lon": s["lon"],
                "elev_m": s["elev_m"],
                "zone": s["zone"],
                "buffer_m": radius_m,
                "distance_to_coast_km": round(d_coast_m / 1000.0, 4),
                "water_fraction_1km": round(max(0.0, min(1.0, w_frac)), 4),
                "albedo": round(max(0.05, min(0.65, alb)), 4),
                "vegetation_fraction": round(max(0.0, min(1.0, veg)), 4),
                "impervious_fraction": round(max(0.0, min(1.0, imp)), 4),
                "sky_view_factor": round(svf, 4),
                "mean_building_height_m": round(h_eff, 2),
            })

        pd.DataFrame(rows).to_csv(out_path, index=False)
        print(f"Saved V2 {radius_m}m morphology ({len(rows)} stations) -> {out_path}")


if __name__ == "__main__":
    prepare_hko_anomalies_v2()
    extract_gee_v2_all_buffers()
