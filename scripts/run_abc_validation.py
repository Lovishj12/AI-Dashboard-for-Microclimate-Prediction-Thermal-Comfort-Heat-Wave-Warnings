"""
Section 7: Reorganized Validation of Models A, B, and C with Station-Clustered Uncertainty.

Preserves all historical results in `results/experiment_comparison.*` and outputs
new validation artifacts to:
  - results/abc_validation_summary.json
  - results/abc_validation_table.csv
"""

import json
from pathlib import Path
from typing import Dict, List, Tuple
import numpy as np
import pandas as pd
from scipy import stats

from src.hk_benchmark_v2 import load_v2_dataset, fit_mixed_effects_em, predict_urban_model
from src.hk_benchmark_suite import compute_metrics
from src.interaction_model import fit_model_b, predict_model_b_df
from src.campus_microclimate import CampusMicroclimateEngine

RESULTS_DIR = Path("results")
RESULTS_DIR.mkdir(parents=True, exist_ok=True)


def extended_metrics(y_true: np.ndarray, y_pred: np.ndarray) -> Dict[str, float]:
    """
    Compute full parity & residual metrics.
    MBE convention: mean(y_pred - y_true). Positive MBE = model over-predicts (warmer than observed).
    """
    m = compute_metrics(y_true, y_pred)
    obs_std = float(np.std(y_true))
    pred_std = float(np.std(y_pred))
    slope = float(np.polyfit(y_true, y_pred, 1)[0]) if obs_std > 1e-9 else 0.0
    return {
        "n_obs": m["n_obs"],
        "r2": round(m["r2"], 4),
        "mae_c": round(m["mae"], 4),
        "rmse_c": round(m["rmse"], 4),
        "mbe_c": round(m["mbe"], 4),
        "obs_std_c": round(obs_std, 4),
        "pred_std_c": round(pred_std, 4),
        "parity_slope": round(slope, 4),
        "pearson_r": round(m["pearson_r"], 4),
    }


def station_clustered_significance(
    stations_arr: np.ndarray,
    y_true: np.ndarray,
    pred_a: np.ndarray,
    pred_b: np.ndarray,
    n_boot: int = 2000,
    seed: int = 42,
) -> Dict[str, float]:
    """
    Cluster-level paired test across unique stations (N=17) + station-block bootstrap
    for ΔMAE = MAE_A - MAE_B (positive = Model B has lower error than Model A).
    Avoids naive row-wise testing on temporally correlated station-days.
    """
    uniq_st = sorted(np.unique(stations_arr))
    ae_a = np.abs(y_true - pred_a)
    ae_b = np.abs(y_true - pred_b)

    st_mae_a = np.array([np.mean(ae_a[stations_arr == s]) for s in uniq_st])
    st_mae_b = np.array([np.mean(ae_b[stations_arr == s]) for s in uniq_st])
    diff = st_mae_a - st_mae_b  # > 0 means B improved over A

    _, p_wilcoxon = stats.wilcoxon(diff) if np.any(diff != 0) else (0.0, 1.0)
    rng = np.random.default_rng(seed)
    boot_means = []
    n_st = len(uniq_st)
    for _ in range(n_boot):
        idx = rng.integers(0, n_st, size=n_st)
        boot_means.append(float(np.mean(diff[idx])))
    ci_low, ci_high = np.percentile(boot_means, [2.5, 97.5])

    return {
        "n_clusters_stations": n_st,
        "mean_station_delta_mae_A_minus_B": round(float(np.mean(diff)), 4),
        "block_bootstrap_95ci": [round(float(ci_low), 4), round(float(ci_high), 4)],
        "station_wilcoxon_p": round(float(p_wilcoxon), 4),
        "significant_at_0_05": bool(p_wilcoxon < 0.05),
    }


