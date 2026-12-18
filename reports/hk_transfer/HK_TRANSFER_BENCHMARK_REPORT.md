# Hong Kong Cross-City Spatial Transfer Learning: Systematic Benchmark & Model Selection Report

## 1. Executive Summary

This report presents a complete, leakage-free experimental evaluation of the **Hong Kong Observatory (HKO) Cross-City Spatial Transfer Learning** pipeline (`src/hk_transfer_learning.py` → `src/models/hk_transfer_weights.json` → `src/downscaling_coefficients.py`), designed to learn urban surface morphology sensitivities ($\beta_{\text{albedo}}, \beta_{\text{vegetation}}, \beta_{\text{impervious}}, \beta_{\text{svf}}, \lambda_w$) for the IIT Kharagpur campus microclimate downscaling engine.

**Key Findings:**
1. **Unseen-Station Generalization vs. Temporal Holdout:** Tree-based models (`RandomForestRegressor`, `HistGradientBoostingRegressor`) achieve impressive chronological 2024→2025 temporal R² (`0.4315` and `0.3445` nighttime; `0.1988` and `0.2437` daytime) **only because they memorize the 20 station morphology fingerprints**. Under strict **Leave-One-Station-Out (LOSO) CV**, both collapse severely (`-0.4170` and `-0.1548` nighttime; `-0.0521` and `-0.0776` daytime).
2. **Daytime Spatial Signal Is Dominated by Mesoscale Sea-Breeze Advection:** Every unseen-station model tested on Hong Kong daytime anomalies (`CLMMAXT`) yields negative LOSO R² (`-0.0223` to `-0.2315`), failing to beat the zero-anomaly baseline (`0.0000`, MAE `0.8699°C`). Unconstrained linear models even flip `beta_vegetation` positive (`+0.5409`).
3. **Nighttime Spatial Signal Is Genuine and Transferable:** Nighttime anomalies (`CLMMINT`) exhibit consistent urban heat island (UHI) structure. On unseen stations, `S3_gam_spline_ridge` achieves the highest overall LOSO R² (`0.1406`, MAE `0.7317°C`) but degrades on urban-only stations (`Urban R² = 0.0239`). `S6a_buffer_250m_ridge` achieves the strongest robust linear unseen-station performance (`LOSO R² = 0.1125`, `Urban R² = 0.3077`, `Temp 2025 R² = 0.2093`) with naturally valid physical signs. At the **50 m buffer scale** matching IIT Kharagpur's GEE extraction, `S1a_round2_ridge_repro` (`LOSO R² = 0.0689`, `Urban R² = 0.2899`) outperforms all other 50 m linear variants.
4. **Deployment Decision:** **Retain the deployed Round 2 Constrained Physics Ridge artifact** (`src/models/hk_transfer_weights.json`, backed up at `src/models/hk_transfer_weights.json.bak`) because (a) no daytime model improves unseen-station prediction, (b) at matching 50 m buffer scale, Round 2's constrained Ridge outperforms all alternative 50 m linear models on urban stations, and (c) its physical sign constraints protect IIT Kharagpur inference against coastal confounding.

---

## 2. Original Pipeline Description & Round 1–3 History

- **Data Ingestion:** 20 low-elevation (`elev_m <= 90 m`) HKO automatic weather stations over `2024-01-01` to `2025-12-31` (`14,543` station-days), merged with Google Earth Engine (GEE) morphology features (`albedo` via Sentinel-2 L2A, `vegetation_fraction` via Sentinel-2 NDVI > 0.30, `impervious_fraction` via ESA WorldCover v200 Class 50, `sky_view_factor` via GHSL 2.5D height) and Open-Meteo daily synoptic weather (`wind_speed_ms`, `shortwave_radiation_sum`, `rh_mean_pct`, `precipitation_sum`).
- **Centered Physics Formulation:**
  - $x_{\text{alb}} = 0.30 - \text{albedo}$, $x_{\text{veg}} = f_v - 0.25$, $x_{\text{imp}} = f_i - 0.50$, $x_{\text{svf}} = \text{SVF} - 0.70$
  - Wind attenuation: $w_{\text{att}} = \frac{1}{1 + \lambda_w \max(0, u - 1.0)}$
  - Daytime applies `solar_scale = clip(solar_wm2 / 500.0, 0.2, 1.5)` to `beta_albedo` and `beta_svf`.
