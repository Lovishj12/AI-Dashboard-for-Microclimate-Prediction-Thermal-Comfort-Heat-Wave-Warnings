"""
Model B: Additive Microclimate Model with Physically Justified Feature Interactions.

Design Guarantees:
1. Strict Training-Inference Consistency:
   - Interaction features are constructed from centered morphology variables using
     fixed physical reference centers (BASE_CENTERS).
   - Feature means and standard deviations are computed on training data ONLY
     and stored in `src/models/model_b_interaction_weights.json`.
   - Additive and interaction coefficients are fitted JOINTLY (never appended
     post-hoc to Model A's coefficients, and never using hardcoded approximate
     scaling constants).
   - Inference applies the exact stored preprocessing parameters and joint weights.
2. Separation from Model A:
   - Never modifies `src/models/hk_transfer_weights.json` or Model A's pipeline.
   - Marked explicitly as an experimental model.
"""

import json
from pathlib import Path
from typing import Any, Dict, List, Optional
import numpy as np
import pandas as pd
from scipy.optimize import minimize

from src.downscaling_coefficients import LITERATURE_COEFFICIENTS

MODEL_B_WEIGHTS_PATH = Path("src/models/model_b_interaction_weights.json")

BASE_CENTERS = {
    "albedo": 0.30,
    "vegetation_fraction": 0.25,
    "impervious_fraction": 0.50,
    "sky_view_factor": 0.70,
}

# Selected candidate interactions per regime from Part 2B ablation:
# - Daytime: alb_x_veg (only interaction improving both Spatial LOSO and Temporal holdout)
# - Nighttime: veg_x_svf (tested as experimental; does not beat Model A on Spatial LOSO)
MODEL_B_INTERACTIONS = {
    "daytime": ["alb_x_veg"],
    "nighttime": ["veg_x_svf"],
}


def build_base_centered_features(df: pd.DataFrame) -> np.ndarray:
    """Construct centered morphology features matching Model A's physical reference centers."""
    x_alb = BASE_CENTERS["albedo"] - df["albedo"].to_numpy(dtype=float)
    x_veg = df["vegetation_fraction"].to_numpy(dtype=float) - BASE_CENTERS["vegetation_fraction"]
    x_imp = df["impervious_fraction"].to_numpy(dtype=float) - BASE_CENTERS["impervious_fraction"]
    x_svf = df["sky_view_factor"].to_numpy(dtype=float) - BASE_CENTERS["sky_view_factor"]
    return np.column_stack([x_alb, x_veg, x_imp, x_svf])


def build_raw_interaction_features(df: pd.DataFrame, interaction_names: List[str]) -> np.ndarray:
    """Construct unstandardized interaction features from centered morphology & wind."""
    if not interaction_names:
        return np.zeros((len(df), 0), dtype=float)
    X_m = build_base_centered_features(df)
    x_alb, x_veg, x_imp, x_svf = X_m[:, 0], X_m[:, 1], X_m[:, 2], X_m[:, 3]
    x_wind = df["wind_speed_ms"].to_numpy(dtype=float) - 2.0

    cols = []
    for name in interaction_names:
        if name == "alb_x_veg":
            cols.append(x_alb * x_veg)
        elif name == "veg_x_svf":
            cols.append(x_veg * x_svf)
        elif name == "alb_x_svf":
            cols.append(x_alb * x_svf)
        elif name == "imp_x_svf":
            cols.append(x_imp * x_svf)
        elif name == "wind_x_svf":
            cols.append(x_wind * x_svf)
        else:
            raise ValueError(f"Unsupported interaction feature: {name}")
    return np.column_stack(cols)


def _lit_prior(is_daytime: bool) -> np.ndarray:
    c = LITERATURE_COEFFICIENTS
    svf_prior = c["beta_svf"] if is_daytime else -c["beta_svf"]
    return np.array([c["beta_albedo"], c["beta_vegetation"], c["beta_impervious"], svf_prior], dtype=float)


