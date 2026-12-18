"""
Part 2A: Statistical Investigation of Feature Correlations and Multicollinearity.

Computes Pearson and Spearman correlation matrices and Variance Inflation Factors (VIF)
on:
  1. HKO v2 17-station inland dataset (250m buffer, 12,354 station-days) with targets dt_day & dt_night
  2. IIT Kharagpur 26-building GeoJSON + HVAC inventory (including q_anthro)

Outputs:
  - results/correlation_matrix_hko.png
  - results/correlation_matrix_kgp.png
  - results/correlation_vif_summary.json
"""

import json
from pathlib import Path
import numpy as np
import pandas as pd
import matplotlib.pyplot as plt
import seaborn as sns

from src.hk_benchmark_v2 import load_v2_dataset
from src.campus_ac_inventory import CAMPUS_AC_ENGINE

RESULTS_DIR = Path("results")
RESULTS_DIR.mkdir(parents=True, exist_ok=True)


def compute_vif(df_features: pd.DataFrame) -> dict:
    """Compute Variance Inflation Factor for each column in df_features."""
    X = df_features.dropna().to_numpy(dtype=float)
    cols = list(df_features.columns)
    vifs = {}
    for i, col in enumerate(cols):
        y_i = X[:, i]
        X_other = np.delete(X, i, axis=1)
        X_design = np.column_stack([np.ones(len(y_i)), X_other])
        beta, *_ = np.linalg.lstsq(X_design, y_i, rcond=None)
        y_hat = X_design @ beta
        ss_res = float(np.sum((y_i - y_hat) ** 2))
        ss_tot = float(np.sum((y_i - np.mean(y_i)) ** 2))
        r2 = 1.0 - ss_res / ss_tot if ss_tot > 1e-12 else 0.0
        vif = 1.0 / (1.0 - r2) if r2 < 0.999999 else float("inf")
        vifs[col] = round(float(vif), 3)
    return vifs