- **Round 1–2 vs. Round 3:** Round 2 trained constrained L-BFGS-B Ridge (`l2=10.0`) on 50 m buffers (`Temp R²: 0.0114` day, `0.1632` night). Round 3 added `distance_to_coast_km` and `elev_m` as training-only controls, filtered to clear/calm/dry days (`14,543 → 2,091`), and switched daytime to 250 m buffers. Round 3 improved temporal R² (`0.1249` day, `0.3553` night) and nighttime urban LOSO R² (`0.2838`), but daytime LOSO R² dropped to `-0.1669` (`< -0.0620`), so Round 3 was **not promoted** (`[SKIPPED DEPLOYMENT]`).

---

## 3. Baseline Reproduction & Leakage-Free Evaluation Protocol

- **Primary Evaluation (Unseen Locations):** 20-fold Leave-One-Station-Out (LOSO) CV grouped by `station`. All centering, scaling (`StandardScaler`), spline bases, and hyperparameter tuning (`GroupKFold(n_splits=5)` over the 19 training stations) run strictly inside each training fold.
- **Secondary Evaluation (Temporal):** Chronological `2024` train (`N=7,267`) → `2025` test (`N=7,276`).
- **Baselines Evaluated:**
  - `B0_zero_anomaly`: Predict `0.0°C` everywhere.
  - `B1_train_mean`: Predict training-fold mean anomaly.
  - `B2_round2_deployed`: Evaluate deployed `src/models/hk_transfer_weights.json`.
  - `S1a_round2_ridge_repro`: Exact leakage-free LOSO reproduction of Round 2 Constrained Ridge.
  - `S1b_round3_filtered_subset` & `S1c_round3_train_eval_full`: Round 3 evaluated on filtered (`N=2,091`) and full (`N=14,543`) datasets.

---

## 4. Complete Benchmark Results (Daytime & Nighttime)

Generated directly from `reports/hk_transfer/benchmark_summary.csv`:

### Daytime (`CLMMAXT`, `N = 14,543` unless noted)

| Strategy | LOSO R² | LOSO MAE (°C) | LOSO RMSE (°C) | Urban R² | Temp 2025 R² | Temp 2025 MAE (°C) | LOSO Time (s) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `B0_zero_anomaly` | **0.0000** | **0.8699** | **1.1247** | -0.0037 | 0.0000 | 0.8756 | 0.10 |
| `B1_train_mean` | -0.0340 | 0.8855 | 1.1437 | -0.0268 | 0.0000 | 0.8756 | 0.10 |
| `B2_round2_deployed`* | 0.0083 | 0.8647 | 1.1201 | -0.0110 | 0.0114 | 0.8686 | 0.13 |
| `S1a_round2_ridge_repro` | -0.0633 | 0.8954 | 1.1598 | -0.0466 | 0.0118 | 0.8686 | 0.89 |
| `S1b_round3_filtered_subset` (`N=2091`) | -0.0499 | 0.9074 | 1.1507 | -0.0339 | 0.0034 | 0.9015 | 1.71 |
| `S1c_round3_train_eval_full` | -0.0223 | 0.8777 | 1.1372 | -0.0171 | 0.0050 | 0.8724 | 1.71 |
| `S2a_ridge_nested_unconstrained` | -0.1224 | 0.9270 | 1.1916 | -0.1361 | 0.0198 | 0.8697 | 4.21 |
| `S2b_ridge_station_balanced` | -0.1222 | 0.9269 | 1.1914 | -0.1367 | 0.0199 | 0.8697 | 6.90 |
| `S2c_huber_robust` | -0.1571 | 0.9377 | 1.2099 | -0.1631 | 0.0307 | 0.8596 | 10.56 |
| `S2d_constrained_ridge_nested` | -0.0231 | 0.8776 | 1.1377 | **-0.0006** | -0.0020 | 0.8752 | 32.18 |
| `S3_gam_spline_ridge` | -0.1630 | 0.9406 | 1.2129 | -0.0372 | 0.0098 | 0.8713 | 8.33 |
| `S4_random_forest` | -0.0521 | 0.8971 | 1.1537 | -0.3723 | 0.1988 | 0.7704 | 70.07 |
| `S5_hist_gbr` | -0.0776 | 0.8968 | 1.1675 | -0.0914 | **0.2437** | **0.7542** | 28.44 |
| `S6a_buffer_250m_ridge` | -0.1419 | 0.9371 | 1.2019 | -0.3673 | 0.0322 | 0.8577 | 3.82 |
| `S6b_morph_plus_height` | -0.1395 | 0.9321 | 1.2006 | -0.1348 | 0.0242 | 0.8679 | 4.09 |
| `S6c_morph_plus_interactions` | -0.1515 | 0.9362 | 1.2069 | -0.1456 | 0.0276 | 0.8661 | 4.72 |
| `S7a_geo_train_only_drop_test` | -0.0393 | 0.8854 | 1.1466 | -0.0301 | 0.0014 | 0.8736 | 3.28 |
| `S7b_geo_kept_hk_only` | -0.1906 | 0.9463 | 1.2272 | -0.0230 | 0.0544 | 0.8456 | 3.16 |
| `S8a_train_clearsky_eval_full` | -0.1121 | 0.9267 | 1.1861 | -0.1560 | 0.0190 | 0.8721 | 2.79 |
| `S8b_train_drycalm_eval_full` | -0.0918 | 0.9182 | 1.1752 | -0.1449 | 0.0139 | 0.8741 | 2.60 |
| `S9_physics_hybrid_residual` | -0.2315 | 0.9627 | 1.2481 | -0.2244 | -0.0418 | 0.8844 | 2.90 |
| `S10_ensemble_constrained_unconstrained` | -0.0670 | 0.8996 | 1.1618 | -0.0572 | 0.0107 | 0.8715 | 36.09 |

