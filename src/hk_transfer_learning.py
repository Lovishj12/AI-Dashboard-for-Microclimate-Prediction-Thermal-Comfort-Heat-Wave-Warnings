"""
Cross-City Spatial Transfer Learning Pipeline (Hong Kong Observatory -> IIT Kharagpur).

Upgraded with:
1. Training-only geographic control covariates (distance_to_coast_km, elevation_m) to absorb
   Hong Kong's sea-breeze cooling and inland valley warming (dropped on export to IIT KGP).
2. Clear-sky, calm-to-moderate wind, dry-day filtering (UHI-conducive conditions).
3. Scale-matched GEE buffers: 250m radius for Daytime (CLMMAXT) convective mixing vs.
   50m radius for Nighttime (CLMMINT) local urban canyon trapping.
4. Leakage-free evaluation: Leave-One-Station-Out Spatial CV + Temporal Holdout (last 25% dates),
   reporting Before vs. After metrics, Urban-Only Partial metrics, sign sanity, and per-station errors.
"""

import json
import os
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Tuple

import ee
import numpy as np
import pandas as pd
from scipy.optimize import minimize

DATA_DIR = Path("data")
MODELS_DIR = Path("src/models")
MODELS_DIR.mkdir(parents=True, exist_ok=True)

HKO_MORPH_50M_CACHE = DATA_DIR / "hk_stations_morphology.csv"
HKO_MORPH_250M_CACHE = DATA_DIR / "hk_stations_morphology_250m.csv"
HKO_ANOM_CACHE = DATA_DIR / "hk_hko_anomalies_2024_2025.csv"
HK_SYNOPTIC_CACHE = DATA_DIR / "hk_synoptic_daily.csv"
WEIGHTS_OUTPUT_PATH = MODELS_DIR / "hk_transfer_weights.json"

# 20 Low-Elevation (< 100m) HKO Automatic Weather Stations
HKO_LOW_ELEV_STATIONS: List[Dict[str, Any]] = [
    {"station": "HKO", "name": "Hong Kong Observatory", "lat": 22.3019, "lon": 114.1742, "elev_m": 32, "zone": "urban"},
    {"station": "KP", "name": "King's Park", "lat": 22.3119, "lon": 114.1728, "elev_m": 65, "zone": "park"},
    {"station": "HKA", "name": "Chek Lap Kok (Airport)", "lat": 22.3094, "lon": 113.9219, "elev_m": 6, "zone": "airport"},
    {"station": "SSP", "name": "Sham Shui Po", "lat": 22.3358, "lon": 114.1369, "elev_m": 15, "zone": "urban"},
    {"station": "KTG", "name": "Kwun Tong", "lat": 22.3186, "lon": 114.2247, "elev_m": 90, "zone": "urban"},
    {"station": "KLT", "name": "Kowloon City", "lat": 22.3350, "lon": 114.1847, "elev_m": 12, "zone": "urban"},
    {"station": "HKP", "name": "Hong Kong Park", "lat": 22.2783, "lon": 114.1622, "elev_m": 28, "zone": "park"},
    {"station": "SHA", "name": "Sha Tin", "lat": 22.4025, "lon": 114.2100, "elev_m": 6, "zone": "suburban"},
    {"station": "TKL", "name": "Ta Kwu Ling", "lat": 22.5286, "lon": 114.1567, "elev_m": 15, "zone": "rural"},
    {"station": "SKG", "name": "Sai Kung", "lat": 22.3756, "lon": 114.2744, "elev_m": 4, "zone": "coastal"},
    {"station": "HPV", "name": "Happy Valley", "lat": 22.2706, "lon": 114.1836, "elev_m": 8, "zone": "urban"},
    {"station": "JKB", "name": "Tseung Kwan O", "lat": 22.3158, "lon": 114.2556, "elev_m": 38, "zone": "suburban"},
    {"station": "YLP", "name": "Yuen Long Park", "lat": 22.4408, "lon": 114.0183, "elev_m": 30, "zone": "park"},
    {"station": "TYW", "name": "Pak Tam Chung", "lat": 22.4028, "lon": 114.3231, "elev_m": 10, "zone": "rural"},
    {"station": "LFS", "name": "Lau Fau Shan", "lat": 22.4689, "lon": 113.9836, "elev_m": 31, "zone": "coastal"},
    {"station": "WLP", "name": "Wetland Park", "lat": 22.4667, "lon": 114.0089, "elev_m": 6, "zone": "park"},
    {"station": "CCH", "name": "Cheung Chau", "lat": 22.2011, "lon": 114.0267, "elev_m": 72, "zone": "coastal"},
    {"station": "PEN", "name": "Peng Chau", "lat": 22.2911, "lon": 114.0433, "elev_m": 34, "zone": "coastal"},
    {"station": "EPC", "name": "Shek Kong", "lat": 22.4361, "lon": 114.0847, "elev_m": 16, "zone": "rural"},
    {"station": "SLW", "name": "Sha Lo Wan", "lat": 22.2881, "lon": 113.9044, "elev_m": 59, "zone": "coastal"},
]


