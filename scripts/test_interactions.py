"""
Part 2B: Controlled Ablation of Physically Meaningful Interaction Features
on HKO v2 17-Station Inland Dataset (250m buffer).

Tests each candidate interaction individually and in combinations using the exact
same Mixed-Effects Huber Physics-Prior Ridge framework (S_E_combined_inland_me_huber)
with train-only centering/scaling and L2 regularization on interaction weights.
"""

import json
from pathlib import Path
from typing import Dict, List, Tuple
import numpy as np
import pandas as pd
from scipy.optimize import minimize

from src.hk_benchmark_v2 import load_v2_dataset, _lit_prior_vec
from src.hk_benchmark_suite import build_centered_morph, compute_metrics

RESULTS_DIR = Path("results")
RESULTS_DIR.mkdir(parents=True, exist_ok=True)

INTERACTION_NAMES = [
    "alb_x_svf",
    "veg_x_svf",
    "imp_x_svf",
    "alb_x_veg",
    "wind_x_svf",
]


def build_interaction_matrix(df: pd.DataFrame, active_interactions: List[str]) -> np.ndarray:
    """
    Construct centered physical interaction features without data leakage.
    All base morphology terms use fixed physical reference centers:
      x_alb = 0.30 - albedo
      x_veg = vegetation_fraction - 0.25
      x_imp = impervious_fraction - 0.50
      x_svf = sky_view_factor - 0.70
      x_wind = wind_speed_ms - 2.0 (centered around 2 m/s reference)
    """
    if not active_interactions:
        return np.zeros((len(df), 0), dtype=float)
    X_m = build_centered_morph(df)
    x_alb, x_veg, x_imp, x_svf = X_m[:, 0], X_m[:, 1], X_m[:, 2], X_m[:, 3]
    x_wind = df["wind_speed_ms"].to_numpy(dtype=float) - 2.0

    cols = []
    for name in active_interactions:
        if name == "alb_x_svf":
            cols.append(x_alb * x_svf)
        elif name == "veg_x_svf":
            cols.append(x_veg * x_svf)
        elif name == "imp_x_svf":
            cols.append(x_imp * x_svf)
        elif name == "alb_x_veg":
            cols.append(x_alb * x_veg)
        elif name == "wind_x_svf":
            cols.append(x_wind * x_svf)
        else:
            raise ValueError(f"Unknown interaction: {name}")
    return np.column_stack(cols)


def fit_me_huber_with_interactions(
    df_train: pd.DataFrame,
    target_col: str,
    is_daytime: bool,
    active_interactions: List[str],
    l2_alpha: float = 50.0,
    l2_inter: float = 100.0,
    n_iter: int = 6,
    delta: float = 1.0,
) -> Dict:
    X_m = build_centered_morph(df_train)
    X_int_raw = build_interaction_matrix(df_train, active_interactions)
    k_int = X_int_raw.shape[1]

    # Train-only standardization of interaction terms for numerical stability & fair L2 penalty
    if k_int > 0:
        int_mean = np.mean(X_int_raw, axis=0)
        int_std = np.where(np.std(X_int_raw, axis=0) > 1e-6, np.std(X_int_raw, axis=0), 1.0)
        X_int = (X_int_raw - int_mean) / int_std
    else:
        int_mean = np.zeros(0)
        int_std = np.ones(0)
        X_int = X_int_raw

    wind = df_train["wind_speed_ms"].to_numpy(dtype=float)
    solar_scale = df_train["solar_scale"].to_numpy(dtype=float) if is_daytime else np.ones(len(df_train))
    y = df_train[target_col].to_numpy(dtype=float)
    stations = df_train["station"].to_numpy()
    _, inv_idx, counts = np.unique(stations, return_inverse=True, return_counts=True)
    prior = _lit_prior_vec(is_daytime)

    def predict_raw(p: np.ndarray, Xm: np.ndarray, Xi: np.ndarray, w: np.ndarray, s: np.ndarray) -> np.ndarray:
        b_alb, b_veg, b_imp, b_svf, lam = p[:5]
        wind_att = 1.0 / (1.0 + lam * np.maximum(0.0, w - 1.0))
        if is_daytime:
            base = (b_alb * s) * Xm[:, 0] + b_veg * Xm[:, 1] + b_imp * Xm[:, 2] + (b_svf * s) * Xm[:, 3]
        else:
            base = b_alb * Xm[:, 0] + b_veg * Xm[:, 1] + b_imp * Xm[:, 2] + b_svf * Xm[:, 3]
        if k_int > 0:
            base = base + Xi @ p[5 : 5 + k_int]
        return base * wind_att

    if is_daytime:
        bounds = [(0.05, 15.0), (-15.0, -0.05), (0.05, 15.0), (-10.0, 10.0), (0.02, 0.8)]
    else:
        bounds = [(0.05, 15.0), (-15.0, -0.05), (0.05, 15.0), (-15.0, -0.05), (0.02, 0.8)]
    bounds += [(-5.0, 5.0)] * k_int

    params = np.concatenate([prior, [0.15], np.zeros(k_int)])
    u_station = np.zeros(len(counts), dtype=float)

    for _ in range(n_iter):
        y_adj = y - u_station[inv_idx]

        def loss(p: np.ndarray) -> float:
            pred = predict_raw(p, X_m, X_int, wind, solar_scale)
            r = pred - y_adj
            ar = np.abs(r)
            data_loss = np.mean(np.where(ar <= delta, 0.5 * r ** 2, delta * (ar - 0.5 * delta)))
            reg_base = l2_alpha * np.sum((p[:4] - prior) ** 2) / len(y)
            reg_int = l2_inter * np.sum(p[5:] ** 2) / len(y) if k_int > 0 else 0.0
            return float(data_loss + reg_base + reg_int)

        params = minimize(loss, params, method="L-BFGS-B", bounds=bounds).x
        raw_res = y - predict_raw(params, X_m, X_int, wind, solar_scale)
        st_means = np.bincount(inv_idx, weights=raw_res) / counts
        within_res = raw_res - st_means[inv_idx]
        sigma_eps2 = float(np.var(within_res)) + 1e-6
        sigma_u2 = max(0.0, float(np.var(st_means)) - sigma_eps2 / float(np.mean(counts)))
        shrink = (counts * sigma_u2) / (counts * sigma_u2 + sigma_eps2 + 1e-9)
        u_station = shrink * st_means

    return {
        "params": params,
        "is_daytime": is_daytime,
        "active_interactions": active_interactions,
        "int_mean": int_mean,
        "int_std": int_std,
    }


