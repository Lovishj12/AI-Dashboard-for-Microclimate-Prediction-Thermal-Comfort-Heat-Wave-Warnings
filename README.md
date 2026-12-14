# IIT Kharagpur Microclimate Downscaling, Thermal Comfort & Heat-Wave Warning Dashboard

A physics-informed geospatial intelligence platform that bridges coarse regional meteorological feeds (`1.1 km`–`50 km` synoptic grids) down to **building-scale microclimate states (`10 m`–`30 m`)** across **26 verified precincts** of the Indian Institute of Technology Kharagpur (`22.3149°N, 87.3105°E`)—without requiring physical campus IoT sensor hardware.

Developed as a Bachelor Thesis Project (BTP) under **Prof. Chirodeep Bakli**, the system combines live synoptic weather ingestion, Google Earth Engine (GEE) satellite morphology, OpenStreetMap (OSM) building footprints, dynamic HVAC waste-heat thermodynamics, and cross-city spatial transfer learning into an editorial, map-first cartographic dashboard.

---

## System Architecture

```mermaid
flowchart LR
    subgraph Ingestion ["1. Data & Satellite Ingestion"]
        OM["Open-Meteo / MET Norway\n(Live T_db, RH, Wind, Solar, NWP)"]
        GEE["Google Earth Engine\n(Sentinel-2, WorldCover, Open Buildings)"]
        OSM["OpenStreetMap\n(26 Campus Polygon/MultiPolygon Footprints)"]
        HKO["Hong Kong Observatory\n(20 Stations <100m, 2024-2025 CLMMAXT/CLMMINT)"]
    end

    subgraph Engine ["2. Analytical & Downscaling Engine (FastAPI)"]
        HK["Cross-City Spatial Transfer\n(Daytime & Nighttime beta, lambda_w)"]
        HVAC["Dynamic HVAC Waste-Heat\n(PLR, Derated COP, q_anthro)"]
        MICRO["Building-Scale Delta-T Engine\n(AI Mode vs. Literature Mode)"]
        THERMO["Psychrometrics, HVI & IMD/NOAA/OSHA Alerts\n(Stull Twb, Rothfusz HI, sWBGT)"]
    end

    subgraph UI ["3. Frontend Observatory (React + Vite + Leaflet)"]
        MAP["OSM Cartographic Map (Zoom 14-19)\nPerceptual Thermal Palette"]
        INSP["Slide-Over Building Inspector\nDelta-T Drivers, Comfort, HVAC, Sources"]
        VIZ["Interactive ASHRAE 55 Psychrometric Chart\n72h Trajectory, Rankings & Mode Comparison"]
    end

    OM --> MICRO
    OM --> HVAC
    OM --> THERMO
    GEE --> MICRO
    OSM --> MICRO
    HKO --> HK
    HK --> MICRO
    HVAC --> MICRO
    MICRO --> THERMO
    THERMO --> MAP
    THERMO --> INSP
    THERMO --> VIZ
```

---

## Scientific & Engineering Methodology

### 1. Building-Scale Microclimate Downscaling (ΔT)

For each building precinct, the downscaling engine translates the live regional baseline (`T_regional`, `RH_regional`, `u`, `S_solar`) into a local temperature perturbation `ΔT ∈ [-3.5, +4.0] °C` and humidity perturbation `ΔRH`:

```text
ΔT = clamp( (ΔT_albedo + ΔT_veg + ΔT_imp + ΔT_svf + ΔT_anthro) / (1 + λ_w · max(0, u - 1.0)),  -3.5,  4.0 )

ΔRH = -1.4 · ΔT + 3.5 · f_v        T_local = T_regional + ΔT
```

- **Literature Mode (`mode=literature`):** Applies fixed empirical constants from urban heat island literature (Oke 1988; Bowler et al. 2010; Santamouris 2014):
  - `β_albedo = 2.8`, `β_vegetation = -2.4`, `β_impervious = 1.6`, `β_svf = 0.9`, `β_anthro = 0.40`, `λ_w = 0.15`.
  - `ΔT_albedo = (0.30 - α) · β_albedo · S_solar` and `ΔT_svf = (SVF - 0.70) · β_svf · S_solar`, where `S_solar = clamp(solar_wm2 / 500.0, 0.2, 1.5)`.
