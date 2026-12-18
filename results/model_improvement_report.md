# Microclimate Prediction Model Improvement Report: Feature Interactions, Parity Analysis & Inter-Building Heat Advection

**Project:** AI-Based Dashboard for Microclimate Prediction and Advanced Warning System for Thermal Comfort / Heat Waves — IIT Kharagpur  
**Date:** 2026-12-18  
**Scope:** Empirical evaluation on Hong Kong Observatory (HKO) v2 cross-city transfer dataset (17 inland stations, 250 m GEE buffer, 2024–2025) and physics-based integration across 26 IIT Kharagpur campus precincts.

---

## 1. Existing Architecture & Reproducible Baseline

### 1.1 Data Flow & Modeling Architecture
1. **Target Variables (HKO Cross-City Transfer):**
   - Daytime: `dt_day = t_max - t_max_ref` (daily maximum air temperature anomaly relative to daily cross-station mean).
   - Nighttime: `dt_night = t_min - t_min_ref` (daily minimum air temperature anomaly relative to daily cross-station mean).
2. **Input Features:**
   - Centered GEE surface morphology (`src/hk_benchmark_suite.py`, `src/downscaling_coefficients.py`):
     - `x_albedo = 0.30 - albedo`
     - `x_veg = vegetation_fraction - 0.25`
     - `x_imp = impervious_fraction - 0.50`
     - `x_svf = sky_view_factor - 0.70`
   - Meteorological forcing: `wind_speed_ms` (via aerodynamic attenuation `1 / (1 + λ_w * max(0, u - 1.0))`) and `solar_scale = clip(solar_wm2 / 500.0, 0.2, 1.5)` (applied to `x_albedo` and `x_svf` during daytime when `solar_radiation_wm2 > 50 W/m²`).
3. **Daytime vs. Nighttime Regimes:**
   - Separate parameter vectors `(β_albedo, β_veg, β_imp, β_svf, λ_w)` are loaded from `src/models/hk_transfer_weights.json`.
4. **Validation & Splitting:**
   - **Spatial CV:** Leave-One-Station-Out (LOSO) across 17 inland HKO stations (`water_fraction_1km <= 0.30`, `N = 12,354` station-days total; ~11,627 train / ~727 val per fold).
   - **Temporal Holdout:** 2024 Train (`N = 6,172` station-days) → 2025 Validation (`N = 6,182` station-days).
5. **HVAC Waste Heat & Spatial Independence:**
   - `src/campus_ac_inventory.py` computes `Q_reject = Q_cooling + P_electric` and local pedestrian-level sensible flux `q_anthro` (`W/m²`).
   - Prior to this work, `CampusMicroclimateEngine.evaluate_all_buildings()` evaluated each of the 26 buildings **independently**, with no inter-building wind-driven advection.
6. **Component Classification:**
   - *Empirical / ML-calibrated:* HKO Mixed-Effects Huber Physics-Prior Ridge (`S_E_combined_inland_me_huber`).
   - *Physics-based:* Thermodynamic comfort indices (Stull $T_{wb}$, Rothfusz HI, sWBGT), First-Law HVAC COP derating, and the new Gaussian-plume advection module.
   - *Benchmark / Estimated:* ECBC / ASHRAE 90.1 HVAC capacity estimates for non-tendered campus buildings.

### 1.2 Baseline Performance (`S_E_combined_inland_me_huber`)
| Regime | Evaluation Split | N_train / N_val | R² | MAE (°C) | RMSE (°C) | MBE (°C) | Pearson r |
|---|---|---:|---:|---:|---:|---:|---:|
| **Nighttime** | Spatial LOSO CV (17 stns) | ~11,627 / 12,354 | `0.2513` | `0.7168` | `1.0281` | `-0.1504` | `0.5267` |
| **Nighttime** | Temporal Holdout (2024→2025) | 6,172 / 6,182 | `0.2058` | `0.7708` | `1.1275` | `-0.1533` | `0.4989` |
| **Daytime** | Spatial LOSO CV (17 stns) | ~11,627 / 12,354 | `-0.1048` | `0.8688` | `1.1240` | `-0.1887` | `-0.0195` |
| **Daytime** | Temporal Holdout (2024→2025) | 6,172 / 6,182 | `-0.1300` | `0.8751` | `1.1437` | `-0.2468` | `-0.0429` |