def predict_me_huber_with_interactions(model: Dict, df_test: pd.DataFrame) -> np.ndarray:
    X_m = build_centered_morph(df_test)
    active = model["active_interactions"]
    X_int_raw = build_interaction_matrix(df_test, active)
    p = model["params"]
    b_alb, b_veg, b_imp, b_svf, lam = p[:5]
    wind = df_test["wind_speed_ms"].to_numpy(dtype=float)
    wind_att = 1.0 / (1.0 + lam * np.maximum(0.0, wind - 1.0))
    if model["is_daytime"]:
        s = df_test["solar_scale"].to_numpy(dtype=float)
        base = (b_alb * s) * X_m[:, 0] + b_veg * X_m[:, 1] + b_imp * X_m[:, 2] + (b_svf * s) * X_m[:, 3]
    else:
        base = b_alb * X_m[:, 0] + b_veg * X_m[:, 1] + b_imp * X_m[:, 2] + b_svf * X_m[:, 3]
    if active:
        X_int = (X_int_raw - model["int_mean"]) / model["int_std"]
        base = base + X_int @ p[5:]
    return np.clip(base * wind_att, -3.5, 4.0)


def eval_config(df_in: pd.DataFrame, target_col: str, is_daytime: bool, active: List[str], l2_inter: float = 100.0) -> Dict:
    stations = sorted(df_in["station"].unique())
    y_all, p_all, fold_inter_coefs = [], [], []
    for st in stations:
        tr = df_in[df_in["station"] != st]
        te = df_in[df_in["station"] == st]
        m = fit_me_huber_with_interactions(tr, target_col, is_daytime, active, l2_inter=l2_inter)
        p = predict_me_huber_with_interactions(m, te)
        y_all.append(te[target_col].to_numpy(dtype=float))
        p_all.append(p)
        if active:
            fold_inter_coefs.append(m["params"][5:])
    loso_m = compute_metrics(np.concatenate(y_all), np.concatenate(p_all))

    tr_t = df_in[df_in["date"] < "2025-01-01"]
    te_t = df_in[df_in["date"] >= "2025-01-01"]
    m_t = fit_me_huber_with_interactions(tr_t, target_col, is_daytime, active, l2_inter=l2_inter)
    p_t = predict_me_huber_with_interactions(m_t, te_t)
    temp_m = compute_metrics(te_t[target_col].to_numpy(dtype=float), p_t)

    coef_summary = {}
    if active:
        arr = np.array(fold_inter_coefs)
        for i, name in enumerate(active):
            coef_summary[name] = {
                "mean": round(float(np.mean(arr[:, i])), 4),
                "std": round(float(np.std(arr[:, i])), 4),
            }

    return {
        "interactions": "+".join(active) if active else "none (baseline)",
        "loso_r2": round(loso_m["r2"], 4),
        "loso_mae": round(loso_m["mae"], 4),
        "loso_rmse": round(loso_m["rmse"], 4),
        "loso_mbe": round(loso_m["mbe"], 4),
        "temp_r2": round(temp_m["r2"], 4),
        "temp_mae": round(temp_m["mae"], 4),
        "temp_rmse": round(temp_m["rmse"], 4),
        "coef_stability": coef_summary,
    }


def main():
    df250 = load_v2_dataset(250)
    df_in = df250[df250["water_fraction_1km"] <= 0.30].copy()

    configs = [
        [],
        ["alb_x_svf"],
        ["veg_x_svf"],
        ["imp_x_svf"],
        ["alb_x_veg"],
        ["wind_x_svf"],
        ["alb_x_svf", "imp_x_svf"],
        ["alb_x_svf", "veg_x_svf", "imp_x_svf"],
        ["alb_x_svf", "veg_x_svf", "imp_x_svf", "alb_x_veg", "wind_x_svf"],
    ]

    all_res = {}
    for regime, tcol, is_day in [("nighttime", "dt_night", False), ("daytime", "dt_day", True)]:
        print(f"\n=== Interaction Ablation: {regime.upper()} ===")
        rows = []
        for cfg in configs:
            res = eval_config(df_in, tcol, is_day, cfg, l2_inter=100.0)
            rows.append(res)
            print(
                f"  {res['interactions']:<45} | LOSO R2={res['loso_r2']:7.4f} MAE={res['loso_mae']:.4f} RMSE={res['loso_rmse']:.4f} "
                f"| Temp R2={res['temp_r2']:7.4f} MAE={res['temp_mae']:.4f}"
            )
            if res["coef_stability"]:
                print(f"    coef stability: {res['coef_stability']}")
        all_res[regime] = rows

    with open(RESULTS_DIR / "interaction_ablation.json", "w", encoding="utf-8") as f:
        json.dump(all_res, f, indent=2)


if __name__ == "__main__":
    main()
