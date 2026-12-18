"""
Systematic, Leakage-Free Benchmark Suite for Hong Kong Cross-City Spatial Transfer Learning.

Evaluates Baselines and Strategies 1-10 using:
  - Primary: Leave-One-Station-Out (LOSO) CV across all 20 HKO stations (<100m elev),
    with nested station-based GroupKFold hyperparameter tuning and train-only preprocessing.
  - Secondary: Chronological Temporal Holdout (2024 Train -> 2025 Test).

Outputs machine-readable CSVs to `reports/hk_transfer/`:
  - `benchmark_summary.csv`
  - `loso_fold_results.csv`
  - `data_audit_summary.csv`
  - `domain_shift_hk_vs_kgp.csv`
  - `learned_coefficients.csv`
"""

import json
import time
import warnings
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

import numpy as np
import pandas as pd
from scipy.optimize import minimize
from sklearn.ensemble import HistGradientBoostingRegressor, RandomForestRegressor
from sklearn.linear_model import HuberRegressor, Ridge
from sklearn.model_selection import GroupKFold
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import SplineTransformer, StandardScaler

from src.downscaling_coefficients import LITERATURE_COEFFICIENTS

warnings.filterwarnings("ignore")

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data"
MODELS_DIR = ROOT / "src" / "models"
REPORTS_DIR = ROOT / "reports" / "hk_transfer"

MORPH_COLS = ["albedo", "vegetation_fraction", "impervious_fraction", "sky_view_factor"]
BASE_CENTERS = {
    "albedo": 0.30,
    "vegetation_fraction": 0.25,
    "impervious_fraction": 0.50,
    "sky_view_factor": 0.70,
}


def compute_metrics(y_true: np.ndarray, y_pred: np.ndarray) -> Dict[str, float]:
    y_true = np.asarray(y_true, dtype=float)
    y_pred = np.asarray(y_pred, dtype=float)
    err = y_pred - y_true
    mae = float(np.mean(np.abs(err)))
    rmse = float(np.sqrt(np.mean(err ** 2)))
    mbe = float(np.mean(err))
    ss_res = float(np.sum((y_true - y_pred) ** 2))
    ss_tot = float(np.sum((y_true - np.mean(y_true)) ** 2))
    r2 = float(1.0 - ss_res / ss_tot) if ss_tot > 1e-12 else 0.0
    if np.std(y_true) > 1e-9 and np.std(y_pred) > 1e-9:
        pearson_r = float(np.corrcoef(y_true, y_pred)[0, 1])
    else:
        pearson_r = 0.0
    return {
        "r2": r2,
        "mae": mae,
        "rmse": rmse,
        "mbe": mbe,
        "pearson_r": pearson_r,
        "n_obs": int(len(y_true)),
    }


def load_merged_datasets() -> Tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    hko = pd.read_csv(DATA_DIR / "hk_hko_anomalies_2024_2025.csv")
    m50 = pd.read_csv(DATA_DIR / "hk_stations_morphology.csv")
    m250 = pd.read_csv(DATA_DIR / "hk_stations_morphology_250m.csv")
    syn = pd.read_csv(DATA_DIR / "hk_synoptic_daily.csv")

    df50 = hko.merge(m50, on="station", how="inner").merge(syn, on="date", how="inner")
    df250 = hko.merge(m250, on="station", how="inner").merge(syn, on="date", how="inner")
    return df50, df250, m50, m250


def build_centered_morph(df: pd.DataFrame) -> np.ndarray:
    x_alb = BASE_CENTERS["albedo"] - df["albedo"].to_numpy(dtype=float)
    x_veg = df["vegetation_fraction"].to_numpy(dtype=float) - BASE_CENTERS["vegetation_fraction"]
    x_imp = df["impervious_fraction"].to_numpy(dtype=float) - BASE_CENTERS["impervious_fraction"]
    x_svf = df["sky_view_factor"].to_numpy(dtype=float) - BASE_CENTERS["sky_view_factor"]
    return np.column_stack([x_alb, x_veg, x_imp, x_svf])