- **AI Mode (`mode=ai`):** Loads regime-specific weights trained via cross-city spatial transfer from Hong Kong Observatory (`src/models/hk_transfer_weights.json`):
  - Uses **Daytime weights** when live `solar_radiation > 50 W/m²` and **Nighttime weights** when `≤ 50 W/m²`.
  - Retains the physics-based HVAC term `ΔT_anthro = min(0.85, (q_anthro / 150.0) · 0.40)` additively before wind attenuation.

### 2. Satellite Morphology Pipeline (Google Earth Engine)

All building polygons in `data/iit_kgp_campus.geojson` are reconstructed from OpenStreetMap (`Polygon` and `MultiPolygon` geometries) and enriched offline via `src/fetch_gee_morphology.py` (authenticated under GEE project `iit-kgp-microclimate`):

| Parameter | Source Dataset / Method | Spatial Scope |
|---|---|---|
| `height_m`, `floors` | `GOOGLE/Research/open-buildings-temporal/v1` (75th percentile where `building_presence > 0.5`; `floors = max(1, round(height_m / 3.5))`) | Building footprint (`4 m`) |
| `albedo` (`α`) | `COPERNICUS/S2_SR_HARMONIZED` 6-month SCL cloud-masked median; Liang (2001) broadband albedo clamped to `[0.05, 0.65]` | Building footprint (`10 m`) |
| `vegetation_fraction` (`f_v`) | Sentinel-2 L2A fraction of pixels with `NDVI = (B8 - B4) / (B8 + B4) > 0.30` | `50 m` buffer (`10 m`) |
| `impervious_fraction` (`f_i`) | `ESA/WorldCover/v200` fraction of Class `50` (Built-up) pixels | `50 m` buffer (`10 m`) |
| `sky_view_factor` (`SVF`) | Local 36-ray azimuth ray-casting (`100 m` radius) using real heights of surrounding buildings: `SVF = 1 - mean(sin²(α_max))` | `100 m` radius |
| `area_sqm`, `latitude`, `longitude` | Exact polygon area in UTM Zone 45N (`EPSG:32645`) and centroid in `EPSG:4326` | Building geometry |

Every feature stores a `parameter_sources` metadata map in GeoJSON for transparent inspection in the UI. Deployed servers read the pre-computed GeoJSON directly and do not require GEE credentials at runtime.

### 3. Dynamic HVAC Anthropogenic Heat Model (`src/campus_ac_inventory.py`)

Campus cooling waste heat is modeled across all 26 precincts using a 3-tier provenance hierarchy (**Documented** IIT KGP e-procurement RAC tenders, **Estimated** ECBC / ASHRAE 90.1 benchmarks, and **HMC** non-AC hostel norms):

- **Effective Load & Dynamic PLR (`operating_scenario="dynamic"`):**
  - `T_eff = T_ambient + 0.05 · max(0, RH - 50)`
  - Weather load `PLR_weather = 0` if `T_eff ≤ 24 °C`, else `clamp((T_eff - 24) / 16, 0.15, 0.95)` with a `+0.10` boost when `solar > 600 W/m²`.
  - Multiplied by an IST (`Asia/Kolkata`) weekday/weekend occupancy multiplier (`academic`, `admin`, `hostel`, `24x7_lab`, `non_ac`).
- **First Law Balance & Ambient COP Derating:**
  - Above `35 °C`, condenser COP derates by `1.5%` per `°C` (floored at `0.65 × rated COP` and `≥ 1.8`):

```text
Q_cooling = Q_rated · PLR        P_electric = Q_cooling / COP_actual        Q_reject = Q_cooling + P_electric
```

- **Pedestrian-Level Sensible Flux:**

