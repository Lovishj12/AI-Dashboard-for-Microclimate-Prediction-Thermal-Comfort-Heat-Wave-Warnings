"""
V2 Spatial-Generalization Benchmark Suite (Strategies A-E) for Hong Kong Cross-City Transfer Learning.

Evaluates:
  - Baselines: B0_zero_anomaly, S1a_round2_ridge_repro
  - Strategy A: Huber-Loss + Physics-Prior Shrinkage Ridge (S_huber_prior)
  - Strategy B: Station Random-Intercepts / Two-Stage Mixed-Effects (S_mixed_effects)
  - Strategy C: Marine-Station Exclusion (water_fraction_1km <= 0.30) + Offshore-Wind Daytime Filter
                + Water/Elev Training-Only Geographic Control (S_inland_offshore)
  - Strategy D: Expanded 22-Station HKO Pool + Multi-Buffer (50m, 250m, 500m) (S_expanded_multibuffer)
  - Strategy E: Combined Best-of-Breed (S_combined)

Outputs:
  - reports/hk_transfer/benchmark_summary_v2.csv
  - reports/hk_transfer/learned_coefficients_v2.csv
  - reports/hk_transfer/loso_fold_results_v2.csv
"""

import json
import warnings
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

import numpy as np
import pandas as pd
from scipy.optimize import minimize
from sklearn.model_selection import GroupKFold

from src.downscaling_coefficients import LITERATURE_COEFFICIENTS
from src.hk_benchmark_suite import BASE_CENTERS, build_centered_morph, compute_metrics, fit_constrained_physics_ridge, predict_constrained_physics_ridge

warnings.filterwarnings("ignore")

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data"
REPORTS_DIR = ROOT / "reports" / "hk_transfer"
MODELS_DIR = ROOT / "src" / "models"


def load_v2_dataset(buffer_m: int) -> pd.DataFrame:
    anom = pd.read_csv(DATA_DIR / "hk_hko_anomalies_2024_2025_v2.csv")
    morph = pd.read_csv(DATA_DIR / f"hk_stations_morphology_v2_{buffer_m}m.csv")
    syn = pd.read_csv(DATA_DIR / "hk_synoptic_daily.csv")
    return anom.merge(morph, on="station", how="inner").merge(syn, on="date", how="inner")


def _lit_prior_vec(is_daytime: bool) -> np.ndarray:
    c = LITERATURE_COEFFICIENTS
    svf_prior = c["beta_svf"] if is_daytime else -c["beta_svf"]
    return np.array([c["beta_albedo"], c["beta_vegetation"], c["beta_impervious"], svf_prior], dtype=float)


def _predict_urban(params: np.ndarray, X_m: np.ndarray, wind: np.ndarray, solar_scale: np.ndarray, is_daytime: bool) -> np.ndarray:
    b_alb, b_veg, b_imp, b_svf, lam = params[:5]
    wind_att = 1.0 / (1.0 + lam * np.maximum(0.0, wind - 1.0))
    if is_daytime:
        return ((b_alb * solar_scale) * X_m[:, 0] + b_veg * X_m[:, 1] + b_imp * X_m[:, 2] + (b_svf * solar_scale) * X_m[:, 3]) * wind_att
    return (b_alb * X_m[:, 0] + b_veg * X_m[:, 1] + b_imp * X_m[:, 2] + b_svf * X_m[:, 3]) * wind_att


def fit_huber_prior_ridge(
    df_train: pd.DataFrame,
    target_col: str,
    is_daytime: bool,
    delta: float = 1.0,
    alpha: float = 25.0,
) -> Dict[str, Any]:
    """Strategy A: Huber loss + L2 shrinkage toward LITERATURE_COEFFICIENTS."""
    X_m = build_centered_morph(df_train)
    wind = df_train["wind_speed_ms"].to_numpy(dtype=float)
    solar_scale = df_train["solar_scale"].to_numpy(dtype=float) if is_daytime else np.ones(len(df_train))
    y = df_train[target_col].to_numpy(dtype=float)
    prior = _lit_prior_vec(is_daytime)

    def loss(params: np.ndarray) -> float:
        pred = _predict_urban(params, X_m, wind, solar_scale, is_daytime)
        r = pred - y
        abs_r = np.abs(r)
        huber = np.where(abs_r <= delta, 0.5 * r ** 2, delta * (abs_r - 0.5 * delta))
        reg = alpha * np.sum((params[:4] - prior) ** 2) / len(y)
        return float(np.mean(huber) + reg)

    if is_daytime:
        bounds = [(0.05, 15.0), (-15.0, -0.05), (0.05, 15.0), (-10.0, 10.0), (0.02, 0.8)]
    else:
        bounds = [(0.05, 15.0), (-15.0, -0.05), (0.05, 15.0), (-15.0, -0.05), (0.02, 0.8)]
    init = np.append(prior, 0.15)
    res = minimize(loss, init, method="L-BFGS-B", bounds=bounds)
    return {"params": res.x, "is_daytime": is_daytime, "delta": delta, "alpha": alpha}