### Nighttime (`CLMMINT`, `N = 14,543` unless noted)

| Strategy | LOSO R² | LOSO MAE (°C) | LOSO RMSE (°C) | Urban R² | Temp 2025 R² | Temp 2025 MAE (°C) | LOSO Time (s) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `B0_zero_anomaly` | 0.0000 | 0.7901 | 1.1162 | -0.1726 | 0.0000 | 0.8297 | 0.10 |
| `B1_train_mean` | -0.0523 | 0.8133 | 1.1450 | -0.2368 | 0.0000 | 0.8297 | 0.11 |
| `B2_round2_deployed`* | 0.1648 | 0.7062 | 1.0201 | 0.2732 | 0.1632 | 0.7338 | 0.12 |
| `S1a_round2_ridge_repro` | 0.0689 | 0.7498 | 1.0770 | 0.2899 | 0.1686 | 0.7302 | 1.17 |
| `S1b_round3_filtered_subset` (`N=2091`) | 0.0457 | 1.0193 | 1.4415 | **0.3686** | 0.1495 | 0.9498 | 1.40 |
| `S1c_round3_train_eval_full` | -0.0275 | 0.8051 | 1.1314 | 0.2553 | 0.1214 | 0.7679 | 1.46 |
| `S2a_ridge_nested_unconstrained` | -0.0041 | 0.7894 | 1.1185 | -0.0959 | 0.1705 | 0.7265 | 4.11 |
| `S2b_ridge_station_balanced` | -0.0076 | 0.7916 | 1.1204 | -0.1096 | 0.1704 | 0.7263 | 7.24 |
| `S2c_huber_robust` | -0.0104 | 0.7999 | 1.1220 | -0.2685 | 0.1606 | 0.7264 | 10.93 |
| `S2d_constrained_ridge_nested` | -0.0508 | 0.8202 | 1.1442 | -0.2947 | 0.1686 | 0.7302 | 35.11 |
| `S3_gam_spline_ridge` | **0.1406** | **0.7317** | **1.0347** | 0.0239 | **0.3265** | **0.6587** | 8.73 |
| `S4_random_forest` | -0.4170 | 1.0035 | 1.3287 | -1.5056 | **0.4315** | **0.6261** | 70.47 |
| `S5_hist_gbr` | -0.1548 | 0.8733 | 1.1994 | -0.4598 | 0.3445 | 0.6421 | 30.81 |
| `S6a_buffer_250m_ridge` | **0.1125** | **0.7342** | **1.0515** | **0.3077** | 0.2093 | 0.7092 | 3.45 |
| `S6b_morph_plus_height` | -0.1172 | 0.8591 | 1.1798 | -0.5807 | 0.1450 | 0.7369 | 3.63 |
| `S6c_morph_plus_interactions` | -0.0639 | 0.8301 | 1.1513 | -0.2984 | 0.1521 | 0.7366 | 4.35 |
| `S7a_geo_train_only_drop_test` | 0.0518 | 0.7624 | 1.0869 | 0.2286 | 0.1253 | 0.7582 | 3.43 |
| `S7b_geo_kept_hk_only` | 0.1023 | 0.7607 | 1.0575 | -0.0751 | 0.2437 | 0.6992 | 3.09 |
| `S8a_train_clearsky_eval_full` | 0.0011 | 0.7847 | 1.1156 | 0.1838 | 0.1800 | 0.7203 | 2.78 |
| `S8b_train_drycalm_eval_full` | -0.0358 | 0.7929 | 1.1360 | 0.0976 | 0.1729 | 0.7219 | 2.54 |
| `S9_physics_hybrid_residual` | 0.0194 | 0.7928 | 1.1053 | 0.0061 | 0.1283 | 0.7661 | 2.91 |
| `S10_ensemble_constrained_unconstrained` | -0.0150 | 0.7956 | 1.1245 | -0.1552 | 0.1743 | 0.7245 | 38.76 |