def main():
    # 1. HKO v2 Dataset (17 inland stations, 250m buffer)
    df250 = load_v2_dataset(250)
    df_in = df250[df250["water_fraction_1km"] <= 0.30].copy()

    hko_cols = [
        "albedo",
        "vegetation_fraction",
        "impervious_fraction",
        "sky_view_factor",
        "wind_speed_ms",
        "solar_scale",
        "dt_day",
        "dt_night",
    ]
    hko_labels = [
        "Albedo",
        "Veg Frac",
        "Imp Frac",
        "SVF",
        "Wind (m/s)",
        "Solar Scale",
        "ΔT Day",
        "ΔT Night",
    ]

    pearson_hko = df_in[hko_cols].corr(method="pearson")
    spearman_hko = df_in[hko_cols].corr(method="spearman")

    # Station-level morphology VIF (17 unique stations) and full panel VIF
    morph_cols = ["albedo", "vegetation_fraction", "impervious_fraction", "sky_view_factor"]
    stn_df = df_in.groupby("station")[morph_cols].first()
    vif_hko_station_morph = compute_vif(stn_df[morph_cols])
    vif_hko_full_panel = compute_vif(df_in[morph_cols + ["wind_speed_ms", "solar_scale"]])

    # Also check clear-sky calm-wind subset (SW >= 15, wind < 4, rain < 1)
    calm_mask = (
        (df_in["shortwave_radiation_sum"] >= 15.0)
        & (df_in["wind_speed_ms"] < 4.0)
        & (df_in["precipitation_sum"] < 1.0)
    )
    df_calm = df_in[calm_mask]
    pearson_hko_calm = df_calm[hko_cols].corr(method="pearson")
    spearman_hko_calm = df_calm[hko_cols].corr(method="spearman")

    # Plot HKO Pearson & Spearman side by side
    fig, axes = plt.subplots(1, 2, figsize=(15, 6.2), dpi=180)
    sns.heatmap(
        pearson_hko.values,
        annot=True,
        fmt=".2f",
        cmap="RdBu_r",
        vmin=-1,
        vmax=1,
        xticklabels=hko_labels,
        yticklabels=hko_labels,
        ax=axes[0],
        square=True,
        cbar_kws={"shrink": 0.8},
    )
    axes[0].set_title("HKO Inland (17 Stations, N=12,354) — Pearson r", fontsize=11, fontweight="bold")

    sns.heatmap(
        spearman_hko.values,
        annot=True,
        fmt=".2f",
        cmap="RdBu_r",
        vmin=-1,
        vmax=1,
        xticklabels=hko_labels,
        yticklabels=hko_labels,
        ax=axes[1],
        square=True,
        cbar_kws={"shrink": 0.8},
    )
    axes[1].set_title("HKO Inland (17 Stations, N=12,354) — Spearman ρ", fontsize=11, fontweight="bold")
    plt.tight_layout()
    plt.savefig(RESULTS_DIR / "correlation_matrix_hko.png", bbox_inches="tight")
    plt.close()

    # 2. IIT Kharagpur 26-Building Dataset (including HVAC q_anthro)
    with open("data/iit_kgp_campus.geojson", "r", encoding="utf-8") as f:
        kgp_geo = json.load(f)

    kgp_rows = []
    for feat in kgp_geo["features"]:
        p = feat["properties"]
        area_sqm = float(p.get("area_sqm", 5000.0))
        ac_res = CAMPUS_AC_ENGINE.calculate_building_heat_rejection(
            building_id=p["id"],
            operating_scenario="nominal",
            ambient_temperature_c=38.0,
            footprint_area_sqm=area_sqm,
            relative_humidity_pct=55.0,
            solar_radiation_wm2=700.0,
        )
        kgp_rows.append({
            "id": p["id"],
            "albedo": float(p["albedo"]),
            "vegetation_fraction": float(p["vegetation_fraction"]),
            "impervious_fraction": float(p["impervious_fraction"]),
            "sky_view_factor": float(p["sky_view_factor"]),
            "height_m": float(p.get("height_m", 10.0)),
            "area_sqm": area_sqm,
            "q_anthro_wm2": float(ac_res["anthropogenic_flux_wm2"]),
        })
    kgp_df = pd.DataFrame(kgp_rows)
    kgp_cols = ["albedo", "vegetation_fraction", "impervious_fraction", "sky_view_factor", "height_m", "q_anthro_wm2"]
    kgp_labels = ["Albedo", "Veg Frac", "Imp Frac", "SVF", "Height (m)", "HVAC q_anthro"]

    pearson_kgp = kgp_df[kgp_cols].corr(method="pearson")
    spearman_kgp = kgp_df[kgp_cols].corr(method="spearman")
    vif_kgp_morph = compute_vif(kgp_df[morph_cols])
    vif_kgp_all = compute_vif(kgp_df[kgp_cols])

    fig, axes = plt.subplots(1, 2, figsize=(13.5, 5.5), dpi=180)
    sns.heatmap(
        pearson_kgp.values,
        annot=True,
        fmt=".2f",
        cmap="RdBu_r",
        vmin=-1,
        vmax=1,
        xticklabels=kgp_labels,
        yticklabels=kgp_labels,
        ax=axes[0],
        square=True,
        cbar_kws={"shrink": 0.8},
    )
    axes[0].set_title("IIT Kharagpur (26 Precincts) — Pearson r", fontsize=11, fontweight="bold")

    sns.heatmap(
        spearman_kgp.values,
        annot=True,
        fmt=".2f",
        cmap="RdBu_r",
        vmin=-1,
        vmax=1,
        xticklabels=kgp_labels,
        yticklabels=kgp_labels,
        ax=axes[1],
        square=True,
        cbar_kws={"shrink": 0.8},
    )
    axes[1].set_title("IIT Kharagpur (26 Precincts) — Spearman ρ", fontsize=11, fontweight="bold")
    plt.tight_layout()
    plt.savefig(RESULTS_DIR / "correlation_matrix_kgp.png", bbox_inches="tight")
    plt.close()

    summary = {
        "hko_n_obs": len(df_in),
        "hko_n_stations": int(df_in["station"].nunique()),
        "hko_n_calm_obs": len(df_calm),
        "hko_pearson": pearson_hko.round(4).to_dict(),
        "hko_spearman": spearman_hko.round(4).to_dict(),
        "hko_calm_pearson": pearson_hko_calm.round(4).to_dict(),
        "hko_calm_spearman": spearman_hko_calm.round(4).to_dict(),
        "vif_hko_station_morph": vif_hko_station_morph,
        "vif_hko_full_panel": vif_hko_full_panel,
        "kgp_n_buildings": len(kgp_df),
        "kgp_pearson": pearson_kgp.round(4).to_dict(),
        "kgp_spearman": spearman_kgp.round(4).to_dict(),
        "vif_kgp_morph": vif_kgp_morph,
        "vif_kgp_all": vif_kgp_all,
    }
    with open(RESULTS_DIR / "correlation_vif_summary.json", "w", encoding="utf-8") as f:
        json.dump(summary, f, indent=2)

    print("VIF (HKO 17-station morphology):", vif_hko_station_morph)
    print("VIF (HKO full panel):", vif_hko_full_panel)
    print("VIF (IIT KGP 26-building morphology):", vif_kgp_morph)
    print("VIF (IIT KGP + height + q_anthro):", vif_kgp_all)
    print("\nHKO Pearson with dt_day & dt_night:")
    print(pearson_hko[["dt_day", "dt_night"]].round(4))
    print("\nHKO Spearman with dt_day & dt_night:")
    print(spearman_hko[["dt_day", "dt_night"]].round(4))
    print("\nHKO Morphology Inter-correlations (Pearson):")
    print(pearson_hko.loc[morph_cols, morph_cols].round(4))
    print("\nIIT KGP Feature Inter-correlations (Pearson):")
    print(pearson_kgp.round(4))


if __name__ == "__main__":
    main()