def fit_model_b(
    df_train: pd.DataFrame,
    target_col: str,
    is_daytime: bool,
    interaction_names: Optional[List[str]] = None,
    l2_alpha: float = 50.0,
    l2_inter: float = 100.0,
    n_iter: int = 6,
    huber_delta: float = 1.0,
) -> Dict[str, Any]:
    """
    Jointly fit additive morphology weights, wind decay, and standardized interaction
    weights on `df_train` using Mixed-Effects Huber + Physics-Prior Ridge.
    All preprocessing statistics (int_mean, int_std) are computed on `df_train` ONLY.
    """
    if interaction_names is None:
        interaction_names = MODEL_B_INTERACTIONS["daytime" if is_daytime else "nighttime"]

    X_m = build_base_centered_features(df_train)
    X_int_raw = build_raw_interaction_features(df_train, interaction_names)
    k_int = X_int_raw.shape[1]

    if k_int > 0:
        int_mean = np.mean(X_int_raw, axis=0)
        int_std_raw = np.std(X_int_raw, axis=0)
        int_std = np.where(int_std_raw > 1e-9, int_std_raw, 1.0)
        X_int = (X_int_raw - int_mean) / int_std
    else:
        int_mean = np.zeros(0, dtype=float)
        int_std = np.ones(0, dtype=float)
        X_int = X_int_raw

    wind = df_train["wind_speed_ms"].to_numpy(dtype=float)
    solar_scale = df_train["solar_scale"].to_numpy(dtype=float) if is_daytime else np.ones(len(df_train))
    y = df_train[target_col].to_numpy(dtype=float)
    stations = df_train["station"].to_numpy()
    _, inv_idx, counts = np.unique(stations, return_inverse=True, return_counts=True)
    prior = _lit_prior(is_daytime)

    def predict_raw(p: np.ndarray) -> np.ndarray:
        b_alb, b_veg, b_imp, b_svf, lam = p[:5]
        wind_att = 1.0 / (1.0 + lam * np.maximum(0.0, wind - 1.0))
        if is_daytime:
            base = (b_alb * solar_scale) * X_m[:, 0] + b_veg * X_m[:, 1] + b_imp * X_m[:, 2] + (b_svf * solar_scale) * X_m[:, 3]
        else:
            base = b_alb * X_m[:, 0] + b_veg * X_m[:, 1] + b_imp * X_m[:, 2] + b_svf * X_m[:, 3]
        if k_int > 0:
            base = base + X_int @ p[5 : 5 + k_int]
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
            pred = predict_raw(p)
            r = pred - y_adj
            ar = np.abs(r)
            data_loss = np.mean(np.where(ar <= huber_delta, 0.5 * r ** 2, huber_delta * (ar - 0.5 * huber_delta)))
            reg_base = l2_alpha * np.sum((p[:4] - prior) ** 2) / len(y)
            reg_int = l2_inter * np.sum(p[5:] ** 2) / len(y) if k_int > 0 else 0.0
            return float(data_loss + reg_base + reg_int)

        params = minimize(loss, params, method="L-BFGS-B", bounds=bounds).x
        raw_res = y - predict_raw(params)
        st_means = np.bincount(inv_idx, weights=raw_res) / counts
        within_res = raw_res - st_means[inv_idx]
        sigma_eps2 = float(np.var(within_res)) + 1e-6
        sigma_u2 = max(0.0, float(np.var(st_means)) - sigma_eps2 / float(np.mean(counts)))
        shrink = (counts * sigma_u2) / (counts * sigma_u2 + sigma_eps2 + 1e-9)
        u_station = shrink * st_means

    return {
        "is_daytime": bool(is_daytime),
        "interaction_names": list(interaction_names),
        "beta_albedo": float(params[0]),
        "beta_vegetation": float(params[1]),
        "beta_impervious": float(params[2]),
        "beta_svf": float(params[3]),
        "wind_decay_rate": float(params[4]),
        "interaction_weights": [float(x) for x in params[5 : 5 + k_int]],
        "int_mean": [float(x) for x in int_mean],
        "int_std": [float(x) for x in int_std],
        "l2_alpha": l2_alpha,
        "l2_inter": l2_inter,
    }