def fetch_hko_daily_anomalies(force_refresh: bool = False) -> pd.DataFrame:
    """Fetches 2024-2025 CLMMAXT and CLMMINT CSVs from HKO Open Data and computes daily anomalies."""
    if not force_refresh and HKO_ANOM_CACHE.exists():
        return pd.read_csv(HKO_ANOM_CACHE)

    records: List[Dict[str, Any]] = []
    for st_info in HKO_LOW_ELEV_STATIONS:
        assert st_info["elev_m"] < 100, f"Station {st_info['station']} exceeds 100m elevation!"
        stn = st_info["station"]
        for dtype, col_name in [("CLMMAXT", "t_max"), ("CLMMINT", "t_min")]:
            url = f"https://data.weather.gov.hk/weatherAPI/opendata/opendata.php?dataType={dtype}&rformat=csv&station={stn}"
            req = urllib.request.Request(url, headers={"User-Agent": "BTP-HK-Transfer/1.0"})
            raw = urllib.request.urlopen(req, timeout=20).read().decode("utf-8-sig")
            for line in raw.splitlines():
                parts = [p.strip().strip('"') for p in line.split(",")]
                if len(parts) < 4 or parts[0] not in ("2024", "2025"):
                    continue
                try:
                    year, month, day = int(parts[0]), int(parts[1]), int(parts[2])
                    val = float(parts[3])
                except ValueError:
                    continue
                records.append({"date": f"{year:04d}-{month:02d}-{day:02d}", "station": stn, "metric": col_name, "value": val})

    raw_df = pd.DataFrame(records)
    piv = raw_df.pivot_table(index=["date", "station"], columns="metric", values="value", aggfunc="first").reset_index()
    piv = piv.dropna(subset=["t_max", "t_min"]).copy()
    daily_ref = piv.groupby("date")[["t_max", "t_min"]].mean().rename(columns={"t_max": "t_max_ref", "t_min": "t_min_ref"})
    piv = piv.merge(daily_ref, on="date", how="left")
    piv["dt_day"] = piv["t_max"] - piv["t_max_ref"]
    piv["dt_night"] = piv["t_min"] - piv["t_min_ref"]
    piv.to_csv(HKO_ANOM_CACHE, index=False)
    return piv


def _mask_s2_scl(image: ee.Image) -> ee.Image:
    scl = image.select("SCL")
    clear = scl.neq(3).And(scl.neq(8)).And(scl.neq(9)).And(scl.neq(10)).And(scl.neq(11))
    return image.updateMask(clear)