def fit_constrained_physics_ridge(
    df_train: pd.DataFrame,
    target_col: str,
    is_daytime: bool,
    l2_alpha: float = 10.0,
    use_geo_controls: bool = False,
    station_balanced: bool = False,
    relaxed_bounds: bool = False,
) -> Dict[str, Any]:
    """
    Fit the exact physics-constrained Ridge formulation on df_train ONLY.
    All geographic centering (mean_dist, mean_elev) is computed on df_train ONLY.
    """
    X_m = build_centered_morph(df_train)
    wind = df_train["wind_speed_ms"].to_numpy(dtype=float)
    solar_scale = df_train["solar_scale"].to_numpy(dtype=float) if is_daytime else np.ones(len(df_train))
    y = df_train[target_col].to_numpy(dtype=float)

    mean_dist = float(df_train["distance_to_coast_km"].mean())
    mean_elev = float(df_train["elev_m"].mean())
    dist_c = df_train["distance_to_coast_km"].to_numpy(dtype=float) - mean_dist
    elev_c = df_train["elev_m"].to_numpy(dtype=float) - mean_elev

    if station_balanced:
        counts = df_train["station"].map(df_train["station"].value_counts()).to_numpy(dtype=float)
        weights = (1.0 / counts)
        weights = weights / np.mean(weights)
    else:
        weights = np.ones(len(df_train), dtype=float)

    def predict_raw(params: np.ndarray, X_in: np.ndarray, w_in: np.ndarray, s_in: np.ndarray,
                    d_in: np.ndarray, e_in: np.ndarray, keep_geo: bool = True) -> np.ndarray:
        b_alb, b_veg, b_imp, b_svf, lam = params[:5]
        wind_att = 1.0 / (1.0 + lam * np.maximum(0.0, w_in - 1.0))
        if is_daytime:
            urban = ((b_alb * s_in) * X_in[:, 0] + b_veg * X_in[:, 1] + b_imp * X_in[:, 2] + (b_svf * s_in) * X_in[:, 3]) * wind_att
        else:
            urban = (b_alb * X_in[:, 0] + b_veg * X_in[:, 1] + b_imp * X_in[:, 2] + b_svf * X_in[:, 3]) * wind_att
        if use_geo_controls and keep_geo:
            g_coast, g_elev = params[5], params[6]
            return urban + g_coast * d_in + g_elev * e_in
        return urban

    def loss(params: np.ndarray) -> float:
        pred = predict_raw(params, X_m, wind, solar_scale, dist_c, elev_c, keep_geo=True)
        mse = float(np.mean(weights * (pred - y) ** 2))
        reg = float(l2_alpha * np.sum(params[:4] ** 2)) / len(y)
        return mse + reg

    if relaxed_bounds:
        bounds = [(-15.0, 15.0), (-15.0, 15.0), (-15.0, 15.0), (-15.0, 15.0), (0.0, 1.5)]
        init = [1.0, -1.0, 1.0, -0.5, 0.15]
    elif is_daytime:
        bounds = [(0.1, 15.0), (-15.0, -0.1), (0.1, 15.0), (-10.0, 10.0), (0.02, 0.8)]
        init = [3.0, -2.5, 2.5, 0.5, 0.15]
    else:
        bounds = [(0.1, 15.0), (-15.0, -0.1), (0.1, 15.0), (-15.0, -0.1), (0.02, 0.8)]
        init = [2.5, -1.5, 2.5, -2.5, 0.15]

    if use_geo_controls:
        bounds = bounds + [(-5.0, 5.0), (-0.1, 0.1)]
        init = init + [0.5, -0.01]

    res = minimize(loss, np.array(init, dtype=float), method="L-BFGS-B", bounds=bounds)
    p = res.x
    return {
        "params": p,
        "bounds": bounds,
        "mean_dist": mean_dist,
        "mean_elev": mean_elev,
        "use_geo_controls": use_geo_controls,
        "is_daytime": is_daytime,
        "l2_alpha": l2_alpha,
    }


def predict_constrained_physics_ridge(model: Dict[str, Any], df_test: pd.DataFrame, keep_geo_at_test: bool = False) -> np.ndarray:
    p = model["params"]
    X_m = build_centered_morph(df_test)
    wind = df_test["wind_speed_ms"].to_numpy(dtype=float)
    solar_scale = df_test["solar_scale"].to_numpy(dtype=float) if model["is_daytime"] else np.ones(len(df_test))
    b_alb, b_veg, b_imp, b_svf, lam = p[:5]
    wind_att = 1.0 / (1.0 + lam * np.maximum(0.0, wind - 1.0))
    if model["is_daytime"]:
        urban = ((b_alb * solar_scale) * X_m[:, 0] + b_veg * X_m[:, 1] + b_imp * X_m[:, 2] + (b_svf * solar_scale) * X_m[:, 3]) * wind_att
    else:
        urban = (b_alb * X_m[:, 0] + b_veg * X_m[:, 1] + b_imp * X_m[:, 2] + b_svf * X_m[:, 3]) * wind_att
    if model["use_geo_controls"] and keep_geo_at_test:
        d_c = df_test["distance_to_coast_km"].to_numpy(dtype=float) - model["mean_dist"]
        e_c = df_test["elev_m"].to_numpy(dtype=float) - model["mean_elev"]
        return np.clip(urban + p[5] * d_c + p[6] * e_c, -3.5, 4.0)
    return np.clip(urban, -3.5, 4.0)