def predict_model_b_df(model: Dict[str, Any], df_test: pd.DataFrame) -> np.ndarray:
    """Batch inference using the exact fitted parameters and stored normalization."""
    X_m = build_base_centered_features(df_test)
    wind = df_test["wind_speed_ms"].to_numpy(dtype=float)
    lam = float(model["wind_decay_rate"])
    wind_att = 1.0 / (1.0 + lam * np.maximum(0.0, wind - 1.0))

    b_alb = float(model["beta_albedo"])
    b_veg = float(model["beta_vegetation"])
    b_imp = float(model["beta_impervious"])
    b_svf = float(model["beta_svf"])

    if model["is_daytime"]:
        s = df_test["solar_scale"].to_numpy(dtype=float)
        base = (b_alb * s) * X_m[:, 0] + b_veg * X_m[:, 1] + b_imp * X_m[:, 2] + (b_svf * s) * X_m[:, 3]
    else:
        base = b_alb * X_m[:, 0] + b_veg * X_m[:, 1] + b_imp * X_m[:, 2] + b_svf * X_m[:, 3]

    names = model.get("interaction_names", [])
    if names:
        X_int_raw = build_raw_interaction_features(df_test, names)
        mean_arr = np.asarray(model["int_mean"], dtype=float)
        std_arr = np.asarray(model["int_std"], dtype=float)
        w_int = np.asarray(model["interaction_weights"], dtype=float)
        X_int = (X_int_raw - mean_arr) / std_arr
        base = base + X_int @ w_int

    return np.clip(base * wind_att, -3.5, 4.0)


def predict_model_b_single(
    model_weights: Dict[str, Any],
    albedo: float,
    vegetation_fraction: float,
    impervious_fraction: float,
    sky_view_factor: float,
    solar_radiation_wm2: float,
    wind_speed_ms: float,
    anthropogenic_heat_flux_wm2: float = 0.0,
) -> Dict[str, Any]:
    """
    Single-building inference for Model B using the exact fitted parameters and
    stored standardization statistics from `model_b_interaction_weights.json`.
    """
    is_daytime = solar_radiation_wm2 > 50.0
    regime_key = "daytime" if is_daytime else "nighttime"
    m = model_weights[regime_key]

    solar_scale = min(1.5, max(0.2, solar_radiation_wm2 / 500.0)) if is_daytime else 1.0
    wind_att = 1.0 / (1.0 + float(m["wind_decay_rate"]) * max(0.0, wind_speed_ms - 1.0))

    x_alb = BASE_CENTERS["albedo"] - albedo
    x_veg = vegetation_fraction - BASE_CENTERS["vegetation_fraction"]
    x_imp = impervious_fraction - BASE_CENTERS["impervious_fraction"]
    x_svf = sky_view_factor - BASE_CENTERS["sky_view_factor"]

    b_alb = float(m["beta_albedo"]) * solar_scale
    b_veg = float(m["beta_vegetation"])
    b_imp = float(m["beta_impervious"])
    b_svf = float(m["beta_svf"]) * solar_scale

    delta_albedo = x_alb * b_alb
    delta_veg = x_veg * b_veg
    delta_imp = x_imp * b_imp
    delta_svf = x_svf * b_svf
    delta_anthro = min(0.85, (max(0.0, anthropogenic_heat_flux_wm2) / 150.0) * 0.40)

    # Exact interaction term evaluation using stored training mean & std
    df_row = pd.DataFrame([{
        "albedo": albedo,
        "vegetation_fraction": vegetation_fraction,
        "impervious_fraction": impervious_fraction,
        "sky_view_factor": sky_view_factor,
        "wind_speed_ms": wind_speed_ms,
    }])
    names = m.get("interaction_names", [])
    delta_interaction = 0.0
    if names:
        x_int_raw = build_raw_interaction_features(df_row, names)[0]
        mean_arr = np.asarray(m["int_mean"], dtype=float)
        std_arr = np.asarray(m["int_std"], dtype=float)
        w_int = np.asarray(m["interaction_weights"], dtype=float)
        x_int_std = (x_int_raw - mean_arr) / std_arr
        delta_interaction = float(np.dot(x_int_std, w_int))

    raw_delta = (delta_albedo + delta_veg + delta_imp + delta_svf + delta_anthro + delta_interaction) * wind_att
    clamped_delta = max(-3.5, min(4.0, raw_delta))

    return {
        "temperature_delta_c": round(clamped_delta, 2),
        "raw_temperature_delta_c": clamped_delta,
        "relative_humidity_delta_pct": round((-1.4 * clamped_delta) + (vegetation_fraction * 3.5), 1),
        "regime": regime_key,
        "coefficients_applied": {
            "mode": "ai_model_b",
            "mode_label": f"Model B Experimental ({regime_key.title()}, Interactions)",
            "beta_albedo": round(b_alb, 3),
            "beta_vegetation": round(b_veg, 3),
            "beta_impervious": round(b_imp, 3),
            "beta_svf": round(b_svf, 3),
            "beta_anthro": 0.40,
            "interaction_names": names,
            "interaction_weights": m["interaction_weights"],
        },
        "components": {
            "albedo_effect": round(delta_albedo * wind_att, 2),
            "vegetation_effect": round(delta_veg * wind_att, 2),
            "impervious_effect": round(delta_imp * wind_att, 2),
            "svf_effect": round(delta_svf * wind_att, 2),
            "anthropogenic_ac_effect": round(delta_anthro * wind_att, 2),
            "interaction_effect": round(delta_interaction * wind_att, 3),
            "advected_hvac_effect": 0.0,
        },
    }