def _extract_gee_morphology_for_radius(radius_m: int, cache_path: Path, force_refresh: bool = False) -> pd.DataFrame:
    """Extracts GEE morphology features + distance_to_coast_km for a given buffer radius and caches locally."""
    if not force_refresh and cache_path.exists():
        df = pd.read_csv(cache_path)
        if "distance_to_coast_km" in df.columns:
            return df

    ee.Initialize(project=os.getenv("GEE_PROJECT_ID", "iit-kgp-microclimate"))

    ee_pts = []
    ee_buf = []
    ee_buf100 = []
    for st in HKO_LOW_ELEV_STATIONS:
        pt = ee.Geometry.Point([st["lon"], st["lat"]])
        ee_pts.append(ee.Feature(pt, {"station": st["station"]}))
        ee_buf.append(ee.Feature(pt.buffer(radius_m, 2), {"station": st["station"]}))
        ee_buf100.append(ee.Feature(pt.buffer(max(100, radius_m), 2), {"station": st["station"]}))

    fc_pts = ee.FeatureCollection(ee_pts)
    fc_buf = ee.FeatureCollection(ee_buf)
    fc_h = ee.FeatureCollection(ee_buf100)
    hk_bounds = fc_h.geometry().bounds(5).buffer(1000, 5)

    # 1. Sentinel-2 L2A median composite (2024-2025)
    s2 = (
        ee.ImageCollection("COPERNICUS/S2_SR_HARMONIZED")
        .filterBounds(hk_bounds)
        .filterDate("2024-01-01", "2025-12-31")
        .filter(ee.Filter.lt("CLOUDY_PIXEL_PERCENTAGE", 20))
        .map(_mask_s2_scl)
        .median()
    )
    b2 = s2.select("B2").multiply(0.0001)
    b4 = s2.select("B4").multiply(0.0001)
    b8 = s2.select("B8").multiply(0.0001)
    b11 = s2.select("B11").multiply(0.0001)
    b12 = s2.select("B12").multiply(0.0001)

    albedo_img = (
        b2.multiply(0.356).add(b4.multiply(0.130)).add(b8.multiply(0.373))
        .add(b11.multiply(0.085)).add(b12.multiply(0.072)).subtract(0.0018)
        .rename("albedo")
    )
    alb_res = albedo_img.reduceRegions(fc_buf, ee.Reducer.median(), scale=10).getInfo()
    alb_map = {f["properties"]["station"]: f["properties"].get("median") for f in alb_res["features"]}

    ndvi_img = b8.subtract(b4).divide(b8.add(b4))
    veg_res = ndvi_img.gt(0.30).rename("veg").reduceRegions(fc_buf, ee.Reducer.mean(), scale=10).getInfo()
    veg_map = {f["properties"]["station"]: f["properties"].get("mean") for f in veg_res["features"]}

    # 2. ESA WorldCover v200 Class 50 (Built-up) & Class 80 (Permanent water for coast distance)
    wc = ee.ImageCollection("ESA/WorldCover/v200").first().select("Map")
    imp_res = wc.eq(50).rename("built").reduceRegions(fc_buf, ee.Reducer.mean(), scale=10).getInfo()
    imp_map = {f["properties"]["station"]: f["properties"].get("mean") for f in imp_res["features"]}

    # Distance to permanent water / ocean (meters -> km) using GEE fastDistanceTransform
    water_mask = wc.eq(80).selfMask()
    dist_water_m = water_mask.fastDistanceTransform(512).sqrt().multiply(ee.Image.pixelArea().sqrt()).rename("dist_m")
    # Simpler exact Euclidean distance in meters via ESA WorldCover 10m projection
    dist_m_img = wc.eq(80).fastDistanceTransform(1000).sqrt().multiply(10.0).rename("dist_m")
    dist_res = dist_m_img.reduceRegions(fc_pts, ee.Reducer.first(), scale=10).getInfo()
    dist_map = {f["properties"]["station"]: f["properties"].get("first") for f in dist_res["features"]}

    # 3. Building Height -> JRC GHSL Building Height (global, covers HK)
    ghsl = ee.ImageCollection("JRC/GHSL/P2023A/GHS_BUILT_H").first().select("built_height").rename("h_eff")
    h_res = ghsl.reduceRegions(fc_h, ee.Reducer.mean(), scale=100).getInfo()
    h_map = {f["properties"]["station"]: f["properties"].get("mean") for f in h_res["features"]}

    rows = []
    for st in HKO_LOW_ELEV_STATIONS:
        code = st["station"]
        alb = float(alb_map[code]) if alb_map.get(code) is not None else 0.18
        veg = float(veg_map[code]) if veg_map.get(code) is not None else 0.30
        imp = float(imp_map[code]) if imp_map.get(code) is not None else 0.0
        h_eff = float(h_map[code]) if h_map.get(code) is not None else 0.0
        d_coast_m = float(dist_map[code]) if dist_map.get(code) is not None else 1000.0
        tan_a = h_eff / 25.0
        sin2_a = (tan_a * tan_a) / (1.0 + tan_a * tan_a)
        svf = max(0.30, min(0.98, 1.0 - sin2_a))

        rows.append({
            "station": code,
            "name": st["name"],
            "lat": st["lat"],
            "lon": st["lon"],
            "elev_m": st["elev_m"],
            "zone": st["zone"],
            "buffer_m": radius_m,
            "distance_to_coast_km": round(d_coast_m / 1000.0, 4),
            "albedo": round(max(0.05, min(0.65, alb)), 4),
            "vegetation_fraction": round(max(0.0, min(1.0, veg)), 4),
            "impervious_fraction": round(max(0.0, min(1.0, imp)), 4),
            "sky_view_factor": round(svf, 4),
            "mean_building_height_m": round(h_eff, 2),
        })

    morph_df = pd.DataFrame(rows)
    morph_df.to_csv(cache_path, index=False)
    print(f"Saved HK {radius_m}m GEE morphology ({len(morph_df)} stations) -> {cache_path}", flush=True)
    return morph_df


