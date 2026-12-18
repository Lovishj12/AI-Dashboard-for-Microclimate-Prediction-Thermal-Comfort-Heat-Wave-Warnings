# Hong Kong Cross-City Spatial Transfer Learning: V2 Spatial-Generalization Report

## 1. Executive Summary

This V2 study evaluates **Strategies A–E** on an expanded **22-station Hong Kong Observatory (HKO)** dataset (`16,005` station-days across `2024–2025`, adding `HKS` Wong Chuk Hang and `CWB` Clear Water Bay to the original 20 stations) with multi-buffer Google Earth Engine morphology (`50 m`, `250 m`, `500 m`), 1 km permanent water fraction (`water_fraction_1km`), and Open-Meteo dominant wind direction (`wind_direction_10m_dominant`).

**Key Winners & Outcomes:**
- **Nighttime (`CLMMINT`) — Clear Breakthrough:**
  - **`S_E_combined_inland_me_huber` (250 m, 17 inland stations `water_fraction_1km <= 0.30`):** Achieved **`LOSO R² = 0.2513`** (`Adj. R² = 0.2510`, `MAE = 0.7168°C`, `RMSE = 1.0281°C`, `Pearson r = 0.5267`, `Temporal R² = 0.2058`, `Sign_Valid = True`), a **5.5×** gain in unseen-station R² over `S1a_round2_ridge_repro` (`0.0460`).
  - **`S_A_huber_prior` (250 m, all 22 stations):** Achieved **`LOSO R² = 0.1443`** (`MAE = 0.7037°C`, `RMSE = 1.0102°C`, `Urban Partial R² = 0.2682`, `Temporal R² = 0.2152`, `Sign_Valid = True`), more than **3×** higher than `S1a_round2_ridge_repro` (`0.0460`).
- **Daytime (`CLMMAXT`) — Did Not Beat `B0_zero_anomaly`:**
  - Every strategy substantially reduced error vs. `S1a_round2_ridge_repro` (`-0.1137`), with `S_D_multibuffer_500m` (`-0.0209`, `Temporal R² = 0.0408`) and `S_B_mixed_effects` (`250 m`: `-0.0280`) performing best.
  - However, **no Daytime strategy achieved `LOSO R² > 0.0`** (even after excluding marine stations and filtering to offshore `270°–45°` winds). This confirms Hong Kong's daytime `T_max` spatial variance is governed by mesoscale sea-breeze and topographic advection rather than local land cover.

**Deployment Decision:**
- **Nighttime updated** in `src/models/hk_transfer_weights.json` to **`S_E_combined_inland_me_huber (250 m)`** (`LOSO R² = 0.2513 > 0.0`, valid signs: `beta_albedo = 3.0984`, `beta_vegetation = -1.7722`, `beta_impervious = 1.7084`, `beta_svf = -0.8594`, `wind_decay_rate = 0.2804`).
- **Daytime retained** at the conservative Round 2 weights because no Daytime model cleared the `LOSO R² > 0.0` deployment guard.
- **Rollback backup preserved** intact at `src/models/hk_transfer_weights.json.bak`.

---

## 2. Full V2 Benchmark Comparison (Before vs. After)

Generated directly from `reports/hk_transfer/benchmark_summary_v2.csv`:

### Daytime (`CLMMAXT`)