```text
q_anthro = (Q_reject · f_sensible · f_height · 1000) / area_sqm
```

  where `f_sensible = 1.0` for splits/VRF/air-cooled chillers (`0.25` for cooling towers) and `f_height = 1.0` for wall-mounted units (`0.70` for rooftop chillers/VRF).

### 4. Cross-City Spatial Transfer Learning (Hong Kong Observatory)

Because IIT Kharagpur lacks a dense multi-station campus weather network, surface morphology weights (`β_albedo`, `β_vegetation`, `β_impervious`, `β_svf`, `λ_w`) were calibrated using **20 low-elevation (`< 100 m`, max `90 m`) Hong Kong Observatory (HKO) automatic weather stations** over **2024–2025** (`CLMMAXT` daytime & `CLMMINT` nighttime, `14,543` total station-days; `2,091` clear-sky/calm-wind/dry station-days after filtering `SW ≥ 15 MJ/m²`, `u < 4.0 m/s`, `rain < 1.0 mm`).

- **Scale-Matched GEE Buffers & Geographic Controls:** `250 m` buffer for Daytime convective mixing vs. `50 m` buffer for Nighttime canyon trapping (`JRC/GHSL/P2023A/GHS_BUILT_H` for HK heights). Auxiliary training-only covariates (`distance_to_coast_km`, `elevation_m`) absorb HK sea-breeze and valley bias during fitting and are dropped on export to IIT Kharagpur.
- **Leakage-Free Validation Results (Temporal 2024/2025 & Leave-One-Station-Out Spatial CV):**

| Regime | Evaluation Scheme | R² | MAE (°C) | RMSE (°C) | Pearson r |
|---|---|---:|---:|---:|---:|
| **Nighttime (`CLMMINT`)** | Temporal Holdout (After Controls/Filter) | `0.3553` | `0.7429` | `0.9711` | `0.6031` |
| **Nighttime (`CLMMINT`)** | Spatial LOSO CV (After Controls/Filter) | `0.1334` | `0.9891` | `1.3737` | `0.4020` |
| **Nighttime (`CLMMINT`)** | Urban-Only Partial (Detrended ΔT) | `0.2838` | `0.8624` | `1.2193` | `0.5455` |
| **Daytime (`CLMMAXT`)** | Temporal Holdout (After Controls/Filter) | `0.1249` | `0.7368` | `0.9461` | `0.3935` |
| **Daytime (`CLMMAXT`)** | Spatial LOSO CV (After Controls/Filter) | `-0.1669` | `0.9309` | `1.2132` | `-0.0052` |

*Note:* Nighttime urban canyon trapping transfers cleanly across stations, whereas Daytime `T_max` across Hong Kong's islands/peninsulas remains dominated by mesoscale sea-breeze advection rather than local surface cover alone (retained deployed weights in `src/models/hk_transfer_weights.json`; daytime calibration over IIT Kharagpur via Landsat 8/9 LST is planned next).

### 5. Thermal Comfort & Heat Vulnerability Index (HVI)

Using `src/scientific_engine.py` and `src/campus_microclimate.py`, each building and regional state outputs:
- **Stull (2011) Wet-Bulb Temperature (`T_wb`)**, **NOAA Rothfusz Heat Index (HI)**, **Australian BoM Simplified WBGT (sWBGT)**, **Magnus-Tetens Dew Point (`T_dp`)**, and **Humidity Ratio (`W` in g/kg)**.
- **Heat Vulnerability Index (0–100):** Combines Environmental Hazard (`0–40 pts` from Heat Index), Adaptive Sensitivity (`0–35 pts` from `1 - ac_penetration`), and Footfall Exposure (`0–25 pts`).

---

## Frontend Dashboard Features