def literature_prior_predict(df: pd.DataFrame, is_daytime: bool) -> np.ndarray:
    """Deterministic literature physics prior (for Strategy 9 Hybrid residual)."""
    c = LITERATURE_COEFFICIENTS
    X_m = build_centered_morph(df)
    wind = df["wind_speed_ms"].to_numpy(dtype=float)
    wind_att = 1.0 / (1.0 + c["wind_decay_rate"] * np.maximum(0.0, wind - 1.0))
    if is_daytime:
        solar_scale = df["solar_scale"].to_numpy(dtype=float)
        b_alb = c["beta_albedo"] * solar_scale
        b_svf = c["beta_svf"] * solar_scale
    else:
        b_alb = 0.0
        b_svf = -c["beta_svf"]  # nighttime radiative cooling with open sky
    raw = (b_alb * X_m[:, 0] + c["beta_vegetation"] * X_m[:, 1] + c["beta_impervious"] * X_m[:, 2] + b_svf * X_m[:, 3]) * wind_att
    return np.clip(raw, -3.5, 4.0)


def round2_deployed_predict(df: pd.DataFrame, weights_json: Dict[str, Any], is_daytime: bool) -> np.ndarray:
    c = weights_json["daytime" if is_daytime else "nighttime"]
    X_m = build_centered_morph(df)
    wind = df["wind_speed_ms"].to_numpy(dtype=float)
    wind_att = 1.0 / (1.0 + c["wind_decay_rate"] * np.maximum(0.0, wind - 1.0))
    if is_daytime:
        solar_scale = df["solar_scale"].to_numpy(dtype=float)
        b_alb = c["beta_albedo"] * solar_scale
        b_svf = c["beta_svf"] * solar_scale
    else:
        b_alb = c["beta_albedo"]
        b_svf = c["beta_svf"]
    raw = (b_alb * X_m[:, 0] + c["beta_vegetation"] * X_m[:, 1] + c["beta_impervious"] * X_m[:, 2] + b_svf * X_m[:, 3]) * wind_att
    return np.clip(raw, -3.5, 4.0)


def build_feature_matrix(df: pd.DataFrame, feature_set: str, is_daytime: bool) -> np.ndarray:
    base = build_centered_morph(df)
    if feature_set == "morph4":
        return base
    if feature_set == "morph4_wind_solar":
        wind = df["wind_speed_ms"].to_numpy(dtype=float)
        sol = df["solar_scale"].to_numpy(dtype=float) if is_daytime else np.zeros(len(df))
        return np.column_stack([base, wind, sol])
    if feature_set == "morph_plus_height":
        h = df["mean_building_height_m"].to_numpy(dtype=float)
        return np.column_stack([base, h])
    if feature_set == "morph_plus_interactions":
        wind = df["wind_speed_ms"].to_numpy(dtype=float)
        sol = df["solar_wm2"].to_numpy(dtype=float) / 500.0
        rh = df["rh_mean_pct"].to_numpy(dtype=float) / 100.0
        h = df["mean_building_height_m"].to_numpy(dtype=float)
        return np.column_stack([
            base,
            h,
            base[:, 0] * sol,
            base[:, 1] * sol,
            base[:, 2] * sol,
            base[:, 3] * wind,
            base[:, 1] * rh,
        ])
    if feature_set == "morph_plus_geo":
        dist = df["distance_to_coast_km"].to_numpy(dtype=float)
        elev = df["elev_m"].to_numpy(dtype=float)
        return np.column_stack([base, dist, elev])
    raise ValueError(f"Unknown feature_set: {feature_set}")