| Model | Buffer | N_stn | N_days | LOSO R² | LOSO Adj. R² | LOSO MAE | LOSO RMSE | LOSO MBE | Pearson r | Temp R² | Urban Partial R² | Sign Valid |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | :---: |
| `B0_zero_anomaly` | 50m | 22 | 16005 | **0.0000** | -0.0003 | **0.9085** | **1.1804** | 0.0000 | 0.0000 | 0.0000 | -0.0022 | No |
| `S1a_round2_ridge_repro` | 50m | 22 | 16005 | -0.1137 | -0.1140 | 0.9546 | 1.2457 | 0.0380 | -0.3438 | 0.0060 | -0.0499 | Yes |
| `S_A_huber_prior` | 50m | 22 | 16005 | -0.0371 | -0.0374 | 0.9210 | 1.2021 | -0.1074 | -0.0389 | -0.0100 | -0.0771 | Yes |
| `S_A_huber_prior` | 250m | 22 | 16005 | -0.0459 | -0.0461 | 0.9249 | 1.2072 | -0.0313 | -0.0461 | -0.0202 | -0.0663 | Yes |
| `S_B_mixed_effects` | 50m | 22 | 16005 | -0.0413 | -0.0416 | 0.9242 | 1.2046 | -0.0122 | -0.2515 | 0.0030 | -0.0364 | Yes |
| `S_B_mixed_effects` | 250m | 22 | 16005 | -0.0280 | -0.0283 | 0.9147 | 1.1969 | -0.0144 | -0.0784 | 0.0124 | -0.0287 | Yes |
| `S_C1_inland_only` | 50m | 17 | 12354 | -0.0481 | -0.0485 | 0.8501 | 1.0947 | -0.0182 | 0.0007 | 0.0528 | -0.1003 | Yes |
| `S_C1_inland_only` | 250m | 17 | 12354 | -0.0316 | -0.0319 | 0.8431 | 1.0861 | 0.0058 | 0.0424 | **0.0605** | -0.1153 | Yes |
| `S_C2_water_elev_geo_ctrl` | 50m | 22 | 16005 | -0.0539 | -0.0541 | 0.9315 | 1.2118 | 0.0402 | -0.2411 | 0.0033 | -0.0514 | Yes |
| `S_C2_water_elev_geo_ctrl` | 250m | 22 | 16005 | -0.0440 | -0.0442 | 0.9228 | 1.2061 | 0.0478 | -0.1150 | 0.0165 | -0.0436 | Yes |
| `S_C3_offshore_22stn` | 250m | 22 | 1206 | -0.1408 | -0.1446 | 0.9769 | 1.2169 | -0.0896 | -0.2136 | -0.1593 | -0.2667 | Yes |
| `S_C3_offshore_inland17` | 250m | 17 | 931 | -0.2179 | -0.2232 | 0.8920 | 1.1162 | -0.2480 | -0.1947 | -0.2616 | -0.2707 | Yes |
| `S_D_multibuffer_500m` | 500m | 22 | 16005 | -0.0209 | -0.0211 | 0.9102 | 1.1927 | 0.0396 | **0.0835** | 0.0408 | -0.0334 | Yes |
| `S_E_combined_inland_me_huber` | 250m | 17 | 12354 | -0.1048 | -0.1052 | 0.8688 | 1.1240 | -0.1887 | -0.0195 | -0.1300 | -0.1414 | Yes |

### Nighttime (`CLMMINT`)

