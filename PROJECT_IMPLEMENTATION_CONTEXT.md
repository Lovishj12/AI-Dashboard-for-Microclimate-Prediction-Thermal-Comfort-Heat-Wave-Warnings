# Project Implementation Context & Development History

**Project:** AI-Based Dashboard for Microclimate Prediction and Advanced Warning System for Thermal Comfort / Heat Waves — IIT Kharagpur  
**Purpose of This Document:** Complete, self-contained technical and scientific record of the repository state, all investigations, experiments, model refactorings, bug fixes, and conclusions across both development phases since repository import. Designed as primary context for BTP presentation and final thesis report preparation.

---

## 1. Original Repository Architecture & Baseline Methodology (At Import)

At repository import (`HEAD`), the IIT Kharagpur microclimate platform consisted of:
1. **Geospatial Campus Dataset (`data/iit_kgp_campus.geojson`):** 26 named IIT Kharagpur precincts (`Polygon` / `MultiPolygon` footprints from OSM) enriched offline via `src/fetch_gee_morphology.py` (Google Earth Engine: Sentinel-2 L2A albedo & NDVI vegetation fraction, ESA WorldCover v200 built-up impervious fraction, Google Open Buildings 2.5D height, and 36-ray 100 m Sky View Factor).
2. **Dynamic HVAC Heat Rejection (`src/campus_ac_inventory.py`):** 3-tier inventory (`Documented` e-procurement RAC tenders, `Estimated` ECBC/ASHRAE 90.1 benchmarks, `HMC` non-AC hostel norms) computing First-Law condenser waste heat $Q_{\text{reject}} = Q_{\text{cooling}} + P_{\text{electric}}$ with ambient COP derating above 35 °C and pedestrian-level sensible flux $q_{\text{anthro}} = (Q_{\text{reject}} \cdot f_{\text{sensible}} \cdot f_{\text{height}} \cdot 1000) / A_{\text{footprint}}$.
3. **Cross-City Spatial Transfer (`src/hk_transfer_learning.py`, `src/hk_benchmark_v2.py`, `src/models/hk_transfer_weights.json`):**
   - **Targets:** `dt_day = t_max - t_max_ref` (CLMMAXT) and `dt_night = t_min - t_min_ref` (CLMMINT) across 2024–2025 HKO automatic weather stations.
   - **v2 Dataset:** 22 stations total; 17 inland stations (`water_fraction_1km <= 0.30`, `N = 12,354` station-days: `6,172` in 2024, `6,182` in 2025) at `250 m` GEE buffer.
   - **Features:** Centered morphology `x_albedo = 0.30 - albedo`, `x_veg = vegetation_fraction - 0.25`, `x_imp = impervious_fraction - 0.50`, `x_svf = sky_view_factor - 0.70`, attenuated by wind `1 / (1 + λ_w * max(0, u - 1.0))`, with daytime `solar_scale = clip(solar_wm2 / 500.0, 0.2, 1.5)` applied to `x_albedo` and `x_svf`.
   - **Deployed Weights (`src/models/hk_transfer_weights.json`):**
     - Daytime: `beta_albedo = 0.1`, `beta_vegetation = -0.1`, `beta_impervious = 0.1`, `beta_svf = 0.9095`, `wind_decay_rate = 0.419`.
     - Nighttime (`S_E_combined_inland_me_huber`): `beta_albedo = 3.0984`, `beta_vegetation = -1.7722`, `beta_impervious = 1.7084`, `beta_svf = -0.8594`, `wind_decay_rate = 0.2804`.
4. **Campus Downscaling Engine (`src/campus_microclimate.py`, `src/downscaling_coefficients.py`):**
   - Evaluated each of the 26 buildings **independently** (zero inter-building spatial coupling).
   - Added local HVAC term `delta_anthro = min(0.85, (q_anthro / 150.0) * 0.40)` before wind attenuation, clamped `ΔT` to `[-3.5, +4.0] °C`.