def nested_tune_sklearn(
    df_train: pd.DataFrame,
    target_col: str,
    feature_set: str,
    is_daytime: bool,
    estimator_builder: Callable[[Dict[str, Any]], Any],
    param_grid: List[Dict[str, Any]],
    use_station_weights: bool = False,
) -> Tuple[Any, Dict[str, Any]]:
    """Leakage-free inner GroupKFold (by station) hyperparameter tuning."""
    X_tr = build_feature_matrix(df_train, feature_set, is_daytime)
    y_tr = df_train[target_col].to_numpy(dtype=float)
    groups = df_train["station"].to_numpy()

    if len(param_grid) == 1:
        best_params = param_grid[0]
    else:
        n_groups = df_train["station"].nunique()
        gkf = GroupKFold(n_splits=min(5, n_groups))
        best_rmse = float("inf")
        best_params = param_grid[0]
        for params in param_grid:
            fold_preds = np.zeros_like(y_tr)
            for tr_idx, va_idx in gkf.split(X_tr, y_tr, groups):
                est = estimator_builder(params)
                if use_station_weights:
                    st_series = df_train.iloc[tr_idx]["station"]
                    cnt = st_series.map(st_series.value_counts()).to_numpy(dtype=float)
                    sw = 1.0 / cnt
                    sw /= np.mean(sw)
                    try:
                        est.fit(X_tr[tr_idx], y_tr[tr_idx], reg__sample_weight=sw)
                    except (TypeError, ValueError):
                        try:
                            est.fit(X_tr[tr_idx], y_tr[tr_idx], sample_weight=sw)
                        except TypeError:
                            est.fit(X_tr[tr_idx], y_tr[tr_idx])
                else:
                    est.fit(X_tr[tr_idx], y_tr[tr_idx])
                fold_preds[va_idx] = est.predict(X_tr[va_idx])
            rmse = float(np.sqrt(np.mean((y_tr - fold_preds) ** 2)))
            if rmse < best_rmse:
                best_rmse = rmse
                best_params = params

    final_est = estimator_builder(best_params)
    if use_station_weights:
        st_series = df_train["station"]
        cnt = st_series.map(st_series.value_counts()).to_numpy(dtype=float)
        sw = 1.0 / cnt
        sw /= np.mean(sw)
        try:
            final_est.fit(X_tr, y_tr, reg__sample_weight=sw)
        except (TypeError, ValueError):
            try:
                final_est.fit(X_tr, y_tr, sample_weight=sw)
            except TypeError:
                final_est.fit(X_tr, y_tr)
    else:
        final_est.fit(X_tr, y_tr)
    return final_est, best_params


def evaluate_strategy(
    name: str,
    df_eval: pd.DataFrame,
    target_col: str,
    is_daytime: bool,
    fit_predict_fn: Callable[[pd.DataFrame, pd.DataFrame], Tuple[np.ndarray, str]],
    df_train_override: Optional[pd.DataFrame] = None,
) -> Tuple[Dict[str, Any], List[Dict[str, Any]]]:
    """
    Run full LOSO CV + 2024->2025 Temporal Holdout for a strategy.
    If df_train_override is provided (e.g., Strategy 8 trained on filtered subset, evaluated on df_eval),
    training folds only use rows from df_train_override excluding the held-out station.
    """
    stations = sorted(df_eval["station"].unique())
    t0 = time.perf_counter()

    all_true, all_pred = [], []
    fold_rows = []
    chosen_configs = []

    train_source = df_train_override if df_train_override is not None else df_eval

    for st in stations:
        df_tr = train_source[train_source["station"] != st]
        df_te = df_eval[df_eval["station"] == st]
        preds, cfg_str = fit_predict_fn(df_tr, df_te)
        y_te = df_te[target_col].to_numpy(dtype=float)
        m = compute_metrics(y_te, preds)
        m.update({
            "strategy": name,
            "regime": "daytime" if is_daytime else "nighttime",
            "station": st,
            "zone": str(df_te["zone"].iloc[0]),
            "n_train": len(df_tr),
            "config": cfg_str,
        })
        fold_rows.append(m)
        all_true.append(y_te)
        all_pred.append(preds)
        chosen_configs.append(cfg_str)

    loso_time_s = time.perf_counter() - t0
    y_all = np.concatenate(all_true)
    p_all = np.concatenate(all_pred)
    agg = compute_metrics(y_all, p_all)

    # Urban-only subset metrics
    urban_mask = df_eval["zone"].isin(["urban", "suburban"]).to_numpy()
    # Realign mask with station-ordered concatenation
    ordered_eval = pd.concat([df_eval[df_eval["station"] == st] for st in stations], ignore_index=True)
    urban_mask = ordered_eval["zone"].isin(["urban", "suburban"]).to_numpy()
    urban_m = compute_metrics(y_all[urban_mask], p_all[urban_mask]) if urban_mask.any() else {"r2": np.nan, "mae": np.nan, "rmse": np.nan}

    fold_maes = [r["mae"] for r in fold_rows]
    fold_rmses = [r["rmse"] for r in fold_rows]

    # Temporal 2024 -> 2025
    t1 = time.perf_counter()
    tr_temp = train_source[train_source["date"] < "2025-01-01"]
    te_temp = df_eval[df_eval["date"] >= "2025-01-01"]
    temp_preds, temp_cfg = fit_predict_fn(tr_temp, te_temp)
    temp_m = compute_metrics(te_temp[target_col].to_numpy(dtype=float), temp_preds)
    temp_time_s = time.perf_counter() - t1

    summary = {
        "strategy": name,
        "regime": "daytime" if is_daytime else "nighttime",
        "n_stations": len(stations),
        "n_train_total": len(train_source),
        "n_eval_obs": len(y_all),
        "loso_r2": round(agg["r2"], 4),
        "loso_mae": round(agg["mae"], 4),
        "loso_rmse": round(agg["rmse"], 4),
        "loso_mbe": round(agg["mbe"], 4),
        "loso_pearson_r": round(agg["pearson_r"], 4),
        "loso_station_mae_mean": round(float(np.mean(fold_maes)), 4),
        "loso_station_mae_std": round(float(np.std(fold_maes)), 4),
        "loso_station_rmse_mean": round(float(np.mean(fold_rmses)), 4),
        "loso_urban_r2": round(urban_m["r2"], 4),
        "loso_urban_mae": round(urban_m["mae"], 4),
        "temp_2025_r2": round(temp_m["r2"], 4),
        "temp_2025_mae": round(temp_m["mae"], 4),
        "temp_2025_rmse": round(temp_m["rmse"], 4),
        "loso_runtime_s": round(loso_time_s, 3),
        "temp_runtime_s": round(temp_time_s, 3),
        "sample_config": temp_cfg,
    }
    return summary, fold_rows