---

## 2. Correlation Matrix, Spearman Analysis & Multicollinearity (VIF)

Generated artifacts: `results/correlation_matrix_hko.png`, `results/correlation_matrix_kgp.png`, `results/correlation_vif_summary.json`.

### 2.1 HKO Inland Dataset (17 Stations, 250 m Buffer, N = 12,354)
- **Feature–Feature Correlations & VIF:**
  - `vegetation_fraction` vs `impervious_fraction`: Pearson $r = -0.9043$, Spearman $\rho = -0.8771$ (**strong compositional collinearity**: vegetated canopy and built-up impervious surface compete for the same 2D planimetric area).
  - `albedo` vs `sky_view_factor`: Pearson $r = +0.6061$ (open-sky stations experience less canyon shortwave trapping and brighter exposed surfaces).
  - `sky_view_factor` vs `impervious_fraction`: $r = -0.4612$; vs `vegetation_fraction`: $r = +0.3669$.
  - **VIF (17-station morphology):** `albedo = 1.98`, `vegetation_fraction = 5.61`, `impervious_fraction = 6.38`, `sky_view_factor = 2.53`. (`wind_speed_ms` and `solar_scale` have VIF = `1.10`). Both `vegetation_fraction` and `impervious_fraction` exceed the standard VIF > 5 threshold, requiring L2 regularization when adding interaction terms.
- **Feature–Target Correlations (Day vs Night):**
  - **Nighttime (`dt_night`):** Strong, physically consistent correlations: `vegetation_fraction` ($r = -0.4710$, $\rho = -0.5012$), `impervious_fraction` ($r = +0.4579$, $\rho = +0.5328$), `sky_view_factor` ($r = -0.3762$, $\rho = -0.3630$), `albedo` ($r = -0.1863$, $\rho = -0.2332$).
  - **Daytime (`dt_day`):** Weak surface correlations (`vegetation_fraction` $r = +0.0528$, `impervious_fraction` $r = -0.0187$, `albedo` $r = -0.0442$, `sky_view_factor` $r = +0.2008$), confirming that daytime `T_max` across Hong Kong is dominated by mesoscale sea-breeze advection rather than local 250 m land cover.

### 2.2 IIT Kharagpur Campus Dataset (26 Precincts)
- **Critical Data Audit Finding:** In `data/iit_kgp_campus.geojson`, `sky_view_factor = 0.98` across **all 26 precincts** (zero spatial variance, `VIF = 1.0`, `corr = NaN`). Consequently, any interaction involving `SVF` collapses to a constant scalar on the current KGP GeoJSON until building-specific ray-cast SVF is recomputed at finer resolution.
- `vegetation_fraction` vs `impervious_fraction`: $r = -0.6723$; `height_m` vs `vegetation_fraction`: $r = -0.5823$; `q_anthro_wm2` is only weakly correlated with morphology (`r = 0.254` with `height_m`), with low VIF (`1.27`).

---

## 3. Interaction Feature Ablation & Selection

All candidate interactions were evaluated using train-only standardization and L2 regularization (`l2_inter = 100.0`) inside the Mixed-Effects Huber Ridge pipeline (`scripts/test_interactions.py`, `results/interaction_ablation.json`).

### 3.1 Key Ablation Findings
- **Daytime (`dt_day`):**
  - `alb_x_veg` (`x_albedo * x_veg`) improved **both** Spatial LOSO R² (`-0.1048 → -0.0359`, MAE `0.8688 → 0.8380 °C`, Wilcoxon $p = 7.98 \times 10^{-51}$) and Temporal 2025 R² (`-0.1300 → -0.0856`, MAE `0.8751 → 0.8572 °C`, $p = 1.27 \times 10^{-80}$), with stable fold coefficients (`0.4873 ± 0.0575`). Physically, surface energy partitioning between latent evapotranspiration (vegetation) and sensible solar reflection (albedo) is non-additive.