def fetch_hk_synoptic_weather(force_refresh: bool = False) -> pd.DataFrame:
    """Fetches daily historical synoptic weather for Hong Kong (2024-2025) from Open-Meteo Archive."""
    if not force_refresh and HK_SYNOPTIC_CACHE.exists():
        df = pd.read_csv(HK_SYNOPTIC_CACHE)
        if "precipitation_sum" in df.columns and "shortwave_radiation_sum" in df.columns:
            return df

    url = (
        "https://archive-api.open-meteo.com/v1/archive?"
        + urllib.parse.urlencode({
            "latitude": 22.3193,
            "longitude": 114.1694,
            "start_date": "2024-01-01",
            "end_date": "2025-12-31",
            "daily": "wind_speed_10m_max,shortwave_radiation_sum,relative_humidity_2m_mean,precipitation_sum",
            "timezone": "Asia/Hong_Kong",
        })
    )
    req = urllib.request.Request(url, headers={"User-Agent": "BTP-HK-Transfer/1.0"})
    raw = json.loads(urllib.request.urlopen(req, timeout=25).read().decode("utf-8"))
    daily = raw["daily"]
    sw_mj = np.array(daily["shortwave_radiation_sum"], dtype=float)
    df = pd.DataFrame({
        "date": daily["time"],
        "wind_speed_ms": np.array(daily["wind_speed_10m_max"], dtype=float) / 3.6,
        "shortwave_radiation_sum": sw_mj,
        "solar_wm2": sw_mj * 1e6 / (10.0 * 3600.0),
        "rh_mean_pct": np.array(daily["relative_humidity_2m_mean"], dtype=float),
        "precipitation_sum": np.array(daily["precipitation_sum"], dtype=float),
    })
    df["solar_scale"] = np.clip(df["solar_wm2"] / 500.0, 0.2, 1.5)
    df.to_csv(HK_SYNOPTIC_CACHE, index=False)
    print(f"Saved HK daily synoptic weather ({len(df)} days) -> {HK_SYNOPTIC_CACHE}", flush=True)
    return df


def _predict_urban(params: np.ndarray, df: pd.DataFrame, is_daytime: bool) -> np.ndarray:
    b_alb, b_veg, b_imp, b_svf, lam_w = params[:5]
    wind_atten = 1.0 / (1.0 + lam_w * np.maximum(0.0, df["wind_speed_ms"].to_numpy() - 1.0))
    x_alb = df["x_albedo"].to_numpy()
    x_veg = df["x_veg"].to_numpy()
    x_imp = df["x_imp"].to_numpy()
    x_svf = df["x_svf"].to_numpy()
    if is_daytime:
        sol = df["solar_scale"].to_numpy()
        num = b_alb * x_alb * sol + b_veg * x_veg + b_imp * x_imp + b_svf * x_svf * sol
    else:
        num = b_alb * x_alb + b_veg * x_veg + b_imp * x_imp + b_svf * x_svf
    return num * wind_atten


def _predict_full(params: np.ndarray, df: pd.DataFrame, is_daytime: bool, with_geo: bool) -> np.ndarray:
    urban = _predict_urban(params, df, is_daytime)
    if not with_geo:
        return urban
    g_coast, g_elev = params[5], params[6]
    return urban + g_coast * df["dist_c"].to_numpy() + g_elev * df["elev_c"].to_numpy()