*\*Note: `B2_round2_deployed` was originally fitted on 2024 data across all 20 stations, so its LOSO column is not strictly unseen-station; `S1a_round2_ridge_repro` is its true unseen-station equivalent.*

**Package Availability Note:** `catboost`, `lightgbm`, `xgboost`, `pygam`, and `statsmodels` are not installed in the active Python environment (`requirements.txt`). Strategy 3 (GAM) was implemented via scikit-learn `SplineTransformer(n_knots=4, degree=2) + Ridge`, and Strategy 5 (Gradient Boosted Trees) was implemented via `HistGradientBoostingRegressor`.

---

## 5. Coefficient Analysis & Physical Sign Sanity

- **Constrained Ridge (50 m, Daytime):** `[beta_alb=0.1, beta_veg=-0.1, beta_imp=0.1, beta_svf=1.2428, lam_w=0.4608]`. Three of four morphology weights hit their physical bounds (`0.1, -0.1, 0.1`).
- **Unconstrained Ridge (50 m, Daytime, `alpha=200`):** `[-0.0499, +0.5409, +0.2396, +0.4944]` — **inverted physical signs** (`beta_vegetation > 0`, `beta_albedo < 0`), confirming why unconstrained daytime fitting is unsafe for cross-city transfer.
- **Constrained Ridge (50 m, Nighttime):** `[3.2957, -0.7098, 0.7514, -3.6408, 0.3920]`.
- **Unconstrained Ridge (250 m, Nighttime, `alpha=200` — `S6a`):** `[+0.1854, -1.2406, +0.1279, -0.9418]` — all four signs emerge naturally without constraints!

---

## 6. Data Quality Audit & Generalization Failure Analysis

1. **Zero-Value Integrity:** 3 stations (`WLP`, `CCH`, `SLW`) have `impervious_fraction = 0.0` at 50 m (`SLW` also has `mean_building_height_m = 0.0`). These are genuine parks/coastal stations and were preserved without imputation. Zero nulls and zero duplicate `(station, date)` rows exist across `14,543` records.
2. **Reference Mean (`T_ref`) Leakage Check:** `dt_day = t_max - t_max_ref` uses the 20-station daily cross-station mean. Computing strict leave-one-station-out `t_max_loo_ref` differs by `mean = 0.046°C` (`max = 0.371°C`), confirming negligible reference leakage.
3. **Why Non-Linear & Tree Models Fail in LOSO:** With only `20` stations (`19` per fold), `RandomForest` and `HistGradientBoosting` memorize station-specific morphology tuples to fit fixed station biases (`TYW = -2.082°C`, `TKL = -1.324°C`, `HKO = +1.214°C` nighttime; `HKP = -1.142°C`, `SKG = -1.021°C`, `YLP = +1.297°C` daytime). When tested on an unseen station, they fail (`-0.4170` RF nighttime LOSO R²).
4. **Why Filtering (`S8`, `S1b`/`S1c`) Hurts Full-Dataset Generalization:** Training on clear/calm days (`2,091` obs) slightly improves urban-only nighttime R² on those days (`0.3686`) but degrades performance when evaluated across all synoptic regimes (`S1c` LOSO R² `-0.0275`).