def predict_urban_model(model: Dict[str, Any], df_test: pd.DataFrame) -> np.ndarray:
    X_m = build_centered_morph(df_test)
    wind = df_test["wind_speed_ms"].to_numpy(dtype=float)
    solar_scale = df_test["solar_scale"].to_numpy(dtype=float) if model["is_daytime"] else np.ones(len(df_test))
    return np.clip(_predict_urban(model["params"], X_m, wind, solar_scale, model["is_daytime"]), -3.5, 4.0)


def fit_mixed_effects_em(
    df_train: pd.DataFrame,
    target_col: str,
    is_daytime: bool,
    l2_alpha: float = 50.0,
    n_iter: int = 6,
    use_huber_prior: bool = False,
    delta: float = 1.0,
) -> Dict[str, Any]:
    """
    Strategy B: Two-Stage Iterative REML / Empirical Bayes Station Random-Intercepts.
    y_{ij} = f(x_i, w_j; beta, lambda) + u_i + eps_{ij}, u_i ~ N(0, sigma_u^2).
    At test time on unseen station, u_new = 0.
    """
    X_m = build_centered_morph(df_train)
    wind = df_train["wind_speed_ms"].to_numpy(dtype=float)
    solar_scale = df_train["solar_scale"].to_numpy(dtype=float) if is_daytime else np.ones(len(df_train))
    y = df_train[target_col].to_numpy(dtype=float)
    stations = df_train["station"].to_numpy()
    uniq_st, inv_idx, counts = np.unique(stations, return_inverse=True, return_counts=True)
    prior = _lit_prior_vec(is_daytime) if use_huber_prior else np.zeros(4, dtype=float)

    if is_daytime:
        bounds = [(0.05, 15.0), (-15.0, -0.05), (0.05, 15.0), (-10.0, 10.0), (0.02, 0.8)]
    else:
        bounds = [(0.05, 15.0), (-15.0, -0.05), (0.05, 15.0), (-15.0, -0.05), (0.02, 0.8)]

    params = np.append(_lit_prior_vec(is_daytime), 0.15)
    u_station = np.zeros(len(uniq_st), dtype=float)

    for _ in range(n_iter):
        y_adj = y - u_station[inv_idx]

        def loss(p: np.ndarray) -> float:
            pred = _predict_urban(p, X_m, wind, solar_scale, is_daytime)
            r = pred - y_adj
            if use_huber_prior:
                ar = np.abs(r)
                data_loss = np.mean(np.where(ar <= delta, 0.5 * r ** 2, delta * (ar - 0.5 * delta)))
            else:
                data_loss = np.mean(r ** 2)
            reg = l2_alpha * np.sum((p[:4] - prior) ** 2) / len(y)
            return float(data_loss + reg)

        params = minimize(loss, params, method="L-BFGS-B", bounds=bounds).x
        raw_res = y - _predict_urban(params, X_m, wind, solar_scale, is_daytime)

        # Variance components (within-station sigma_eps^2, between-station sigma_u^2)
        st_means = np.bincount(inv_idx, weights=raw_res) / counts
        within_res = raw_res - st_means[inv_idx]
        sigma_eps2 = float(np.var(within_res)) + 1e-6
        sigma_u2 = max(0.0, float(np.var(st_means)) - sigma_eps2 / float(np.mean(counts)))
        shrink = (counts * sigma_u2) / (counts * sigma_u2 + sigma_eps2 + 1e-9)
        u_station = shrink * st_means

    return {"params": params, "is_daytime": is_daytime, "sigma_u": float(np.sqrt(max(0.0, sigma_u2)))}