Designed in a daylight **Warm Architectural Paper** aesthetic (`#F6F5F1` canvas, `#FFFFFF` surfaces, `Plus Jakarta Sans` + tabular `JetBrains Mono`):
- **Hero Campus Map (`CampusMap.jsx`):** OpenStreetMap basemap supporting zoom 14–19 with muted cartographic styling, perceptual thermal palette (cool sage/teal → warm sand → amber → terracotta → deep vermilion), 7 selectable thematic layers, and a horizontal color-bar legend.
- **Top Command Strip & KPI Bar (`App.jsx`):** Live regional weather pill, 6 Observed/Calculated atmospheric KPI cards, **AI Mode vs. Literature** segmented control, **HVAC Scenario** switcher (`dynamic`, `peak`, `nominal`, `reduced`, `zero`), and heat-wave advisory badge.
- **Slide-Over Building Inspector (`BuildingInspector.jsx`):** Animated drawer displaying downscaled `T_local` and `ΔT`, diverging horizontal driver bars (Albedo, Vegetation, Impervious, SVF, HVAC), HVI/comfort metrics, live HVAC profile, and GEE/OSM `parameter_sources`.
- **Analytical Tabs:** Precinct Rankings & HVAC Inventory tables, AI vs. Literature divergence comparison, Interactive ASHRAE 55 Psychrometric Chart, 72-hour Diurnal Trajectory, Open-Meteo NWP Outlook, and On-Demand Thermodynamic Calculator.

---

## Tech Stack & Repository Structure

| Layer | Technologies |
|---|---|
| **Backend** | Python 3.11+, FastAPI, Uvicorn, Pydantic, NumPy, Pandas, SciPy, scikit-learn, PyYAML |
| **Geospatial & Climate** | Google Earth Engine (`earthengine-api`), Open-Meteo API, MET Norway API, HKO Open Data, OpenStreetMap |
| **Frontend** | React 19, Vite 8, Leaflet, `react-leaflet` v5, `lucide-react`, `framer-motion` |

```text
├── config.yaml                          # Station coordinates, IMD/NOAA/OSHA thresholds
├── render.yaml                          # Render deployment configuration
├── requirements.txt                     # Python backend dependencies
├── data/
│   ├── iit_kgp_campus.geojson           # 26 finalized campus geometries + GEE morphology
│   ├── iit_kgp_ac_inventory.json        # Persisted 3-tier campus HVAC inventory
│   ├── iit_kgp_osm_full.json            # Full OSM ways & relations for IIT Kharagpur
│   ├── hk_hko_anomalies_2024_2025.csv   # Cached 20-station HKO temperature anomalies
│   ├── hk_stations_morphology*.csv      # Cached 50m & 250m HK GEE morphology
│   └── hk_synoptic_daily.csv            # Cached HK daily wind, solar & precipitation
├── src/
│   ├── api_server.py                    # FastAPI REST endpoints
│   ├── real_data_service.py             # Live Open-Meteo & MET Norway ingestion
│   ├── campus_spatial.py                # 4-step OSM geometry matcher & GeoJSON builder
│   ├── fetch_gee_morphology.py          # Offline GEE morphology + 36-ray SVF pipeline
│   ├── campus_microclimate.py           # Building-scale ΔT & HVI downscaling engine
│   ├── campus_ac_inventory.py           # Dynamic HVAC waste-heat & COP derating engine
│   ├── downscaling_coefficients.py      # Dual-mode (AI HK-Transfer vs. Literature) weights
│   ├── hk_transfer_learning.py          # Cross-city HKO spatial transfer training pipeline
│   ├── scientific_engine.py             # Thermodynamic & biometeorological formulas
│   ├── warning_engine.py                # IMD/NOAA/OSHA multi-tier warning evaluator
│   └── models/hk_transfer_weights.json  # Trained HK daytime/nighttime beta & lambda_w
├── frontend/
│   ├── package.json
│   ├── index.html
│   └── src/
│       ├── App.jsx
│       ├── index.css
│       └── components/                  # CampusMap, BuildingInspector, PsychrometricChart, etc.
└── tests/                               # Pytest unit & API integration tests
```

---

## Local Setup & Running the Project

### 1. Clone & Python Environment
```bash
git clone https://github.com/Lovishj12/AI-Dashboard-for-Microclimate-Prediction-Thermal-Comfort-Heat-Wave-Warnings.git
cd AI-Dashboard-for-Microclimate-Prediction-Thermal-Comfort-Heat-Wave-Warnings

python -m venv .venv
# Windows PowerShell:
.venv\Scripts\Activate.ps1
# macOS/Linux:
# source .venv/bin/activate

pip install -r requirements.txt
```