def main():
    df250 = load_v2_dataset(250)
    df_in = df250[df250["water_fraction_1km"] <= 0.30].copy()
    stations = sorted(df_in["station"].unique())

    rows: List[Dict] = []
    clustered_tests: Dict[str, Dict] = {}

    for regime, tcol, is_day in [("daytime", "dt_day", True), ("nighttime", "dt_night", False)]:
        # Spatial LOSO CV (17 stations)
        y_loso, st_loso, pa_loso, pb_loso = [], [], [], []
        for st in stations:
            tr = df_in[df_in["station"] != st]
            te = df_in[df_in["station"] == st]
            ma = fit_mixed_effects_em(tr, tcol, is_day, l2_alpha=50.0, n_iter=6, use_huber_prior=True, delta=1.0)
            mb = fit_model_b(tr, tcol, is_day)
            pa_loso.append(predict_urban_model(ma, te))
            pb_loso.append(predict_model_b_df(mb, te))
            y_loso.append(te[tcol].to_numpy(dtype=float))
            st_loso.append(te["station"].to_numpy())

        y_l = np.concatenate(y_loso)
        st_l = np.concatenate(st_loso)
        pa_l = np.concatenate(pa_loso)
        pb_l = np.concatenate(pb_loso)

        clustered_tests[f"{regime}_spatial_loso"] = station_clustered_significance(st_l, y_l, pa_l, pb_l)
        for model_id, pred in [("A", pa_l), ("B", pb_l)]:
            m = extended_metrics(y_l, pred)
            m.update({"Model": model_id, "Regime": regime, "Split": "spatial_loso"})
            rows.append(m)

        # Temporal Holdout (2024 Train -> 2025 Validation)
        tr_t = df_in[df_in["date"] < "2025-01-01"]
        te_t = df_in[df_in["date"] >= "2025-01-01"]
        ma_t = fit_mixed_effects_em(tr_t, tcol, is_day, l2_alpha=50.0, n_iter=6, use_huber_prior=True, delta=1.0)
        mb_t = fit_model_b(tr_t, tcol, is_day)
        pa_t = predict_urban_model(ma_t, te_t)
        pb_t = predict_model_b_df(mb_t, te_t)
        y_t = te_t[tcol].to_numpy(dtype=float)
        st_t = te_t["station"].to_numpy()

        clustered_tests[f"{regime}_temporal_2025"] = station_clustered_significance(st_t, y_t, pa_t, pb_t)
        for model_id, pred in [("A", pa_t), ("B", pb_t)]:
            m = extended_metrics(y_t, pred)
            m.update({"Model": model_id, "Regime": regime, "Split": "temporal_2025"})
            rows.append(m)

    # Model C simulation diagnostics on IIT Kharagpur (26 precincts)
    engine = CampusMicroclimateEngine()
    sim_a = engine.evaluate_all_buildings(39.0, 55.0, 1.5, 750.0, mode="ai", model_variant="A", regional_wind_direction_deg=180.0)
    sim_c = engine.evaluate_all_buildings(39.0, 55.0, 1.5, 750.0, mode="ai", model_variant="C", regional_wind_direction_deg=180.0)
    adv_vals = [b["microclimate"]["advected_hvac_delta_c"] for b in sim_c["buildings"]]
    top_c = sorted(
        [(b["id"], b["microclimate"]["advected_hvac_delta_c"]) for b in sim_c["buildings"]],
        key=lambda x: x[1],
        reverse=True,
    )[:5]

    df_out = pd.DataFrame(rows)[
        ["Model", "Regime", "Split", "n_obs", "r2", "mae_c", "rmse_c", "mbe_c", "obs_std_c", "pred_std_c", "parity_slope", "pearson_r"]
    ]
    df_out.to_csv(RESULTS_DIR / "abc_validation_table.csv", index=False)

    summary = {
        "mbe_convention": "mean(predicted - observed); negative = under-prediction",
        "hko_empirical_table": rows,
        "station_clustered_significance_A_vs_B": clustered_tests,
        "model_c_kgp_simulation": {
            "note": "Simulation-only (T=39C, RH=55%, Wind=1.5m/s from 180S, Solar=750W/m2); no HKO or KGP ground-truth HVAC validation.",
            "mean_advected_delta_c": round(float(np.mean(adv_vals)), 4),
            "max_advected_delta_c": round(float(np.max(adv_vals)), 4),
            "top_5_receivers": top_c,
            "campus_mean_delta_A": sim_a["campus_summary"]["mean_temperature_delta_c"],
            "campus_mean_delta_C": sim_c["campus_summary"]["mean_temperature_delta_c"],
        },
    }
    with open(RESULTS_DIR / "abc_validation_summary.json", "w", encoding="utf-8") as f:
        json.dump(summary, f, indent=2)

    print(df_out.to_string(index=False))
    print("\n=== STATION-CLUSTERED SIGNIFICANCE (A vs B) ===")
    print(json.dumps(clustered_tests, indent=2))
    print("\n=== MODEL C SIMULATION (CORRECTED GAUSSIAN PLUME) ===")
    print(json.dumps(summary["model_c_kgp_simulation"], indent=2))


if __name__ == "__main__":
    main()