def fit_water_elev_geo_ridge(
    df_train: pd.DataFrame,
    target_col: str,
    is_daytime: bool,
    l2_alpha: float = 25.0,
) -> Dict[str, Any]:
    """Strategy C geo control: train with water_fraction_1km + elev_m, drop at test."""
    X_m = build_centered_morph(df_train)
    wind = df_train["wind_speed_ms"].to_numpy(dtype=float)
    solar_scale = df_train["solar_scale"].to_numpy(dtype=float) if is_daytime else np.ones(len(df_train))
    y = df_train[target_col].to_numpy(dtype=float)
    mean_w = float(df_train["water_fraction_1km"].mean())
    mean_e = float(df_train["elev_m"].mean())
    w_c = df_train["water_fraction_1km"].to_numpy(dtype=float) - mean_w
    e_c = df_train["elev_m"].to_numpy(dtype=float) - mean_e

    def loss(p: np.ndarray) -> float:
        urban = _predict_urban(p[:5], X_m, wind, solar_scale, is_daytime)
        pred = urban + p[5] * w_c + p[6] * e_c
        return float(np.mean((pred - y) ** 2) + l2_alpha * np.sum(p[:4] ** 2) / len(y))

    if is_daytime:
        bounds = [(0.05, 15.0), (-15.0, -0.05), (0.05, 15.0), (-10.0, 10.0), (0.02, 0.8), (-5.0, 5.0), (-0.1, 0.1)]
        init = [1.0, -1.0, 1.0, 0.5, 0.15, -0.5, -0.01]
    else:
        bounds = [(0.05, 15.0), (-15.0, -0.05), (0.05, 15.0), (-15.0, -0.05), (0.02, 0.8), (-5.0, 5.0), (-0.1, 0.1)]
        init = [2.0, -1.5, 1.5, -1.5, 0.15, 0.5, -0.01]
    res = minimize(loss, np.array(init, dtype=float), method="L-BFGS-B", bounds=bounds)
    return {"params": res.x[:5], "g_water": float(res.x[5]), "g_elev": float(res.x[6]), "mean_w": mean_w, "mean_e": mean_e, "is_daytime": is_daytime}


def evaluate_v2(
    name: str,
    buffer_m: int,
    df_eval: pd.DataFrame,
    target_col: str,
    is_daytime: bool,
    fit_predict_fn: Callable[[pd.DataFrame, pd.DataFrame], Tuple[np.ndarray, Optional[np.ndarray]]],
) -> Tuple[Dict[str, Any], List[Dict[str, Any]], Dict[str, Any]]:
    stations = sorted(df_eval["station"].unique())
    all_true, all_pred = [], []
    fold_rows = []
    params_list = []

    for st in stations:
        df_tr = df_eval[df_eval["station"] != st]
        df_te = df_eval[df_eval["station"] == st]
        preds, p_vec = fit_predict_fn(df_tr, df_te)
        y_te = df_te[target_col].to_numpy(dtype=float)
        m = compute_metrics(y_te, preds)
        m.update({"model": name, "regime": "daytime" if is_daytime else "nighttime", "buffer_m": buffer_m, "station": st, "zone": str(df_te["zone"].iloc[0])})
        fold_rows.append(m)
        all_true.append(y_te)
        all_pred.append(preds)
        if p_vec is not None:
            params_list.append(p_vec)

    y_all = np.concatenate(all_true)
    p_all = np.concatenate(all_pred)
    agg = compute_metrics(y_all, p_all)
    n_obs = len(y_all)
    p_dim = 4
    adj_r2 = float(1.0 - (1.0 - agg["r2"]) * (n_obs - 1) / max(1, n_obs - p_dim - 1))

    ordered = pd.concat([df_eval[df_eval["station"] == st] for st in stations], ignore_index=True)
    urban_mask = ordered["zone"].isin(["urban", "suburban"]).to_numpy()
    urban_r2 = compute_metrics(y_all[urban_mask], p_all[urban_mask])["r2"] if urban_mask.any() else np.nan

    # Temporal 2024 -> 2025
    tr_temp = df_eval[df_eval["date"] < "2025-01-01"]
    te_temp = df_eval[df_eval["date"] >= "2025-01-01"]
    temp_preds, full_p = fit_predict_fn(tr_temp, te_temp)
    temp_r2 = compute_metrics(te_temp[target_col].to_numpy(dtype=float), temp_preds)["r2"]

    # Full-data fit for coefficient inspection
    _, full_fit_p = fit_predict_fn(df_eval, df_eval.iloc[:1])
    if full_fit_p is not None and len(full_fit_p) >= 5:
        b_alb, b_veg, b_imp, b_svf, lam_w = [float(x) for x in full_fit_p[:5]]
        sign_valid = bool(b_alb > 0.0 and b_veg < 0.0 and b_imp > 0.0)
    else:
        b_alb = b_veg = b_imp = b_svf = lam_w = 0.0
        sign_valid = False

    summary = {
        "Model": name,
        "Regime": "daytime" if is_daytime else "nighttime",
        "Buffer": f"{buffer_m}m",
        "N_stations": len(stations),
        "N_days": n_obs,
        "LOSO_R2": round(agg["r2"], 4),
        "LOSO_Adj_R2": round(adj_r2, 4),
        "LOSO_MAE": round(agg["mae"], 4),
        "LOSO_RMSE": round(agg["rmse"], 4),
        "LOSO_MBE": round(agg["mbe"], 4),
        "LOSO_Pearson_r": round(agg["pearson_r"], 4),
        "Temporal_R2": round(temp_r2, 4),
        "Urban_Partial_R2": round(float(urban_r2), 4),
        "Sign_Valid": sign_valid,
    }
    coef_row = {
        "Model": name,
        "Regime": "daytime" if is_daytime else "nighttime",
        "Buffer": f"{buffer_m}m",
        "beta_albedo": round(b_alb, 4),
        "beta_vegetation": round(b_veg, 4),
        "beta_impervious": round(b_imp, 4),
        "beta_svf": round(b_svf, 4),
        "wind_decay_rate": round(lam_w, 4),
        "Sign_Valid": sign_valid,
    }
    return summary, fold_rows, coef_row