### 2. Start the Backend API Server
```bash
python -m uvicorn src.api_server:app --host 127.0.0.1 --port 8000 --reload
```
Interactive OpenAPI docs are available at `http://127.0.0.1:8000/docs`.

### 3. Start the Frontend Dev Server
```bash
cd frontend
npm install
npm run dev
```
Open `http://localhost:5173/` in your browser.

### 4. Optional: Refresh GEE Morphology or Retrain HK Transfer Weights
*(Requires `earthengine-api` and local GEE authentication under project `iit-kgp-microclimate` or `GEE_PROJECT_ID`)*:
```bash
# Refresh satellite morphology in data/iit_kgp_campus.geojson (preserves geometries)
python -m src.fetch_gee_morphology

# Re-run Hong Kong cross-city spatial transfer training
python -m src.hk_transfer_learning
```

---

## Key API Endpoints

| Method | Endpoint | Query Parameters | Purpose |
|---|---|---|---|
| `GET` | `/api/health` | — | Service health check |
| `GET` | `/api/current/{station_id}` | `mode` (`ai` \| `real`) | Live regional telemetry, thermodynamics & warnings |
| `GET` | `/api/forecast/{station_id}` | `mode` (`real`) | Open-Meteo / ECMWF NWP horizons (`t+1h` to `t+24h`) |
| `GET` | `/api/history/{station_id}` | `days` (`1`–`90`) | Recent hourly time series in `Asia/Kolkata` |
| `GET` | `/api/psychrometrics/{station_id}` | `mode` (`ai` \| `real`) | ASHRAE 55 envelope, RH curves & live state point |
| `GET` | `/api/campus/buildings` | — | GeoJSON FeatureCollection of 26 campus precincts |
| `GET` | `/api/campus/building/{building_id}` | `mode` (`ai` \| `real`) | Single-building morphology, `ΔT` drivers & HVAC |
| `GET` | `/api/campus/microclimate/current` | `mode` (`ai` \| `literature`) | Downscaled microclimate across all 26 buildings |
| `GET` | `/api/campus/ac-inventory` | `scenario` (`dynamic` \| `peak` \| `nominal` \| `reduced` \| `zero`) | Campus-wide HVAC capacity, `Q_reject` & `q_anthro` |
| `GET` | `/api/campus/building/{building_id}/ac-profile` | `scenario` | Granular HVAC equipment & heat rejection for one building |
| `GET` | `/api/campus/heatwave` | `scenario_type` | Extreme IMD heat-wave stress test across campus |
| `GET` | `/api/campus/vulnerability` | — | Campus-wide Heat Vulnerability Index (HVI) profile |
| `POST` | `/api/calculate` | JSON body (`temperature_c`, `relative_humidity_pct`) | On-demand thermodynamic & alert evaluation |

---

## Future Scope & Acknowledgements

- **Daytime Calibration via Landsat 8/9 LST:** Calibrate daytime `β` weights directly against Landsat 8/9 Land Surface Temperature (`30 m`) over IIT Kharagpur to overcome coastal sea-breeze confounding in Hong Kong daytime `T_max`.
- **Surface Interaction Terms:** Add explicit canyon multiple-reflection (`albedo × SVF`) and anthropogenic canyon-trapping (`q_anthro × SVF`) cross-terms.
- **Ground-Truth Campus Validation:** Benchmark downscaled building temperatures and local `ΔT` against portable micro-weather loggers deployed across academic blocks and hostels.

**Acknowledgements:** Supervised by **Prof. Chirodeep Bakli** (IIT Kharagpur). Powered by open meteorological and Earth observation datasets from **Open-Meteo**, **MET Norway**, **Hong Kong Observatory (HKO)**, **OpenStreetMap**, **Copernicus Sentinel-2**, **ESA WorldCover**, and **Google Research Open Buildings**.