def run_benchmark() -> None:
    REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    df50, df250, m50, m250 = load_merged_datasets()
    with open(MODELS_DIR / "hk_transfer_weights.json", "r", encoding="utf-8") as f:
        r2_weights = json.load(f)

    # Round 3 filter mask
    def r3_filter(df: pd.DataFrame) -> pd.DataFrame:
        return df[(df["shortwave_radiation_sum"] >= 15.0) & (df["wind_speed_ms"] < 4.0) & (df["precipitation_sum"] < 1.0)].copy()

    def clear_filter(df: pd.DataFrame) -> pd.DataFrame:
        return df[(df["shortwave_radiation_sum"] >= 12.0) & (df["precipitation_sum"] < 1.0)].copy()

    def dry_calm_filter(df: pd.DataFrame) -> pd.DataFrame:
        return df[(df["wind_speed_ms"] < 5.0) & (df["precipitation_sum"] < 1.0)].copy()

    summaries: List[Dict[str, Any]] = []
    all_folds: List[Dict[str, Any]] = []
    coef_rows: List[Dict[str, Any]] = []

    for regime in ["daytime", "nighttime"]:
        is_day = regime == "daytime"
        target_col = "dt_day" if is_day else "dt_night"
        df_base = df50  # canonical 50m baseline for apples-to-apples full comparison
        df_r3_buf = df250 if is_day else df50

        print(f"\n=== Benchmarking {regime.upper()} ({len(df_base)} obs, 20 stations) ===")

        # B0: Zero anomaly
        s, f_rows = evaluate_strategy(
            "B0_zero_anomaly", df_base, target_col, is_day,
            lambda tr, te: (np.zeros(len(te)), "const=0.0"),
        )
        summaries.append(s); all_folds.extend(f_rows)

        # B1: Train-fold mean
        s, f_rows = evaluate_strategy(
            "B1_train_mean", df_base, target_col, is_day,
            lambda tr, te: (np.full(len(te), float(tr[target_col].mean())), f"mean={tr[target_col].mean():.4f}"),
        )
        summaries.append(s); all_folds.extend(f_rows)

        # B2: Deployed Round 2
        s, f_rows = evaluate_strategy(
            "B2_round2_deployed", df_base, target_col, is_day,
            lambda tr, te: (round2_deployed_predict(te, r2_weights, is_day), "round2_json"),
        )
        summaries.append(s); all_folds.extend(f_rows)

        # S1a: Reproduce Round 2 Constrained Ridge (full, 50m, l2=10, no geo)
        def s1a_fn(tr, te):
            m = fit_constrained_physics_ridge(tr, target_col, is_day, l2_alpha=10.0, use_geo_controls=False)
            return predict_constrained_physics_ridge(m, te), f"l2=10,bounds=strict,p={np.round(m['params'],3).tolist()}"
        s, f_rows = evaluate_strategy("S1a_round2_ridge_repro", df_base, target_col, is_day, s1a_fn)
        summaries.append(s); all_folds.extend(f_rows)
        m_full_s1a = fit_constrained_physics_ridge(df_base, target_col, is_day, l2_alpha=10.0, use_geo_controls=False)
        coef_rows.append({"strategy": "S1a_round2_ridge_repro", "regime": regime, "b_alb": m_full_s1a["params"][0], "b_veg": m_full_s1a["params"][1], "b_imp": m_full_s1a["params"][2], "b_svf": m_full_s1a["params"][3], "lam_w": m_full_s1a["params"][4]})

        # S1b: Reproduce Round 3 on Round 3 filtered subset (250m day / 50m night, geo train-only dropped at test)
        df_r3_sub = r3_filter(df_r3_buf)
        def s1b_fn(tr, te):
            m = fit_constrained_physics_ridge(tr, target_col, is_day, l2_alpha=10.0, use_geo_controls=True)
            return predict_constrained_physics_ridge(m, te, keep_geo_at_test=False), f"r3_filtered,l2=10,geo_drop"
        s, f_rows = evaluate_strategy("S1b_round3_filtered_subset", df_r3_sub, target_col, is_day, s1b_fn)
        summaries.append(s); all_folds.extend(f_rows)

        # S1c: Round 3 trained on filtered subset, evaluated on ALL days (apples-to-apples)
        s, f_rows = evaluate_strategy("S1c_round3_train_eval_full", df_r3_buf, target_col, is_day, s1b_fn, df_train_override=df_r3_sub)
        summaries.append(s); all_folds.extend(f_rows)

        # S2a: Unconstrained Ridge with nested station-CV alpha
        def s2a_fn(tr, te):
            est, bp = nested_tune_sklearn(
                tr, target_col, "morph4", is_day,
                lambda p: Pipeline([("sc", StandardScaler()), ("reg", Ridge(alpha=p["alpha"]))]),
                [{"alpha": a} for a in [1.0, 10.0, 50.0, 200.0, 1000.0, 5000.0]],
            )
            return np.clip(est.predict(build_feature_matrix(te, "morph4", is_day)), -3.5, 4.0), f"alpha={bp['alpha']}"
        s, f_rows = evaluate_strategy("S2a_ridge_nested_unconstrained", df_base, target_col, is_day, s2a_fn)
        summaries.append(s); all_folds.extend(f_rows)

        # S2b: Station-balanced Ridge with nested alpha
        def s2b_fn(tr, te):
            est, bp = nested_tune_sklearn(
                tr, target_col, "morph4", is_day,
                lambda p: Pipeline([("sc", StandardScaler()), ("reg", Ridge(alpha=p["alpha"]))]),
                [{"alpha": a} for a in [1.0, 10.0, 50.0, 200.0, 1000.0, 5000.0]],
                use_station_weights=True,
            )
            return np.clip(est.predict(build_feature_matrix(te, "morph4", is_day)), -3.5, 4.0), f"balanced,alpha={bp['alpha']}"
        s, f_rows = evaluate_strategy("S2b_ridge_station_balanced", df_base, target_col, is_day, s2b_fn)
        summaries.append(s); all_folds.extend(f_rows)

        # S2c: Robust HuberRegressor
        def s2c_fn(tr, te):
            est, bp = nested_tune_sklearn(
                tr, target_col, "morph4", is_day,
                lambda p: Pipeline([("sc", StandardScaler()), ("reg", HuberRegressor(alpha=p["alpha"], max_iter=500))]),
                [{"alpha": a} for a in [1.0, 10.0, 100.0, 1000.0]],
            )
            return np.clip(est.predict(build_feature_matrix(te, "morph4", is_day)), -3.5, 4.0), f"huber_alpha={bp['alpha']}"
        s, f_rows = evaluate_strategy("S2c_huber_robust", df_base, target_col, is_day, s2c_fn)
        summaries.append(s); all_folds.extend(f_rows)

        # S2d: Constrained Physics Ridge with nested L2 search & relaxed vs strict bounds
        def s2d_fn(tr, te):
            gkf = GroupKFold(n_splits=5)
            groups = tr["station"].to_numpy()
            best_rmse, best_cfg = float("inf"), (100.0, False)
            for l2v in [10.0, 100.0, 500.0, 2000.0]:
                for rel in [False, True]:
                    preds_cv = np.zeros(len(tr))
                    for ti, vi in gkf.split(tr, tr[target_col], groups):
                        m_in = fit_constrained_physics_ridge(tr.iloc[ti], target_col, is_day, l2_alpha=l2v, relaxed_bounds=rel)
                        preds_cv[vi] = predict_constrained_physics_ridge(m_in, tr.iloc[vi])
                    rmse = float(np.sqrt(np.mean((tr[target_col].to_numpy() - preds_cv) ** 2)))
                    if rmse < best_rmse:
                        best_rmse = rmse
                        best_cfg = (l2v, rel)
            m_fin = fit_constrained_physics_ridge(tr, target_col, is_day, l2_alpha=best_cfg[0], relaxed_bounds=best_cfg[1])
            return predict_constrained_physics_ridge(m_fin, te), f"l2={best_cfg[0]},relaxed={best_cfg[1]},p={np.round(m_fin['params'],3).tolist()}"
        s, f_rows = evaluate_strategy("S2d_constrained_ridge_nested", df_base, target_col, is_day, s2d_fn)
        summaries.append(s); all_folds.extend(f_rows)

        # S3: GAM (SplineTransformer + Ridge)
        def s3_fn(tr, te):
            est, bp = nested_tune_sklearn(
                tr, target_col, "morph4", is_day,
                lambda p: Pipeline([
                    ("sc", StandardScaler()),
                    ("sp", SplineTransformer(n_knots=4, degree=2, include_bias=False)),
                    ("reg", Ridge(alpha=p["alpha"])),
                ]),
                [{"alpha": a} for a in [10.0, 100.0, 500.0, 2000.0, 10000.0]],
            )
            return np.clip(est.predict(build_feature_matrix(te, "morph4", is_day)), -3.5, 4.0), f"gam_alpha={bp['alpha']}"
        s, f_rows = evaluate_strategy("S3_gam_spline_ridge", df_base, target_col, is_day, s3_fn)
        summaries.append(s); all_folds.extend(f_rows)

        # S4: Random Forest
        def s4_fn(tr, te):
            est, bp = nested_tune_sklearn(
                tr, target_col, "morph4_wind_solar", is_day,
                lambda p: RandomForestRegressor(
                    n_estimators=80, max_depth=p["max_depth"], min_samples_leaf=p["min_samples_leaf"],
                    random_state=42, n_jobs=-1,
                ),
                [{"max_depth": 2, "min_samples_leaf": 50}, {"max_depth": 3, "min_samples_leaf": 50}, {"max_depth": 4, "min_samples_leaf": 100}],
            )
            return np.clip(est.predict(build_feature_matrix(te, "morph4_wind_solar", is_day)), -3.5, 4.0), f"rf={bp}"
        s, f_rows = evaluate_strategy("S4_random_forest", df_base, target_col, is_day, s4_fn)
        summaries.append(s); all_folds.extend(f_rows)

        # S5: HistGradientBoostingRegressor (sklearn GBT substitute for CatBoost)
        def s5_fn(tr, te):
            est, bp = nested_tune_sklearn(
                tr, target_col, "morph4_wind_solar", is_day,
                lambda p: HistGradientBoostingRegressor(
                    max_iter=80, max_depth=p["max_depth"], learning_rate=p["lr"],
                    l2_regularization=p["l2"], min_samples_leaf=50, random_state=42,
                ),
                [
                    {"max_depth": 2, "lr": 0.03, "l2": 10.0},
                    {"max_depth": 2, "lr": 0.05, "l2": 50.0},
                    {"max_depth": 3, "lr": 0.03, "l2": 50.0},
                ],
            )
            return np.clip(est.predict(build_feature_matrix(te, "morph4_wind_solar", is_day)), -3.5, 4.0), f"hgbt={bp}"
        s, f_rows = evaluate_strategy("S5_hist_gbr", df_base, target_col, is_day, s5_fn)
        summaries.append(s); all_folds.extend(f_rows)

        # S6a: Buffer radius 250m (compare against 50m S2a/S1a)
        def s6a_fn(tr, te):
            est, bp = nested_tune_sklearn(
                tr, target_col, "morph4", is_day,
                lambda p: Pipeline([("sc", StandardScaler()), ("reg", Ridge(alpha=p["alpha"]))]),
                [{"alpha": a} for a in [10.0, 50.0, 200.0, 1000.0, 5000.0]],
            )
            return np.clip(est.predict(build_feature_matrix(te, "morph4", is_day)), -3.5, 4.0), f"250m,alpha={bp['alpha']}"
        s, f_rows = evaluate_strategy("S6a_buffer_250m_ridge", df250, target_col, is_day, s6a_fn)
        summaries.append(s); all_folds.extend(f_rows)

        # S6b: Morph + Height
        def s6b_fn(tr, te):
            est, bp = nested_tune_sklearn(
                tr, target_col, "morph_plus_height", is_day,
                lambda p: Pipeline([("sc", StandardScaler()), ("reg", Ridge(alpha=p["alpha"]))]),
                [{"alpha": a} for a in [10.0, 50.0, 200.0, 1000.0, 5000.0]],
            )
            return np.clip(est.predict(build_feature_matrix(te, "morph_plus_height", is_day)), -3.5, 4.0), f"height,alpha={bp['alpha']}"
        s, f_rows = evaluate_strategy("S6b_morph_plus_height", df_base, target_col, is_day, s6b_fn)
        summaries.append(s); all_folds.extend(f_rows)

        # S6c: Morph + Weather/Height Interactions
        def s6c_fn(tr, te):
            est, bp = nested_tune_sklearn(
                tr, target_col, "morph_plus_interactions", is_day,
                lambda p: Pipeline([("sc", StandardScaler()), ("reg", Ridge(alpha=p["alpha"]))]),
                [{"alpha": a} for a in [10.0, 50.0, 200.0, 1000.0, 5000.0]],
            )
            return np.clip(est.predict(build_feature_matrix(te, "morph_plus_interactions", is_day)), -3.5, 4.0), f"inter,alpha={bp['alpha']}"
        s, f_rows = evaluate_strategy("S6c_morph_plus_interactions", df_base, target_col, is_day, s6c_fn)
        summaries.append(s); all_folds.extend(f_rows)

        # S7a: Geographic controls at train only, dropped at test (on full 50m)
        def s7a_fn(tr, te):
            m = fit_constrained_physics_ridge(tr, target_col, is_day, l2_alpha=100.0, use_geo_controls=True)
            return predict_constrained_physics_ridge(m, te, keep_geo_at_test=False), f"geo_train_only,l2=100"
        s, f_rows = evaluate_strategy("S7a_geo_train_only_drop_test", df_base, target_col, is_day, s7a_fn)
        summaries.append(s); all_folds.extend(f_rows)

        # S7b: Geographic controls kept at test (non-transferable HK benchmark)
        def s7b_fn(tr, te):
            est, bp = nested_tune_sklearn(
                tr, target_col, "morph_plus_geo", is_day,
                lambda p: Pipeline([("sc", StandardScaler()), ("reg", Ridge(alpha=p["alpha"]))]),
                [{"alpha": a} for a in [10.0, 50.0, 200.0, 1000.0]],
            )
            return np.clip(est.predict(build_feature_matrix(te, "morph_plus_geo", is_day)), -3.5, 4.0), f"geo_kept,alpha={bp['alpha']}"
        s, f_rows = evaluate_strategy("S7b_geo_kept_hk_only", df_base, target_col, is_day, s7b_fn)
        summaries.append(s); all_folds.extend(f_rows)

        # S8a: Weather filter - Clear-sky dry days evaluated on full
        df_clr = clear_filter(df_base)
        s, f_rows = evaluate_strategy("S8a_train_clearsky_eval_full", df_base, target_col, is_day, s2a_fn, df_train_override=df_clr)
        summaries.append(s); all_folds.extend(f_rows)

        # S8b: Weather filter - Dry & calm (<5 m/s) evaluated on full
        df_dc = dry_calm_filter(df_base)
        s, f_rows = evaluate_strategy("S8b_train_drycalm_eval_full", df_base, target_col, is_day, s2a_fn, df_train_override=df_dc)
        summaries.append(s); all_folds.extend(f_rows)

        # S9: Physically Informed Hybrid (Literature prior + Ridge residual)
        def s9_fn(tr, te):
            prior_tr = literature_prior_predict(tr, is_day)
            prior_te = literature_prior_predict(te, is_day)
            res_tr = tr[target_col].to_numpy(dtype=float) - prior_tr
            tr_copy = tr.copy()
            tr_copy["_res"] = res_tr
            est, bp = nested_tune_sklearn(
                tr_copy, "_res", "morph4", is_day,
                lambda p: Pipeline([("sc", StandardScaler()), ("reg", Ridge(alpha=p["alpha"]))]),
                [{"alpha": a} for a in [50.0, 200.0, 1000.0, 5000.0]],
            )
            pred = prior_te + est.predict(build_feature_matrix(te, "morph4", is_day))
            return np.clip(pred, -3.5, 4.0), f"hybrid_alpha={bp['alpha']}"
        s, f_rows = evaluate_strategy("S9_physics_hybrid_residual", df_base, target_col, is_day, s9_fn)
        summaries.append(s); all_folds.extend(f_rows)

        # S10: Ensemble (50% Constrained Ridge S2d + 50% Unconstrained Ridge S2a)
        def s10_fn(tr, te):
            p1, c1 = s2d_fn(tr, te)
            p2, c2 = s2a_fn(tr, te)
            return np.clip(0.5 * p1 + 0.5 * p2, -3.5, 4.0), f"ens({c2})"
        s, f_rows = evaluate_strategy("S10_ensemble_constrained_unconstrained", df_base, target_col, is_day, s10_fn)
        summaries.append(s); all_folds.extend(f_rows)

    df_sum = pd.DataFrame(summaries)
    df_folds = pd.DataFrame(all_folds)
    df_coefs = pd.DataFrame(coef_rows)

    df_sum.to_csv(REPORTS_DIR / "benchmark_summary.csv", index=False)
    df_folds.to_csv(REPORTS_DIR / "loso_fold_results.csv", index=False)
    df_coefs.to_csv(REPORTS_DIR / "learned_coefficients.csv", index=False)

    print("\n=== BENCHMARK COMPLETE ===")
    print(df_sum[["regime", "strategy", "n_eval_obs", "loso_r2", "loso_mae", "loso_rmse", "loso_urban_r2", "temp_2025_r2", "temp_2025_mae"]].to_string(index=False))


if __name__ == "__main__":
    run_benchmark()