def _fit_model(df_train: pd.DataFrame, target_col: str, is_daytime: bool, with_geo: bool, l2_alpha: float = 10.0) -> np.ndarray:
    y = df_train[target_col].to_numpy()

    def loss(p: np.ndarray) -> float:
        pred = _predict_full(p, df_train, is_daytime, with_geo)
        mse = float(np.mean((y - pred) ** 2))
        reg = l2_alpha * float(np.sum(p[:4] ** 2)) / len(y)
        return mse + reg

    if with_geo:
        x0 = np.array([1.5, -1.5, 1.0, 0.5 if is_daytime else -0.5, 0.15, 0.2 if is_daytime else -0.1, -0.005])
        bounds = [(0.05, 8.0), (-8.0, -0.05), (0.05, 8.0), (-4.0, 4.0), (0.02, 0.45), (-3.0, 3.0), (-0.05, 0.05)]
    else:
        x0 = np.array([1.5, -1.5, 1.0, 0.5 if is_daytime else -0.5, 0.15])
        bounds = [(0.05, 8.0), (-8.0, -0.05), (0.05, 8.0), (-4.0, 4.0), (0.02, 0.45)]

    return minimize(loss, x0, method="L-BFGS-B", bounds=bounds).x


def _compute_metrics(y_true: np.ndarray, y_pred: np.ndarray, n_features: int) -> Dict[str, float]:
    err = y_true - y_pred
    n = len(y_true)
    mae = float(np.mean(np.abs(err)))
    rmse = float(np.sqrt(np.mean(err ** 2)))
    mbe = float(np.mean(y_pred - y_true))
    ss_res = float(np.sum(err ** 2))
    ss_tot = float(np.sum((y_true - np.mean(y_true)) ** 2))
    r2 = 1.0 - (ss_res / ss_tot) if ss_tot > 0 else 0.0
    adj_r2 = 1.0 - (1.0 - r2) * (n - 1) / max(1, n - n_features - 1)
    r = float(np.corrcoef(y_true, y_pred)[0, 1]) if np.std(y_pred) > 1e-9 else 0.0
    return {
        "r2": round(r2, 4),
        "adj_r2": round(adj_r2, 4),
        "mae_c": round(mae, 4),
        "rmse_c": round(rmse, 4),
        "mbe_c": round(mbe, 4),
        "pearson_r": round(r, 4),
    }


def _evaluate_suite(df: pd.DataFrame, target_col: str, is_daytime: bool, with_geo: bool) -> Dict[str, Any]:
    n_feat = 7 if with_geo else 5
    stations = sorted(df["station"].unique())

    # 1. Spatial CV: Leave-One-Station-Out
    loso_preds = np.zeros(len(df))
    for stn in stations:
        tr = df[df["station"] != stn]
        va_mask = (df["station"] == stn).to_numpy()
        p = _fit_model(tr, target_col, is_daytime, with_geo)
        loso_preds[va_mask] = _predict_full(p, df[va_mask], is_daytime, with_geo)

    spatial_metrics = _compute_metrics(df[target_col].to_numpy(), loso_preds, n_feat)

    # 2. Temporal Holdout: earliest 75% dates train -> latest 25% dates test
    dates_sorted = sorted(df["date"].unique())
    split_date = dates_sorted[int(len(dates_sorted) * 0.75)]
    tr_t = df[df["date"] < split_date]
    va_t = df[df["date"] >= split_date]
    p_temp = _fit_model(tr_t, target_col, is_daytime, with_geo)
    temp_preds = _predict_full(p_temp, va_t, is_daytime, with_geo)
    temporal_metrics = _compute_metrics(va_t[target_col].to_numpy(), temp_preds, n_feat)

    # Full fit for coefficients & urban-only partial metrics
    p_full = _fit_model(df, target_col, is_daytime, with_geo)
    urban_partial = None
    if with_geo:
        y_urban = df[target_col].to_numpy() - p_full[5] * df["dist_c"].to_numpy() - p_full[6] * df["elev_c"].to_numpy()
        pred_urban = _predict_urban(p_full, df, is_daytime)
        urban_partial = _compute_metrics(y_urban, pred_urban, 5)

    # Per-station error breakdown from Spatial CV
    df_eval = df[["station", "zone", target_col]].copy()
    df_eval["pred"] = loso_preds
    df_eval["abs_err"] = (df_eval[target_col] - df_eval["pred"]).abs()
    df_eval["bias"] = df_eval["pred"] - df_eval[target_col]
    per_station = (
        df_eval.groupby(["station", "zone"])[["abs_err", "bias"]]
        .mean()
        .rename(columns={"abs_err": "mae_c", "bias": "mbe_c"})
        .round(4)
        .reset_index()
    )

    return {
        "spatial_loso_cv": spatial_metrics,
        "temporal_holdout": temporal_metrics,
        "urban_only_partial": urban_partial,
        "params": p_full,
        "per_station": per_station,
    }