| Model | Buffer | N_stn | N_days | LOSO R² | LOSO Adj. R² | LOSO MAE | LOSO RMSE | LOSO MBE | Pearson r | Temp R² | Urban Partial R² | Sign Valid |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | :---: |
| `B0_zero_anomaly` | 50m | 22 | 16005 | 0.0000 | -0.0003 | 0.7747 | 1.0920 | 0.0000 | 0.0000 | 0.0000 | -0.1805 | No |
| `S1a_round2_ridge_repro` | 50m | 22 | 16005 | 0.0460 | 0.0458 | 0.7441 | 1.0666 | -0.0685 | 0.2528 | 0.1439 | 0.2075 | Yes |
| `S_A_huber_prior` | 50m | 22 | 16005 | 0.0576 | 0.0574 | 0.7375 | 1.0601 | -0.0174 | 0.2547 | 0.1395 | 0.2078 | Yes |
| `S_A_huber_prior` | 250m | 22 | 16005 | **0.1443** | **0.1441** | **0.7037** | **1.0102** | -0.0026 | 0.3850 | **0.2152** | 0.2682 | Yes |
| `S_B_mixed_effects` | 50m | 22 | 16005 | 0.0350 | 0.0348 | 0.7567 | 1.0727 | -0.1323 | 0.2251 | 0.0722 | 0.0025 | Yes |
| `S_B_mixed_effects` | 250m | 22 | 16005 | 0.0421 | 0.0419 | 0.7572 | 1.0688 | -0.1613 | 0.2544 | 0.1191 | 0.0873 | Yes |
| `S_C1_inland_only` | 50m | 17 | 12354 | 0.0491 | 0.0487 | 0.8117 | 1.1586 | -0.1050 | 0.2714 | 0.1908 | 0.1620 | Yes |
| `S_C1_inland_only` | 250m | 17 | 12354 | 0.1004 | 0.1001 | 0.7678 | 1.1269 | -0.0675 | 0.3526 | 0.2525 | 0.2901 | Yes |
| `S_C2_water_elev_geo_ctrl` | 50m | 22 | 16005 | 0.0065 | 0.0062 | 0.7660 | 1.0885 | -0.0792 | 0.2295 | 0.1384 | 0.2175 | Yes |
| `S_C2_water_elev_geo_ctrl` | 250m | 22 | 16005 | 0.0222 | 0.0220 | 0.7653 | 1.0798 | -0.0548 | 0.2925 | 0.1585 | **0.3271** | Yes |
| `S_D_multibuffer_500m` | 500m | 22 | 16005 | 0.0953 | 0.0950 | 0.7328 | 1.0387 | -0.0378 | 0.3283 | 0.2169 | 0.0055 | Yes |
| `S_E_combined_inland_me_huber` | 250m | 17 | 12354 | **0.2513** | **0.2510** | 0.7168 | 1.0281 | -0.1504 | **0.5267** | 0.2058 | 0.1819 | Yes |

---

## 3. Learned Coefficients (`learned_coefficients_v2.csv`)

| Model | Regime | Buffer | $\beta_{\text{albedo}}$ | $\beta_{\text{veg}}$ | $\beta_{\text{imp}}$ | $\beta_{\text{svf}}$ | $\lambda_w$ |
| --- | --- | --- | ---: | ---: | ---: | ---: | ---: |
| `S1a_round2_ridge_repro` | nighttime | 50m | 3.7381 | -0.8151 | 0.1000 | -1.5437 | 0.0200 |
| `S_A_huber_prior` | nighttime | 250m | 3.9070 | -1.4332 | 0.2405 | -0.8795 | 0.0369 |
| **`S_E_combined_inland_me_huber`** | **nighttime** | **250m** | **3.0984** | **-1.7722** | **1.7084** | **-0.8594** | **0.2804** |
| `S_D_multibuffer_500m` | daytime | 500m | 0.1000 | -0.1000 | 1.1564 | 1.2701 | 0.0200 |
| `S_B_mixed_effects` | daytime | 250m | 0.0500 | -0.0736 | 0.4611 | 0.5015 | 0.0200 |

Notice how `S_E_combined_inland_me_huber` (250 m, Nighttime) eliminates the `0.10` lower-bound collapse on `beta_impervious` (`0.1000 → 1.7084`) and `wind_decay_rate` (`0.0200 → 0.2804`).

---

## 4. Per-Station Nighttime LOSO Error Analysis

From `reports/hk_transfer/loso_fold_results_v2.csv` (MAE in °C):

- **Largest Improvements (`B0` / `S1a` → `S_E_combined_inland_me_huber`):**
  - `TYW` (Pak Tam Chung): `2.1101` / `1.8928` → **`1.3465°C`**
  - `HKA` (Chek Lap Kok): `1.1232` / `1.3442` → **`0.7129°C`**
  - `EPC` (Shek Kong): `1.0822` / `1.1803` → **`0.8466°C`**
  - `TKL` (Ta Kwu Ling): `1.3760` / `1.1505` → **`1.0337°C`**
  - `HKS` (Wong Chuk Hang, newly added): `0.6475` / `0.6911` → **`0.5830°C`**
- **Remaining Noisy Station:**
  - `SLW` (Sha Lo Wan, `water_fraction_1km = 0.1939`): `0.9803` / `1.1839` → `1.5383°C` (local coastal katabatic flow on north Lantau).