- **Nighttime (`dt_night`):**
  - None of the SVF or wind interactions improved Spatial LOSO R² (`0.2513` baseline vs `0.2485` `veg_x_svf`, `0.2471` `alb_x_svf`, `0.2318` `imp_x_svf`).
  - `veg_x_svf` and `alb_x_svf + veg_x_svf + imp_x_svf` nudged Temporal 2025 R² slightly upward (`0.2058 → 0.2089 / 0.2113`), **at the expense of Spatial LOSO R²** (`0.2513 → 0.2485 / 0.2297`). With only 17 static station morphologies and VIF > 5, polynomial interactions overfit station-level quirks in temporal splits.
- **Anthropogenic Heat × SVF (`q_anthro × SVF`):** Cannot be empirically trained or validated on HKO because HKO lacks building-level HVAC heat-rejection observations.

**Selected Configuration:** Enable `alb_x_veg` for **Daytime** (`enable_interactions=True`); retain the parsimonious additive morphology model for **Nighttime**.

---

## 4. Spatial Dispersion Kernel & HVAC Advection Integration

Implemented in `src/spatial_advection.py`:
$$\Delta T(i \to j) = \Delta T_{\text{source}, i} \times K(d_{ij}, u, \theta, h_i, G), \qquad \Delta T_{\text{HVAC, advected}, j} = \sum_{i \ne j} \Delta T(i \to j)$$

- **Source Term ($\Delta T_{\text{source}, i}$):** Derived from `Q_sens,i = Q_reject,i * f_sensible * f_height` (W) via steady-state Gaussian plume energy balance:
  $$\Delta T_{\text{source}, i} = \frac{Q_{\text{sens}, i}}{\rho c_p \cdot 2\pi u_{\text{eff}} \sigma_{y0} \sigma_{z0}}$$
  with $\rho c_p = 1200\text{ J/(m}^3\cdot\text{K)}$, $u_{\text{eff}} = \sqrt{u^2 + 0.5^2}$ (prevents division by zero at $u = 0$), and $\sigma_{y0} = \max(5.0, 0.35\sqrt{A_i})$, giving exact units in K (°C).
- **Dispersion Kernel ($K$):** Uses Briggs (1973) urban dispersion widths ($\sigma_y, \sigma_z$), meteorological wind-direction alignment (`wind_direction_deg + 180°`), smooth exponential upwind suppression ($L_{\text{up}} = 15 / (1 + u)$), vertical ground reflection at $z = 1.5\text{ m}$ for release height $h_i$ (3.0 m wall-mounted vs `height_m + 1.5 m` rooftop), canopy obstruction factor $G(\text{SVF}_j, f_{\text{imp}, j})$, `i != j` exclusion, and `500 m` distance cutoff.
- **No Double-Counting:** Local self-heating (`anthropogenic_ac_effect`) and neighbouring advected plumes (`advected_hvac_effect`) are computed and reported separately.
- **Grid-Based Coupling:** `evaluate_grid_advection()` discretizes the campus into `100 m × 100 m` cells (`25 × 10 = 250` cells) for neighbourhood-level plume propagation.
- **Validation Status:** Explicitly parameterized physics-based module; **not empirically calibrated** against HKO or IIT KGP IoT sensors.

---

## 5. Parity Analysis & Controlled Experimental Comparison (A–D)

Parity plots (`results/parity_nighttime_spatial_loso.png`, `results/parity_nighttime_temporal_2025.png`, `results/parity_daytime_spatial_loso.png`, `results/parity_daytime_temporal_2025.png`), residual diagnostics (`results/residuals_diagnostics.png`), and campus advection diagnostics (`results/kgp_advection_diagnostics.png`) were generated using `scripts/run_parity_and_experiments.py`.