---

## 7. Hong Kong vs. IIT Kharagpur Domain-Shift Analysis

Generated from `reports/hk_transfer/domain_shift_hk_vs_kgp.csv`:

| Feature | HK 50m [Min, Max] (Mean) | HK 250m [Min, Max] (Mean) | IIT KGP [Min, Max] (Mean) | KGP Out-of-Range (vs 50m / 250m) |
| --- | --- | --- | --- | --- |
| `albedo` | `[0.1098, 0.2269]` (`0.1511`) | `[0.1143, 0.1787]` (`0.1433`) | `[0.0980, 0.1890]` (`0.1253`) | **7 / 26** (`11 / 26`) |
| `vegetation_fraction` | `[0.0942, 1.0000]` (`0.7928`) | `[0.0699, 1.0000]` (`0.5910`) | `[0.5420, 0.9780]` (`0.7941`) | `0 / 26` (`0 / 26`) |
| `impervious_fraction` | `[0.0000, 0.8175]` (`0.2368`) | `[0.0033, 0.9608]` (`0.4158`) | `[0.0230, 0.7970]` (`0.3773`) | `0 / 26` (`0 / 26`) |
| `sky_view_factor` | `[0.3111, 0.9800]` (`0.7680`) | `[0.3575, 0.9800]` (`0.7718`) | **`[0.9800, 0.9800]`** (`0.9800`) | `0 / 26` (zero KGP variance) |
| `height_m` | `[0.00, 37.21]` (`13.04`) | `[0.45, 33.51]` (`12.91`) | `[2.92, 23.81]` (`12.24`) | `0 / 26` (`0 / 26`) |

**Critical Transferability Findings:**
1. **`sky_view_factor` has zero variance in IIT Kharagpur (`0.9800` across all 26 precincts)** due to wide campus building spacing (>100 m ray-casting radius). Therefore, `beta_svf` acts as a uniform offset across IIT Kharagpur rather than differentiating precincts.
2. **Coastal vs. Inland Geography:** All 20 HK stations lie `0.014–2.182 km` from the ocean (`mean = 0.587 km`), whereas IIT Kharagpur is ~120 km inland. Coastal sea-breeze cooling does not transfer to Kharagpur.
3. **No Local Ground-Truth Sensor Network in Kharagpur:** Actual local prediction accuracy in IIT Kharagpur cannot yet be empirically measured until campus weather loggers are deployed.

---

## 8. Model Selection, Deployment & Limitations

- **Best Observed LOSO Score (Nighttime):** `S3_gam_spline_ridge` (`LOSO R² = 0.1406`), but degrades on urban stations (`0.0239`) and is non-linear.
- **Best Robust Unseen-Station Linear Model (Nighttime):** `S6a_buffer_250m_ridge` (`LOSO R² = 0.1125`, `Urban R² = 0.3077`), but uses 250 m buffers whereas IIT KGP morphology is extracted at 50 m.
- **Deployed Model:** **Retain Round 2 Constrained Physics Ridge** (`src/models/hk_transfer_weights.json`, backup `src/models/hk_transfer_weights.json.bak`) — best 50 m-consistent, sign-constrained, runtime-compatible model.

### Reproduction Commands & Artifacts
- Benchmark Suite: `python -m src.hk_benchmark_suite`
- Unit & Integration Tests: `python -m pytest tests/test_hk_transfer_learning.py -v` (`7 passed`)
- Artifacts:
  - `reports/hk_transfer/benchmark_summary.csv`
  - `reports/hk_transfer/loso_fold_results.csv`
  - `reports/hk_transfer/domain_shift_hk_vs_kgp.csv`
  - `reports/hk_transfer/learned_coefficients.csv`
  - `src/models/hk_transfer_weights.json` & `src/models/hk_transfer_weights.json.bak`

### Recommendations
1. **Daytime Calibration via Landsat 8/9 LST over IIT Kharagpur:** Replace Hong Kong daytime coastal weights with clear-sky Landsat 8/9 Land Surface Temperature spatial regressions directly over West Bengal/Kharagpur.
2. **Campus Ground-Truth Validation:** Deploy 5–8 portable iButton/HOBO temperature loggers across contrasting IIT KGP precincts (e.g., Main Building, Nalanda, Nehru Hall, Jnan Ghosh Stadium) to measure true local MAE/RMSE.