def run_v2_benchmark() -> None:
    REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    df50 = load_v2_dataset(50)
    df250 = load_v2_dataset(250)
    df500 = load_v2_dataset(500)

    summaries: List[Dict[str, Any]] = []
    all_folds: List[Dict[str, Any]] = []
    coefs: List[Dict[str, Any]] = []

    for regime in ["daytime", "nighttime"]:
        is_day = regime == "daytime"
        tcol = "dt_day" if is_day else "dt_night"
        print(f"\n=== V2 BENCHMARK: {regime.upper()} ===")

        # 1. Baseline B0_zero_anomaly (22 stations, 50m)
        s, f, c = evaluate_v2("B0_zero_anomaly", 50, df50, tcol, is_day, lambda tr, te: (np.zeros(len(te)), None))
        summaries.append(s); all_folds.extend(f); coefs.append(c)

        # 2. Baseline S1a_round2_ridge_repro (22 stations, 50m)
        def s1a_fn(tr, te):
            m = fit_constrained_physics_ridge(tr, tcol, is_day, l2_alpha=10.0, use_geo_controls=False)
            return predict_constrained_physics_ridge(m, te), m["params"]
        s, f, c = evaluate_v2("S1a_round2_ridge_repro", 50, df50, tcol, is_day, s1a_fn)
        summaries.append(s); all_folds.extend(f); coefs.append(c)

        # 3. Strategy A: Huber + Physics-Prior Shrinkage (50m & 250m)
        for buf, df_b in [(50, df50), (250, df250)]:
            def strat_a_fn(tr, te):
                gkf = GroupKFold(n_splits=min(5, tr["station"].nunique()))
                groups = tr["station"].to_numpy()
                best_rmse, best_cfg = float("inf"), (1.0, 25.0)
                for dlt in [0.5, 1.0, 1.5]:
                    for alp in [10.0, 50.0, 200.0]:
                        cv_p = np.zeros(len(tr))
                        for ti, vi in gkf.split(tr, tr[tcol], groups):
                            m_in = fit_huber_prior_ridge(tr.iloc[ti], tcol, is_day, delta=dlt, alpha=alp)
                            cv_p[vi] = predict_urban_model(m_in, tr.iloc[vi])
                        rmse = float(np.sqrt(np.mean((tr[tcol].to_numpy() - cv_p) ** 2)))
                        if rmse < best_rmse:
                            best_rmse, best_cfg = rmse, (dlt, alp)
                m_fin = fit_huber_prior_ridge(tr, tcol, is_day, delta=best_cfg[0], alpha=best_cfg[1])
                return predict_urban_model(m_fin, te), m_fin["params"]
            s, f, c = evaluate_v2("S_A_huber_prior", buf, df_b, tcol, is_day, strat_a_fn)
            summaries.append(s); all_folds.extend(f); coefs.append(c)

        # 4. Strategy B: Mixed-Effects Random-Intercepts (50m & 250m)
        for buf, df_b in [(50, df50), (250, df250)]:
            def strat_b_fn(tr, te):
                m_fin = fit_mixed_effects_em(tr, tcol, is_day, l2_alpha=50.0, n_iter=6, use_huber_prior=False)
                return predict_urban_model(m_fin, te), m_fin["params"]
            s, f, c = evaluate_v2("S_B_mixed_effects", buf, df_b, tcol, is_day, strat_b_fn)
            summaries.append(s); all_folds.extend(f); coefs.append(c)

        # 5. Strategy C1: Marine-Station Exclusion (water_fraction_1km <= 0.30, 17 inland stations, 50m & 250m)
        for buf, df_b in [(50, df50), (250, df250)]:
            df_inland = df_b[df_b["water_fraction_1km"] <= 0.30].copy()
            def strat_c1_fn(tr, te):
                m = fit_constrained_physics_ridge(tr, tcol, is_day, l2_alpha=25.0, use_geo_controls=False)
                return predict_constrained_physics_ridge(m, te), m["params"]
            s, f, c = evaluate_v2("S_C1_inland_only", buf, df_inland, tcol, is_day, strat_c1_fn)
            summaries.append(s); all_folds.extend(f); coefs.append(c)

        # 6. Strategy C2: Water + Elev Training-Only Geo Control (all 22 stations, 50m & 250m)
        for buf, df_b in [(50, df50), (250, df250)]:
            def strat_c2_fn(tr, te):
                m = fit_water_elev_geo_ridge(tr, tcol, is_day, l2_alpha=25.0)
                return predict_urban_model(m, te), m["params"]
            s, f, c = evaluate_v2("S_C2_water_elev_geo_ctrl", buf, df_b, tcol, is_day, strat_c2_fn)
            summaries.append(s); all_folds.extend(f); coefs.append(c)

        # 7. Strategy C3 (Daytime only): Offshore-Wind (270-360 or 0-45) + Clear/Dry/Calm
        if is_day:
            for label, df_src in [("S_C3_offshore_22stn", df250), ("S_C3_offshore_inland17", df250[df250["water_fraction_1km"] <= 0.30])]:
                wd = df_src["wind_direction_10m_dominant"]
                offshore = df_src[((wd >= 270) | (wd <= 45)) & (df_src["shortwave_radiation_sum"] >= 12.0) & (df_src["wind_speed_ms"] < 5.0) & (df_src["precipitation_sum"] < 1.0)].copy()
                def strat_c3_fn(tr, te):
                    m = fit_huber_prior_ridge(tr, tcol, True, delta=1.0, alpha=50.0)
                    return predict_urban_model(m, te), m["params"]
                s, f, c = evaluate_v2(label, 250, offshore, tcol, True, strat_c3_fn)
                summaries.append(s); all_folds.extend(f); coefs.append(c)

        # 8. Strategy D: Multi-Buffer 500m (22 stations)
        def strat_d_fn(tr, te):
            m = fit_constrained_physics_ridge(tr, tcol, is_day, l2_alpha=25.0, use_geo_controls=False)
            return predict_constrained_physics_ridge(m, te), m["params"]
        s, f, c = evaluate_v2("S_D_multibuffer_500m", 500, df500, tcol, is_day, strat_d_fn)
        summaries.append(s); all_folds.extend(f); coefs.append(c)

        # 9. Strategy E: Combined Best-of-Breed (17 inland stations + 250m buffer + Mixed-Effects Huber Physics-Prior)
        df_e_inland = df250[df250["water_fraction_1km"] <= 0.30].copy()
        def strat_e_fn(tr, te):
            m_fin = fit_mixed_effects_em(tr, tcol, is_day, l2_alpha=50.0, n_iter=6, use_huber_prior=True, delta=1.0)
            return predict_urban_model(m_fin, te), m_fin["params"]
        s, f, c = evaluate_v2("S_E_combined_inland_me_huber", 250, df_e_inland, tcol, is_day, strat_e_fn)
        summaries.append(s); all_folds.extend(f); coefs.append(c)

    df_sum = pd.DataFrame(summaries)
    df_folds = pd.DataFrame(all_folds)
    df_coefs = pd.DataFrame(coefs)

    df_sum.to_csv(REPORTS_DIR / "benchmark_summary_v2.csv", index=False)
    df_folds.to_csv(REPORTS_DIR / "loso_fold_results_v2.csv", index=False)
    df_coefs.to_csv(REPORTS_DIR / "learned_coefficients_v2.csv", index=False)

    print("\n=== V2 BENCHMARK SUMMARY ===")
    print(df_sum.to_string(index=False))
    print("\n=== V2 LEARNED COEFFICIENTS ===")
    print(df_coefs.to_string(index=False))


if __name__ == "__main__":
    run_v2_benchmark()