| Exp | Interactions | Spatial Coupling | Regime | Split | N_obs | R² | MAE (°C) | RMSE (°C) | MBE (°C) | Notes |
|---|---|---|---|---|---:|---:|---:|---:|---:|---|
| **A** | No | No | Nighttime | Spatial LOSO | 12,354 | `0.2513` | `0.7168` | `1.0281` | `-0.1504` | HKO Empirical Baseline |
| **B** | Yes (`veg_x_svf`) | No | Nighttime | Spatial LOSO | 12,354 | `0.2485` | `0.7181` | `1.0300` | `-0.1515` | $p=0.474$ (NS; slight spatial drop) |
| **A** | No | No | Nighttime | Temporal 2025 | 6,182 | `0.2058` | `0.7708` | `1.1275` | `-0.1533` | HKO Empirical Baseline |
| **B** | Yes (`veg_x_svf`) | No | Nighttime | Temporal 2025 | 6,182 | `0.2089` | `0.7680` | `1.1253` | `-0.1473` | $p=1.16\times 10^{-30}$ |
| **A** | No | No | Daytime | Spatial LOSO | 12,354 | `-0.1048` | `0.8688` | `1.1240` | `-0.1887` | HKO Empirical Baseline |
| **B** | Yes (`alb_x_veg`) | No | Daytime | Spatial LOSO | 12,354 | `-0.0359` | `0.8380` | `1.0883` | `-0.2284` | $p=7.98\times 10^{-51}$ (Improved) |
| **A** | No | No | Daytime | Temporal 2025 | 6,182 | `-0.1300` | `0.8751` | `1.1437` | `-0.2468` | HKO Empirical Baseline |
| **B** | Yes (`alb_x_veg`) | No | Daytime | Temporal 2025 | 6,182 | `-0.0856` | `0.8572` | `1.1210` | `-0.2448` | $p=1.27\times 10^{-80}$ (Improved) |
| **C** | No | Yes | Both | HKO / KGP | — | *(= A on HKO)* | — | — | — | KGP sim: mean $+0.0016\text{ °C}$, max $+0.0136\text{ °C}$ |
| **D** | Yes | Yes | Both | HKO / KGP | — | *(= B on HKO)* | — | — | — | KGP sim: combines daytime `alb_x_veg` + advection |

---

## 6. Limitations, Files Changed & Tests

### 6.1 Key Limitations & Remaining Campus Work
1. **No IIT Kharagpur Ground-Truth IoT Sensors:** Neither the morphology weights nor the Gaussian-plume advection kernel can be validated against observed campus air temperatures without deploying campus temperature/wind sensors (or Landsat 8/9 LST for daytime skin temperature).
2. **Uniform Campus SVF (`0.98`):** All 26 precincts in `data/iit_kgp_campus.geojson` currently share `sky_view_factor = 0.98`, preventing SVF-based differentiation on campus until canyon-level ray-casting is recomputed.
3. **HVAC Inventory Provenance:** Some buildings rely on ECBC/ASHRAE 90.1 engineering benchmarks rather than metered chiller logs.

### 6.2 Files Added & Modified
- `src/spatial_advection.py` (New): Gaussian-plume inter-building advection & 100 m grid-based neighbourhood coupling.
- `src/campus_microclimate.py` (Modified): Integrated daytime `alb_x_veg` interaction and `compute_inter_building_advection` with `enable_interactions` and `enable_spatial_coupling` toggles; separated local vs advected HVAC components.
- `src/api_server.py` (Modified): Added `enable_spatial_coupling` and `enable_interactions` query parameters to `/api/campus/microclimate/current` and passed live `wind_direction_deg`.
- `scripts/analyze_correlations.py`, `scripts/test_interactions.py`, `scripts/run_parity_and_experiments.py` (New): Reproducible statistical, ablation, parity, and simulation scripts.
- `tests/test_spatial_advection_and_interactions.py` (New): Unit & API integration tests for advection, wind direction, calm-wind stability, grid coupling, and toggles.
- `results/` (New): `baseline_metrics.json`, `correlation_vif_summary.json`, `interaction_ablation.json`, `experiment_comparison.json`, `experiment_comparison.csv`, 7 PNG plots, and this report.

### 6.3 Tests Executed
Ran `python -m pytest tests/test_spatial_advection_and_interactions.py tests/test_hk_transfer_learning.py tests/test_api_server.py tests/test_scientific_engine.py tests/test_warning_engine.py -v`:
- **33 passed, 0 failed** (7 new advection/interaction/API toggle tests + 26 core existing tests).
- *(Note: 14 legacy tests in older test files fail on the untouched repository because they assert `24` buildings and `albedo=0.30` from before the 26-precinct OSM/GEE upgrade.)*