5. **Pre-Existing Test Baseline:** Running `pytest` on the untouched repo yielded **41 passed, 14 failed** (the 14 failures were in legacy tests asserting `24` buildings, `albedo=0.30`, and `len(coords)==5` from before the 26-precinct OSM/GEE upgrade; all core `hk_transfer_learning`, `api_server`, `scientific_engine`, and `warning_engine` tests passed).

---

## 2. Phase 1: Correlation/VIF Audit, Interaction Ablation, Parity Analysis & Initial Spatial Coupling

### 2.1 Statistical & Data Audit (`scripts/analyze_correlations.py`)
- **HKO Inland (17 stations, 250 m buffer, N = 12,354):**
  - `vegetation_fraction` vs `impervious_fraction`: Pearson $r = -0.9043$, Spearman $\rho = -0.8771$ (VIF: `veg = 5.611`, `imp = 6.382`, `albedo = 1.980`, `svf = 2.527`). Strong compositional collinearity requires L2 regularization.
  - Nighttime `dt_night` correlates strongly with morphology (`veg`: $r = -0.4710$, `imp`: $r = +0.4579$, `svf`: $r = -0.3762$, `albedo`: $r = -0.1863$).
  - Daytime `dt_day` correlates weakly (`veg`: $r = +0.0528$, `imp`: $r = -0.0187$, `albedo`: $r = -0.0442$, `svf`: $r = +0.2008$) because Hong Kong daytime `T_max` is dominated by mesoscale sea-breeze advection.
- **IIT Kharagpur Data Audit (`data/iit_kgp_campus.geojson` & `src/fetch_gee_morphology.py`):**
  - **Critical Finding:** `sky_view_factor = 0.98` for **all 26 precincts** (zero variance, `corr = NaN`).
  - **Root Cause:** `height_m` is real (`Google Open Buildings 2.5D`, e.g., Nalanda `23.81 m`, Main Building `17.57 m`), but `compute_sky_view_factor_36ray()` in `src/fetch_gee_morphology.py` only ray-casts within `100 m` against the **other 25 named precincts** (ignoring the 250+ buildings in `iit_kgp_all_buildings.geojson` and tree canopy heights). Because named precincts are mostly >100 m apart, `svf = 1.0` was clamped to `0.98` everywhere.

### 2.2 Interaction Feature Ablation (`scripts/test_interactions.py`)
- Tested `alb_x_svf`, `veg_x_svf`, `imp_x_svf`, `alb_x_veg`, `wind_x_svf` individually and combined on HKO v2 (`S_E_combined_inland_me_huber`, `l2_inter = 100.0`).
- **Daytime:** `alb_x_veg` improved Spatial LOSO $R^2$ (`-0.1048 → -0.0359`, MAE `0.8688 → 0.8380 °C`) and Temporal 2025 $R^2$ (`-0.1300 → -0.0856`, MAE `0.8751 → 0.8572 °C`), though $R^2$ remained negative.
- **Nighttime:** No interaction improved Spatial LOSO $R^2$ (`0.2513` baseline vs `0.2485` `veg_x_svf`, `0.2471` `alb_x_svf`, `0.2318` `imp_x_svf`).
- **Issue Identified in Phase 1 Integration:** Phase 1 initially injected `alb_x_veg` into `campus_microclimate.py` using an approximate hardcoded scaling (`0.25` and `0.004 / 0.025`) on top of Model A's coefficients, and enabled experimental features by default. **This was corrected in Phase 2.**

### 2.3 Parity Plots & Initial Simulation (`scripts/run_parity_and_experiments.py`)
- Generated empirical parity plots (`results/parity_*.png`), residual diagnostics (`results/residuals_diagnostics.png`), and IIT KGP simulation diagnostics (`results/kgp_advection_diagnostics.png`).

---

## 3. Phase 2: Refactoring into Three Scientifically Distinct Models (A, B, C)

To enforce scientific rigor, reproducibility, and strict separation between empirical baselines and experimental extensions, the codebase was refactored into **three distinct, independently selectable models** (`model_variant = "A" | "B" | "C"`):