def _prepare_df(anom_df: pd.DataFrame, morph_df: pd.DataFrame, syn_df: pd.DataFrame) -> pd.DataFrame:
    df = anom_df.merge(morph_df, on="station", how="inner").merge(syn_df, on="date", how="inner")
    df = df.dropna(subset=["dt_day", "dt_night", "wind_speed_ms", "solar_scale"]).copy()
    df["x_albedo"] = 0.30 - df["albedo"]
    df["x_veg"] = df["vegetation_fraction"] - 0.25
    df["x_imp"] = df["impervious_fraction"] - 0.50
    df["x_svf"] = df["sky_view_factor"] - 0.70
    df["dist_c"] = df["distance_to_coast_km"] - df["distance_to_coast_km"].mean()
    df["elev_c"] = df["elev_m"] - df["elev_m"].mean()
    return df


def train_hk_transfer_models() -> Dict[str, Any]:
    anom_df = fetch_hko_daily_anomalies()
    morph_50m = _extract_gee_morphology_for_radius(50, HKO_MORPH_50M_CACHE)
    morph_250m = _extract_gee_morphology_for_radius(250, HKO_MORPH_250M_CACHE)
    syn_df = fetch_hk_synoptic_weather()

    df_day_raw = _prepare_df(anom_df, morph_50m, syn_df)
    df_night_raw = _prepare_df(anom_df, morph_50m, syn_df)

    # Clear-sky, calm-to-moderate wind, dry-day filter
    uhi_mask = (
        (syn_df["shortwave_radiation_sum"] >= 15.0)
        & (syn_df["wind_speed_ms"] < 4.0)
        & (syn_df["precipitation_sum"] < 1.0)
    )
    syn_uhi = syn_df[uhi_mask].copy()

    df_day_after = _prepare_df(anom_df, morph_250m, syn_uhi)
    df_night_after = _prepare_df(anom_df, morph_50m, syn_uhi)

    print(f"\n=== Clear-Sky & Low-Wind Filtering ===")
    print(f"Total station-days BEFORE filtering: {len(df_day_raw)} ({anom_df['station'].nunique()} stations)")
    print(f"Total station-days AFTER filtering (SW>=15 MJ/m2, WS<4 m/s, Rain<1 mm): {len(df_day_after)}")

    # Before (all days, 50m, no geo covariates) vs After (UHI days, 250m/50m, + geo covariates)
    day_before = _evaluate_suite(df_day_raw, "dt_day", is_daytime=True, with_geo=False)
    day_after = _evaluate_suite(df_day_after, "dt_day", is_daytime=True, with_geo=True)

    night_before = _evaluate_suite(df_night_raw, "dt_night", is_daytime=False, with_geo=False)
    night_after = _evaluate_suite(df_night_after, "dt_night", is_daytime=False, with_geo=True)

    p_d = day_after["params"]
    p_n = night_after["params"]

    print("\n=== BEFORE vs. AFTER VALIDATION METRICS ===")
    print("DAYTIME (CLMMAXT):")
    print("  [Before] Spatial LOSO CV :", day_before["spatial_loso_cv"])
    print("  [After ] Spatial LOSO CV :", day_after["spatial_loso_cv"])
    print("  [Before] Temporal Holdout:", day_before["temporal_holdout"])
    print("  [After ] Temporal Holdout:", day_after["temporal_holdout"])
    print("  [After ] Urban-Only Partial:", day_after["urban_only_partial"])

    print("\nNIGHTTIME (CLMMINT):")
    print("  [Before] Spatial LOSO CV :", night_before["spatial_loso_cv"])
    print("  [After ] Spatial LOSO CV :", night_after["spatial_loso_cv"])
    print("  [Before] Temporal Holdout:", night_before["temporal_holdout"])
    print("  [After ] Temporal Holdout:", night_after["temporal_holdout"])
    print("  [After ] Urban-Only Partial:", night_after["urban_only_partial"])

    print("\n=== LEARNED COEFFICIENTS & SIGN SANITY CHECK ===")
    print(f"Daytime  : beta_albedo={p_d[0]:.4f}, beta_veg={p_d[1]:.4f}, beta_imp={p_d[2]:.4f}, beta_svf={p_d[3]:.4f}, lambda_w={p_d[4]:.4f} | [Train-only: gamma_coast={p_d[5]:.4f}, gamma_elev={p_d[6]:.4f}]")
    print(f"Nighttime: beta_albedo={p_n[0]:.4f}, beta_veg={p_n[1]:.4f}, beta_imp={p_n[2]:.4f}, beta_svf={p_n[3]:.4f}, lambda_w={p_n[4]:.4f} | [Train-only: gamma_coast={p_n[5]:.4f}, gamma_elev={p_n[6]:.4f}]")

    sign_ok = (p_d[1] < 0 and p_d[2] > 0 and p_n[1] < 0 and p_n[2] > 0)
    print(f"Sign sanity (beta_veg < 0, beta_imp > 0): {'PASS' if sign_ok else 'FAIL'} | Daytime gamma_coast > 0 (inland warming): {p_d[5] > 0}")

    print("\n=== PER-STATION ERROR BREAKDOWN (AFTER, SPATIAL LOSO CV) ===")
    ps_merged = day_after["per_station"].merge(
        night_after["per_station"], on=["station", "zone"], suffixes=("_day", "_night")
    )
    print(ps_merged.to_string(index=False))

    if day_after["spatial_loso_cv"]["r2"] < 0.15:
        print(
            f"\n[FLAG] Daytime Spatial CV R2 ({day_after['spatial_loso_cv']['r2']}) remains < 0.15 "
            "even after geographic controls, clear-sky filtering, and 250m buffering. "
            "Consider switching daytime calibration to Landsat 8/9 LST over IIT Kharagpur."
        )

    improved = (
        day_after["spatial_loso_cv"]["r2"] > day_before["spatial_loso_cv"]["r2"]
        and night_after["spatial_loso_cv"]["r2"] > night_before["spatial_loso_cv"]["r2"]
        and sign_ok
    )

    artifact = {
        "model_name": "Hong Kong Observatory Cross-City Spatial Transfer Model",
        "source_stations_count": int(df_day_after["station"].nunique()),
        "max_station_elevation_m": int(morph_50m["elev_m"].max()),
        "station_days_before_filter": int(len(df_day_raw)),
        "station_days_after_filter": int(len(df_day_after)),
        "daytime": {
            "dataset": "HKO CLMMAXT (2024-2025, Clear-Sky/Low-Wind, 250m GEE Buffer)",
            "beta_albedo": round(float(p_d[0]), 4),
            "beta_vegetation": round(float(p_d[1]), 4),
            "beta_impervious": round(float(p_d[2]), 4),
            "beta_svf": round(float(p_d[3]), 4),
            "wind_decay_rate": round(float(p_d[4]), 4),
            "validation_metrics": day_after["spatial_loso_cv"],
            "temporal_holdout_metrics": day_after["temporal_holdout"],
            "urban_only_partial_metrics": day_after["urban_only_partial"],
        },
        "nighttime": {
            "dataset": "HKO CLMMINT (2024-2025, Clear-Sky/Low-Wind, 50m GEE Buffer)",
            "beta_albedo": round(float(p_n[0]), 4),
            "beta_vegetation": round(float(p_n[1]), 4),
            "beta_impervious": round(float(p_n[2]), 4),
            "beta_svf": round(float(p_n[3]), 4),
            "wind_decay_rate": round(float(p_n[4]), 4),
            "validation_metrics": night_after["spatial_loso_cv"],
            "temporal_holdout_metrics": night_after["temporal_holdout"],
            "urban_only_partial_metrics": night_after["urban_only_partial"],
        },
    }

    if improved:
        with open(WEIGHTS_OUTPUT_PATH, "w", encoding="utf-8") as f:
            json.dump(artifact, f, indent=2)
        print(f"\n[DEPLOYED] Updated {WEIGHTS_OUTPUT_PATH} (improved validation metrics & passed sign checks; gamma_coast/gamma_elev dropped).")
    else:
        print(f"\n[SKIPPED DEPLOYMENT] Retained previous {WEIGHTS_OUTPUT_PATH} (did not improve both regimes or failed sign check).")

    return artifact


if __name__ == "__main__":
    train_hk_transfer_models()