def load_model_b_weights(path: Path = MODEL_B_WEIGHTS_PATH) -> Optional[Dict[str, Any]]:
    if not path.exists():
        return None
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def train_and_save_model_b(output_path: Path = MODEL_B_WEIGHTS_PATH) -> Dict[str, Any]:
    """Fit Model B on the HKO v2 17-station inland dataset and persist versioned weights."""
    from src.hk_benchmark_v2 import load_v2_dataset
    from src.hk_benchmark_suite import compute_metrics

    df250 = load_v2_dataset(250)
    df_in = df250[df250["water_fraction_1km"] <= 0.30].copy()
    stations = sorted(df_in["station"].unique())

    artifact: Dict[str, Any] = {
        "model_name": "Model B: Experimental Joint-Fitted Interaction Model (HKO Cross-City Transfer)",
        "version": "1.0.0-model-b",
        "status": "experimental",
        "source_stations_count": int(len(stations)),
        "total_station_days": int(len(df_in)),
        "base_centers": BASE_CENTERS,
    }

    for regime, tcol, is_day in [("daytime", "dt_day", True), ("nighttime", "dt_night", False)]:
        # 1. Spatial LOSO CV
        y_loso, p_loso = [], []
        for st in stations:
            tr = df_in[df_in["station"] != st]
            te = df_in[df_in["station"] == st]
            m_cv = fit_model_b(tr, tcol, is_day)
            p_loso.append(predict_model_b_df(m_cv, te))
            y_loso.append(te[tcol].to_numpy(dtype=float))
        loso_m = compute_metrics(np.concatenate(y_loso), np.concatenate(p_loso))

        # 2. Temporal 2024 -> 2025 Holdout
        tr_t = df_in[df_in["date"] < "2025-01-01"]
        te_t = df_in[df_in["date"] >= "2025-01-01"]
        m_temp = fit_model_b(tr_t, tcol, is_day)
        p_temp = predict_model_b_df(m_temp, te_t)
        temp_m = compute_metrics(te_t[tcol].to_numpy(dtype=float), p_temp)

        # 3. Full-dataset joint fit for persisted inference artifact
        m_full = fit_model_b(df_in, tcol, is_day)
        m_full["validation_metrics"] = {
            "spatial_loso": {k: round(float(v), 4) if isinstance(v, float) else v for k, v in loso_m.items()},
            "temporal_2025": {k: round(float(v), 4) if isinstance(v, float) else v for k, v in temp_m.items()},
        }
        artifact[regime] = m_full

    output_path.parent.mkdir(parents=True, exist_ok=True)
    with open(output_path, "w", encoding="utf-8") as f:
        json.dump(artifact, f, indent=2)
    return artifact


if __name__ == "__main__":
    art = train_and_save_model_b()
    print(json.dumps(art, indent=2))