| Model | Description | Interactions | Spatial HVAC Advection | Status |
|---|---|---|---|---|
| **Model A** | Original additive baseline | Disabled | Disabled | **Primary empirical model (Default)** |
| **Model B** | Joint-fitted additive + interactions | Enabled | Disabled | **Experimental** |
| **Model C** | Additive baseline + Gaussian-plume HVAC advection | Disabled | Enabled | **Experimental (Simulation-only)** |

### 3.1 Model A — Exact Baseline Preservation
- `src/models/hk_transfer_weights.json` and `src/downscaling_coefficients.py` remain **untouched**.
- `compute_building_microclimate_delta(..., model_variant="A")` reproduces the exact pre-refactoring Git `HEAD` additive equations to machine precision, with `interaction_effect = 0.0` and `advected_hvac_effect = 0.0`.
- Verified via regression tests against the exact Git `HEAD` formula (`tests/test_models_abc.py::test_model_a_exact_regression_and_zero_extensions`).

### 3.2 Model B — Strict Training–Inference Consistency (`src/interaction_model.py`)
- **Fixes Applied:** Removed all hardcoded approximate constants (`0.25`, `0.004`, `0.025`).
- **Joint Fitting:** `fit_model_b()` computes interaction `(int_mean, int_std)` **on training data only**, fits additive `(β_albedo, β_veg, β_imp, β_svf, λ_w)` and interaction weights **jointly** via Mixed-Effects Huber + Physics-Prior Ridge, and persists the full artifact to `src/models/model_b_interaction_weights.json` (`version: 1.0.0-model-b`, `status: experimental`).
- **Consistent Inference:** Both batch validation (`predict_model_b_df`) and single-building runtime inference (`predict_model_b_single`) apply the exact stored `int_mean`, `int_std`, and joint weights.
- **Fitted Parameters:**
  - Daytime (`alb_x_veg`): `β = [2.7993, -1.7864, 1.4258, 1.2578]`, `λ_w = 0.3209`, `w_int = [0.5110]`, `int_mean = [0.054785]`, `int_std = [0.039223]`.
  - Nighttime (`veg_x_svf`): `β = [3.0523, -1.8466, 1.6731, -0.8583]`, `λ_w = 0.3566`, `w_int = [-0.1520]`, `int_mean = [0.031829]`, `int_std = [0.100909]`.

### 3.3 Model C — Gaussian-Plume Audit & Corrections (`src/spatial_advection.py`)
An independent physics review identified and corrected two mathematical issues in `src/spatial_advection.py`:
1. **Removed erroneous `0.5` ground-reflection multiplier:** Standard continuous Gaussian plume with ground reflection at $z = 1.5\text{ m}$ is $\frac{Q_{\text{sens}}}{2\pi u_{\text{eff}} \sigma_y \sigma_z} \exp(-y_\perp^2 / 2\sigma_y^2) [\exp(-(z-h_i)^2/2\sigma_z^2) + \exp(-(z+h_i)^2/2\sigma_z^2)]$. Removing `0.5 *` restores exact energy conservation at $z=h_i=0$.
2. **Removed double-penalization of rooftop release height:** `Q_sens` now uses `heat_rejection_kw * sensible_fraction` (no `release_height_factor` multiplier), because elevation attenuation is already physically modeled by $h_i = \text{height\_m} + 1.5\text{ m}$ (vs `3.0 m` wall-mounted) in the vertical Gaussian reflection term.
3. **Obstruction Factor:** Simplified to `1.0 - 0.15 * impervious_fraction` (explicitly documented as a configurable heuristic) so uniform `SVF = 0.98` does not create false precision.
4. **Two-Pass, Order-Independent Execution:** Pass 1 computes HVAC `Q_reject` for all 26 buildings; Pass 2 sums `ΔT(i → j)` for `i != j`, keeping local `anthropogenic_ac_effect` and neighbouring `advected_hvac_effect` strictly separated.
5. **Known Physical Limitations:** Steady-state Gaussian plume assumes uniform wind, neutral-unstable Briggs dispersion, no thermal buoyancy plume rise, no building-wake recirculation or street-canyon channeling, no vegetation barrier drag, and no atmospheric boundary-layer mixing-height lid.

### 3.4 Station-Clustered Validation Results (`scripts/run_abc_validation.py`)
MBE convention: $\text{MBE} = \text{mean}(\hat{y} - y)$ (negative = cooler / under-predicted than observed). Uncertainty was evaluated at the **station cluster level** ($N = 17$ stations) using paired Wilcoxon tests on station-mean MAE and 2,000-sample station-block bootstrap CIs (avoiding inflated significance from row-wise temporally correlated days):

| Model | Regime | Split | N | R² | MAE (°C) | RMSE (°C) | MBE (°C) | Obs Std | Pred Std | Slope | Station-Clustered $p$ (A vs B) |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---|
| **A** | Daytime | Spatial LOSO | 12,354 | `-0.1048` | `0.8688` | `1.1240` | `-0.1887` | `1.0693` | `0.2702` | `-0.0049` | — |
| **B** | Daytime | Spatial LOSO | 12,354 | `-0.0359` | `0.8380` | `1.0883` | `-0.2284` | `1.0693` | `0.1431` | `0.0138` | `p = 0.0797` (NS; 95% CI `[0.0044, 0.0593]`) |
| **A** | Daytime | Temporal 2025 | 6,182 | `-0.1300` | `0.8751` | `1.1437` | `-0.2468` | `1.0759` | `0.2567` | `-0.0102` | — |
| **B** | Daytime | Temporal 2025 | 6,182 | `-0.0856` | `0.8572` | `1.1210` | `-0.2448` | `1.0759` | `0.1895` | `-0.0014` | `p = 0.0232` (Sig.; 95% CI `[0.0061, 0.0298]`) |
| **A** | Nighttime | Spatial LOSO | 12,354 | `0.2513` | `0.7168` | `1.0281` | `-0.1504` | `1.1881` | `0.5063` | `0.2244` | — |
| **B** | Nighttime | Spatial LOSO | 12,354 | `0.2485` | `0.7181` | `1.0300` | `-0.1515` | `1.1881` | `0.5144` | `0.2261` | `p = 0.7119` (NS; 95% CI `[-0.0138, 0.0094]`) |
| **A** | Nighttime | Temporal 2025 | 6,182 | `0.2058` | `0.7708` | `1.1275` | `-0.1533` | `1.2652` | `0.4179` | `0.1648` | — |
| **B** | Nighttime | Temporal 2025 | 6,182 | `0.2089` | `0.7680` | `1.1253` | `-0.1473` | `1.2652` | `0.4196` | `0.1662` | `p = 0.2633` (NS; 95% CI `[-0.0012, 0.0067]`) |
| **C** | Both | HKO / KGP | — | *N/A* | *N/A* | *N/A* | *N/A* | — | — | — | *Unobserved on HKO; KGP sim: mean `+0.0017 °C`, max `+0.0150 °C`* |

---

## 4. API & Backend Integration (`src/api_server.py`)

- `/api/campus/microclimate/current` and `/api/campus/building/{building_id}` accept `model_variant="A" | "B" | "C"` with **`"A"` as the default**. Invalid variants return HTTP `400`.
- Responses expose `model_variant`, `baseline_temperature_delta_c`, `interaction_delta_c`, `advected_hvac_delta_c`, `svf_confidence_note`, `status` (`primary_empirical_baseline` vs `experimental`), and `limitations` while preserving all existing JSON keys for frontend compatibility.

---

## 5. Distinction Between Real Observations, Benchmarks & Simulations

- **Real Empirical Observations:** HKO 2024–2025 `CLMMAXT`/`CLMMINT` (`N = 12,354` inland station-days), GEE Sentinel-2/WorldCover/Open Buildings morphology, and Open-Meteo synoptic weather. Used to train and validate Models A and B.
- **Estimated Engineering Benchmarks:** ECBC / ASHRAE 90.1 HVAC capacities for non-tendered campus buildings (`src/campus_ac_inventory.py`).
- **Unvalidated Physics Simulations:** Model C inter-building HVAC advection across IIT KGP's 26 precincts. Requires physical campus IoT weather sensors (and Landsat 8/9 LST for daytime calibration + 250-building/tree-canopy SVF recomputation) for empirical validation.
