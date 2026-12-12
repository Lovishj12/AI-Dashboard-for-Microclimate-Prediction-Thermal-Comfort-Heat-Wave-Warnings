import React, { useState, useEffect, useMemo, useCallback } from 'react';
import PsychrometricChart from './components/PsychrometricChart';
import TrendChart from './components/TrendChart';
import CampusMap from './components/CampusMap';
import BuildingInspector from './components/BuildingInspector';
import CampusRiskRanking from './components/CampusRiskRanking';
import CampusACInventoryPanel from './components/CampusACInventoryPanel';
import ModeComparisonPanel from './components/ModeComparisonPanel';
import { computeAirState } from './utils/psychrometrics';

import { API_BASE } from './config';

export default function App() {
  const [selectedStation, setSelectedStation] = useState('kharagpur');
  const [selectedBuildingId, setSelectedBuildingId] = useState('nalanda_complex');
  
  // Persistent Global Downscaling Mode Switch: 'ai' (AI Downscaling Coefficients) vs 'real' (Literature Constants)
  const [dataMode, setDataMode] = useState(() => {
    return localStorage.getItem('btp_data_mode') || 'ai';
  });

  const [currentData, setCurrentData] = useState(null);
  const [forecastData, setForecastData] = useState(null);
  const [historyData, setHistoryData] = useState(null);
  const [psychroData, setPsychroData] = useState(null);
  const [campusMicroclimate, setCampusMicroclimate] = useState(null);
  const [loading, setLoading] = useState(true);

  // Synchronize localStorage when dataMode changes
  const handleModeSwitch = (newMode) => {
    setDataMode(newMode);
    localStorage.setItem('btp_data_mode', newMode);
  };

  // Psychrometric Chart Reactive Slider State
  const [psychroTemp, setPsychroTemp] = useState(38.0);
  const [psychroRH, setPsychroRH] = useState(45.0);

  // Custom Calculator State
  const [calcTemp, setCalcTemp] = useState(42.0);
  const [calcRH, setCalcRH] = useState(40.0);
  const [calcResult, setCalcResult] = useState(null);
  const [calcLoading, setCalcLoading] = useState(false);

  // Compute reactive psychrometric state in real-time whenever psychroTemp or psychroRH changes
  const activePsychroState = useMemo(() => {
    return computeAirState(psychroTemp, psychroRH);
  }, [psychroTemp, psychroRH]);

  // Fetch campus microclimate for ranking table
  useEffect(() => {
    fetch(`${API_BASE}/campus/microclimate/current?mode=${dataMode}`)
      .then((res) => res.json())
      .then((data) => setCampusMicroclimate(data))
      .catch((err) => console.error('Error fetching campus microclimate for ranking:', err));
  }, [dataMode]);

  // Fetch station telemetry and visualizer data for IIT Kharagpur
  useEffect(() => {
    setLoading(true);

    Promise.allSettled([
      fetch(`${API_BASE}/current/kharagpur?mode=${dataMode}`).then((r) => r.ok ? r.json() : Promise.reject(r.status)),
      fetch(`${API_BASE}/forecast/kharagpur?mode=real`).then((r) => r.ok ? r.json() : Promise.reject(r.status)),
      fetch(`${API_BASE}/history/kharagpur?days=3`).then((r) => r.ok ? r.json() : Promise.reject(r.status)),
      fetch(`${API_BASE}/psychrometrics/kharagpur?mode=${dataMode}`).then((r) => r.ok ? r.json() : Promise.reject(r.status)),
    ])
      .then(([currentRes, forecastRes, historyRes, psychroRes]) => {
        if (currentRes.status === 'fulfilled') {
          const current = currentRes.value;
          setCurrentData(current);
          if (current?.status?.thermodynamic_state) {
            const liveT = current.status.thermodynamic_state.temperature_c;
            const liveRH = current.status.thermodynamic_state.relative_humidity_pct;
            setPsychroTemp(liveT);
            setPsychroRH(liveRH);
          }
        }
        if (forecastRes.status === 'fulfilled') setForecastData(forecastRes.value);
        if (historyRes.status === 'fulfilled') setHistoryData(historyRes.value);
        if (psychroRes.status === 'fulfilled') setPsychroData(psychroRes.value);
        setLoading(false);
      })
      .catch((err) => {
        console.error('Error loading dashboard data for IIT Kharagpur:', err);
        setLoading(false);
      });
  }, [dataMode]);

  // Synchronize Psychrometric state back to live Kharagpur telemetry
  const handleResetToLive = useCallback(() => {
    if (currentData?.status?.thermodynamic_state) {
      setPsychroTemp(currentData.status.thermodynamic_state.temperature_c);
      setPsychroRH(currentData.status.thermodynamic_state.relative_humidity_pct);
    }
  }, [currentData]);

  // Handle Interactive Calculator Submission
  const handleCalculate = () => {
    setCalcLoading(true);
    fetch(`${API_BASE}/calculate`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        temperature_c: parseFloat(calcTemp),
        relative_humidity_pct: parseFloat(calcRH),
        location_key: 'kharagpur',
      }),
    })
      .then((res) => res.json())
      .then((data) => {
        setCalcResult(data);
        setCalcLoading(false);
      })
      .catch((err) => {
        console.error('Calculation error:', err);
        setCalcLoading(false);
      });
  };

  useEffect(() => {
    handleCalculate();
  }, []);

  const statusObj = currentData?.status;
  const thermo = statusObj?.thermodynamic_state;
  const overallColor = statusObj?.overall_color || '#10b981';

  return (
    <div>
      {/* Header */}
      <header className="app-header">
        <div className="header-title-group">
          <div>
            <h1 style={{ fontSize: '1.25rem', fontWeight: 800, color: '#f8fafc' }}>
              IIT Kharagpur Microclimate & Thermal Risk Dashboard
            </h1>
            <p style={{ fontSize: '0.82rem', color: '#94a3b8' }}>
              Bachelor Thesis Project (BTP) — Supervisor: Prof. Chirodeep Bakli | Campus Domain: 22.3149°N, 87.3105°E
            </p>
          </div>
          <span className="badge-tag">AI-POWERED</span>
        </div>

        <div style={{ display: 'flex', alignItems: 'center', flexWrap: 'wrap', gap: '0.8rem' }}>
          {/* Downscaling Coefficients Mode Switcher */}
          <div
            style={{
              display: 'flex',
              alignItems: 'center',
              background: '#070b14',
              padding: '4px',
              borderRadius: '10px',
              border: '1px solid rgba(255, 255, 255, 0.12)',
              boxShadow: '0 4px 12px rgba(0, 0, 0, 0.4)',
            }}
          >
            <button
              onClick={() => handleModeSwitch('ai')}
              title="Predicts building-specific downscaling coefficients dynamically via AI morphology regressor"
              style={{
                display: 'flex',
                alignItems: 'center',
                gap: '6px',
                padding: '6px 14px',
                borderRadius: '7px',
                fontSize: '0.78rem',
                fontWeight: 700,
                cursor: 'pointer',
                transition: 'all 0.2s ease',
                border: 'none',
                background: dataMode === 'ai' ? 'linear-gradient(135deg, #0ea5e9, #0284c7)' : 'transparent',
                color: dataMode === 'ai' ? '#ffffff' : '#94a3b8',
                boxShadow: dataMode === 'ai' ? '0 2px 8px rgba(14, 165, 233, 0.4)' : 'none',
              }}
            >
              <span>🤖</span>
              <span>AI Coefficients Mode</span>
            </button>
            <button
              onClick={() => handleModeSwitch('real')}
              title="Applies fixed empirical microclimate coefficients from published UHI literature (Santamouris/Oke)"
              style={{
                display: 'flex',
                alignItems: 'center',
                gap: '6px',
                padding: '6px 14px',
                borderRadius: '7px',
                fontSize: '0.78rem',
                fontWeight: 700,
                cursor: 'pointer',
                transition: 'all 0.2s ease',
                border: 'none',
                background: dataMode === 'real' ? 'linear-gradient(135deg, #10b981, #059669)' : 'transparent',
                color: dataMode === 'real' ? '#ffffff' : '#94a3b8',
                boxShadow: dataMode === 'real' ? '0 2px 8px rgba(16, 185, 129, 0.4)' : 'none',
              }}
            >
              <span
                style={{
                  width: '8px',
                  height: '8px',
                  borderRadius: '50%',
                  background: dataMode === 'real' ? '#ffffff' : '#10b981',
                  boxShadow: dataMode === 'real' ? '0 0 8px #ffffff' : 'none',
                  display: 'inline-block',
                }}
              ></span>
              <span>Literature Coefficients Mode</span>
            </button>
          </div>

          <div style={{
            background: 'rgba(56, 189, 248, 0.08)',
            border: '1px solid rgba(56, 189, 248, 0.25)',
            borderRadius: '8px',
            padding: '5px 12px',
            display: 'flex',
            alignItems: 'center',
            gap: '8px'
          }}>
            <span style={{ fontSize: '1rem' }}>📍</span>
            <div>
              <div style={{ fontSize: '0.68rem', color: '#94a3b8', textTransform: 'uppercase', letterSpacing: '0.5px' }}>Location Domain</div>
              <div style={{ fontSize: '0.82rem', fontWeight: 700, color: '#38bdf8' }}>IIT Kharagpur (22.3149°N, 87.3105°E)</div>
            </div>
          </div>
        </div>
      </header>

      {/* Provenance & Downscaling Coefficient Architecture Banner */}
      <div
        style={{
          background: dataMode === 'real' ? 'rgba(16, 185, 129, 0.08)' : 'rgba(14, 165, 233, 0.08)',
          borderBottom: `1px solid ${dataMode === 'real' ? 'rgba(16, 185, 129, 0.25)' : 'rgba(14, 165, 233, 0.25)'}`,
          padding: '0.45rem 2rem',
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'space-between',
          flexWrap: 'wrap',
          gap: '1rem',
          fontSize: '0.78rem',
        }}
      >
        <div style={{ display: 'flex', alignItems: 'center', gap: '0.8rem' }}>
          <span
            style={{
              padding: '2px 8px',
              borderRadius: '4px',
              fontSize: '0.68rem',
              fontWeight: 800,
              textTransform: 'uppercase',
              background: dataMode === 'real' ? '#10b981' : '#0ea5e9',
              color: '#ffffff',
            }}
          >
            {dataMode === 'real' ? 'LITERATURE COEFFICIENTS ACTIVE' : 'AI COEFFICIENT MODEL ACTIVE'}
          </span>
          <span style={{ color: '#cbd5e1' }}>
            <strong>Regional Baseline (Identical for Both Modes): </strong>{currentData?.source_name || 'Open-Meteo High-Resolution (1.1 km) & IMD Synoptic Net'} • 
            <span style={{ color: '#94a3b8', marginLeft: '6px' }}>
              Downscaling Methodology: {dataMode === 'real' ? 'Fixed Empirical Constants (Santamouris & Oke)' : 'Computational ML Regressor (Building Morphology & Canyon Micro-Advection)'}
            </span>
          </span>
        </div>

        <div style={{ display: 'flex', alignItems: 'center', gap: '1rem', color: '#94a3b8', fontSize: '0.74rem' }}>
          <span>Regional Grid: <strong style={{ color: '#f8fafc' }}>1.1 km</strong></span>
          <span>Downscaling Resolution: <strong style={{ color: '#38bdf8' }}>10-30m Building Precincts</strong></span>
        </div>
      </div>

      {/* Main Container */}
      <main className="dashboard-container">
        {/* Real-time synthesized early warning alert banner */}
        {statusObj && (
          <div
            className="warning-banner glass-panel"
            style={{
              borderColor: overallColor,
              background: `linear-gradient(90deg, rgba(17, 24, 39, 0.95), ${overallColor}22)`,
            }}
          >
            <div className="banner-content">
              <div style={{ display: 'flex', alignItems: 'center', gap: '0.6rem' }}>
                <span
                  style={{
                    width: 12,
                    height: 12,
                    borderRadius: '50%',
                    backgroundColor: overallColor,
                    boxShadow: `0 0 10px ${overallColor}`,
                  }}
                ></span>
                <h2>{statusObj.overall_level}</h2>
              </div>
              <p>
                {statusObj.explainability.primary_triggers.join(' | ')}
              </p>
            </div>
            <div style={{ textAlign: 'right' }}>
              <div style={{ fontSize: '0.78rem', color: '#94a3b8' }}>Dominant Risk Factor</div>
              <div style={{ fontSize: '1.05rem', fontWeight: 700, color: '#f8fafc' }}>
                {statusObj.explainability.dominant_risk_factor}
              </div>
            </div>
          </div>
        )}

        {/* Core Environmental Telemetry Cards */}
        {thermo && (
          <div className="metrics-grid">
            <div className="metric-card glass-panel">
              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                <span className="metric-label">Dry-Bulb Temp (T_db)</span>
                <span style={{ fontSize: '0.65rem', fontWeight: 800, padding: '2px 6px', borderRadius: '4px', background: dataMode === 'real' ? 'rgba(16, 185, 129, 0.2)' : 'rgba(14, 165, 233, 0.2)', color: dataMode === 'real' ? '#10b981' : '#38bdf8' }}>
                  OBSERVED (REGIONAL BASELINE)
                </span>
              </div>
              <span className="metric-value">{thermo.temperature_c}°C</span>
              <span className="metric-sub">Ambient air at 2m height</span>
            </div>

            <div className="metric-card glass-panel">
              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                <span className="metric-label">Relative Humidity</span>
                <span style={{ fontSize: '0.65rem', fontWeight: 800, padding: '2px 6px', borderRadius: '4px', background: dataMode === 'real' ? 'rgba(16, 185, 129, 0.2)' : 'rgba(14, 165, 233, 0.2)', color: dataMode === 'real' ? '#10b981' : '#38bdf8' }}>
                  OBSERVED (REGIONAL BASELINE)
                </span>
              </div>
              <span className="metric-value">{thermo.relative_humidity_pct}%</span>
              <span className="metric-sub">Moisture fraction</span>
            </div>

            <div className="metric-card glass-panel">
              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                <span className="metric-label">Wet-Bulb Temp (T_wb)</span>
                <span style={{ fontSize: '0.65rem', fontWeight: 800, padding: '2px 6px', borderRadius: '4px', background: 'rgba(6, 182, 212, 0.2)', color: '#06b6d4' }}>
                  CALCULATED
                </span>
              </div>
              <span className="metric-value" style={{ color: thermo.wet_bulb_c >= 30 ? '#ef4444' : '#06b6d4' }}>
                {thermo.wet_bulb_c}°C
              </span>
              <span className="metric-sub">Stull (2011) Evaporative Limit</span>
            </div>

            <div className="metric-card glass-panel">
              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                <span className="metric-label">NOAA Heat Index</span>
                <span style={{ fontSize: '0.65rem', fontWeight: 800, padding: '2px 6px', borderRadius: '4px', background: 'rgba(245, 158, 11, 0.2)', color: '#f59e0b' }}>
                  CALCULATED
                </span>
              </div>
              <span className="metric-value" style={{ color: thermo.heat_index_c >= 39 ? '#ef4444' : '#f59e0b' }}>
                {thermo.heat_index_c}°C
              </span>
              <span className="metric-sub">Rothfusz Apparent Heat</span>
            </div>

            <div className="metric-card glass-panel">
              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                <span className="metric-label">Simplified WBGT</span>
                <span style={{ fontSize: '0.65rem', fontWeight: 800, padding: '2px 6px', borderRadius: '4px', background: 'rgba(59, 130, 246, 0.2)', color: '#60a5fa' }}>
                  CALCULATED
                </span>
              </div>
              <span className="metric-value">{thermo.swbgt_c}°C</span>
              <span className="metric-sub">BoM Outdoor Heat Stress</span>
            </div>

            <div className="metric-card glass-panel">
              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                <span className="metric-label">Humidity Ratio (W)</span>
                <span style={{ fontSize: '0.65rem', fontWeight: 800, padding: '2px 6px', borderRadius: '4px', background: 'rgba(168, 85, 247, 0.2)', color: '#c084fc' }}>
                  CALCULATED
                </span>
              </div>
              <span className="metric-value">{thermo.humidity_ratio_g_kg} g/kg</span>
              <span className="metric-sub">ASHRAE Psychrometrics</span>
            </div>
          </div>
        )}

        {/* Downscaling Coefficient Architecture Mode Banner */}
        <section
          className="glass-panel"
          style={{
            marginBottom: '1.5rem',
            padding: '1.1rem 1.4rem',
            borderRadius: '12px',
            border: dataMode === 'ai'
              ? '1px solid rgba(56, 189, 248, 0.4)'
              : '1px solid rgba(16, 185, 129, 0.4)',
            background: dataMode === 'ai'
              ? 'linear-gradient(135deg, rgba(14, 165, 233, 0.08), rgba(15, 23, 42, 0.85))'
              : 'linear-gradient(135deg, rgba(16, 185, 129, 0.08), rgba(15, 23, 42, 0.85))',
          }}
        >
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: '1rem' }}>
            <div>
              <div style={{ display: 'flex', alignItems: 'center', gap: '0.6rem', marginBottom: '0.3rem' }}>
                <span style={{ fontSize: '1.2rem' }}>{dataMode === 'ai' ? '🤖' : '📚'}</span>
                <h3 style={{ fontSize: '1.05rem', fontWeight: 800, color: '#f8fafc', margin: 0 }}>
                  Active Downscaling Mode: {dataMode === 'ai' ? 'AI-Trained Building Coefficient Regressor' : 'Empirical Literature Constants'}
                </h3>
                <span
                  style={{
                    fontSize: '0.72rem',
                    fontWeight: 700,
                    padding: '2px 8px',
                    borderRadius: '4px',
                    backgroundColor: dataMode === 'ai' ? 'rgba(56, 189, 248, 0.2)' : 'rgba(16, 185, 129, 0.2)',
                    color: dataMode === 'ai' ? '#38bdf8' : '#10b981',
                    border: dataMode === 'ai' ? '1px solid rgba(56, 189, 248, 0.4)' : '1px solid rgba(16, 185, 129, 0.4)',
                  }}
                >
                  {dataMode === 'ai' ? 'AI COEFFICIENT PREDICTION' : 'LITERATURE CONSTANTS'}
                </span>
              </div>
              <p style={{ fontSize: '0.84rem', color: '#94a3b8', margin: 0, maxWidth: '850px' }}>
                {dataMode === 'ai'
                  ? 'Building-specific downscaling coefficients (β_albedo, β_veg, β_imp, β_svf) are predicted dynamically by an AI multi-output regressor trained on urban morphology physics, canyon geometry (H/W), and localized thermal regimes.'
                  : 'Standard urban microclimate empirical coefficients from published literature: Oke (1988), Santamouris et al. (2014) UHI framework, and Bowler et al. (2010) greening studies.'}
              </p>
            </div>
            <div
              style={{
                display: 'flex',
                gap: '1rem',
                background: 'rgba(0, 0, 0, 0.35)',
                padding: '0.5rem 1rem',
                borderRadius: '8px',
                border: '1px solid rgba(255, 255, 255, 0.08)',
                fontSize: '0.78rem',
              }}
            >
              <div>
                <span style={{ color: '#64748b', display: 'block' }}>Regional Baseline</span>
                <strong style={{ color: '#10b981' }}>Live Synoptic API (Shared)</strong>
              </div>
              <div style={{ borderLeft: '1px solid rgba(255,255,255,0.1)', paddingLeft: '1rem' }}>
                <span style={{ color: '#64748b', display: 'block' }}>Coefficient Source</span>
                <strong style={{ color: dataMode === 'ai' ? '#38bdf8' : '#fbbf24' }}>
                  {dataMode === 'ai' ? 'ML Regressor Model' : 'Fixed Published Tables'}
                </strong>
              </div>
            </div>
          </div>
        </section>

        {/* IIT Kharagpur Campus Spatial Microclimate Map & Inspector */}
        <section style={{ marginBottom: '1.5rem' }}>
          <CampusMap
            selectedBuildingId={selectedBuildingId}
            onSelectBuilding={(id) => setSelectedBuildingId(id)}
            mode={dataMode}
          />

          <BuildingInspector
            buildingId={selectedBuildingId}
            mode={dataMode}
            onClose={() => setSelectedBuildingId(null)}
          />

          <CampusRiskRanking
            buildings={campusMicroclimate?.buildings}
            selectedBuildingId={selectedBuildingId}
            onSelectBuilding={(id) => setSelectedBuildingId(id)}
          />

          <CampusACInventoryPanel
            selectedBuildingId={selectedBuildingId}
            onSelectBuilding={(id) => setSelectedBuildingId(id)}
          />
        </section>

        {/* Side-by-Side Visual Comparison: AI Coefficients vs. Literature Constants */}
        <ModeComparisonPanel activeMode={dataMode} />

        {/* 2-Column Scientific Visualizers Grid */}
        <div className="charts-grid">
          {/* Interactive Psychrometric Chart */}
          <div className="chart-panel glass-panel">
            <div className="section-header">
              <div>
                <h3 className="section-title">Interactive Psychrometric Chart</h3>
                <p style={{ fontSize: '0.82rem', color: '#94a3b8' }}>
                  Carrier / ASHRAE coordinates at standard atmospheric pressure (1013.25 hPa)
                </p>
              </div>
            </div>
            <PsychrometricChart
              psychroData={psychroData}
              currentPoint={psychroData?.current_point}
              activeState={activePsychroState}
              sliderTemp={psychroTemp}
              sliderRH={psychroRH}
              onTempChange={(newT) => {
                setPsychroTemp(newT);
                setCalcTemp(newT);
              }}
              onRHChange={(newRH) => {
                setPsychroRH(newRH);
                setCalcRH(newRH);
              }}
              onResetToLive={() => {
                handleResetToLive();
                if (currentData?.status?.thermodynamic_state) {
                  setCalcTemp(currentData.status.thermodynamic_state.temperature_c);
                  setCalcRH(currentData.status.thermodynamic_state.relative_humidity_pct);
                }
              }}
            />
          </div>

          {/* Temporal Trends */}
          <div className="chart-panel glass-panel">
            <div className="section-header">
              <div>
                <h3 className="section-title">72-Hour Microclimate Diurnal Trajectory</h3>
                <p style={{ fontSize: '0.82rem', color: '#94a3b8' }}>
                  Concurrent evolution of Dry-Bulb, NOAA Heat Index, and Wet-Bulb
                </p>
              </div>
            </div>
            <TrendChart
              series={historyData?.series}
              dataSource={historyData?.data_source}
              dataSourceLabel={historyData?.data_source_label}
              timezone={historyData?.timezone}
              startTimestamp={historyData?.start_timestamp}
              endTimestamp={historyData?.end_timestamp}
            />
          </div>
        </div>

        {/* Custom On-Demand Thermodynamic Calculator */}
        <section className="glass-panel" style={{ padding: '1.5rem' }}>
          <div className="section-header">
            <div>
              <h3 className="section-title">On-Demand Physical & Biometeorological Calculator</h3>
              <p style={{ fontSize: '0.82rem', color: '#94a3b8' }}>
                Interactive thesis demonstration tool to test arbitrary environmental states
              </p>
            </div>
          </div>

          <div className="calculator-panel">
            <div className="calc-input-group">
              <div className="calc-slider-group">
                <div className="calc-slider-header">
                  <span>Dry-Bulb Temperature: {calcTemp}°C</span>
                  <span style={{ color: '#94a3b8' }}>[0°C to 50°C]</span>
                </div>
                <input
                  type="range"
                  min="0"
                  max="50"
                  step="0.5"
                  value={calcTemp}
                  onChange={(e) => {
                    const val = parseFloat(e.target.value);
                    setCalcTemp(val);
                    setPsychroTemp(val);
                  }}
                />
              </div>

              <div className="calc-slider-group">
                <div className="calc-slider-header">
                  <span>Relative Humidity: {calcRH}%</span>
                  <span style={{ color: '#94a3b8' }}>[5% to 100%]</span>
                </div>
                <input
                  type="range"
                  min="5"
                  max="100"
                  step="1"
                  value={calcRH}
                  onChange={(e) => {
                    const val = parseFloat(e.target.value);
                    setCalcRH(val);
                    setPsychroRH(val);
                  }}
                />
              </div>

              <button className="btn-primary" onClick={handleCalculate} disabled={calcLoading}>
                {calcLoading ? 'Evaluating...' : 'Re-Evaluate Thermodynamic State'}
              </button>
            </div>

            {calcResult && (
              <div style={{ background: '#090e1a', padding: '1.25rem', borderRadius: '10px' }}>
                <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                  <span style={{ fontSize: '0.85rem', color: '#94a3b8' }}>Evaluated Warning Level</span>
                  <span
                    style={{
                      fontSize: '0.85rem',
                      fontWeight: 700,
                      padding: '0.2rem 0.6rem',
                      borderRadius: '4px',
                      backgroundColor: calcResult.overall_color,
                      color: '#ffffff',
                    }}
                  >
                    {calcResult.overall_level}
                  </span>
                </div>

                <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '0.75rem', marginTop: '1rem' }}>
                  <div>
                    <span style={{ fontSize: '0.75rem', color: '#64748b' }}>Heat Index</span>
                    <div style={{ fontSize: '1.2rem', fontWeight: 700 }}>
                      {calcResult.thermodynamic_state.heat_index_c}°C
                    </div>
                  </div>
                  <div>
                    <span style={{ fontSize: '0.75rem', color: '#64748b' }}>Wet-Bulb (Twb)</span>
                    <div style={{ fontSize: '1.2rem', fontWeight: 700 }}>
                      {calcResult.thermodynamic_state.wet_bulb_c}°C
                    </div>
                  </div>
                  <div>
                    <span style={{ fontSize: '0.75rem', color: '#64748b' }}>Dew Point (Tdp)</span>
                    <div style={{ fontSize: '1.2rem', fontWeight: 700 }}>
                      {calcResult.thermodynamic_state.dew_point_c}°C
                    </div>
                  </div>
                  <div>
                    <span style={{ fontSize: '0.75rem', color: '#64748b' }}>Simplified WBGT</span>
                    <div style={{ fontSize: '1.2rem', fontWeight: 700 }}>
                      {calcResult.thermodynamic_state.swbgt_c}°C
                    </div>
                  </div>
                </div>

                <div style={{ marginTop: '0.8rem', fontSize: '0.8rem', color: '#94a3b8' }}>
                  <strong>Trigger Rationale: </strong>
                  {calcResult.explainability.primary_triggers[0]}
                </div>
              </div>
            )}
          </div>
        </section>

        {/* Methodology & Standards Reference Table */}
        <section className="audit-drawer glass-panel">
          <h3 style={{ fontSize: '1.05rem', fontWeight: 700, color: '#f8fafc', marginBottom: '0.5rem' }}>
            Scientific Methodology & Threshold Standards
          </h3>
          <p>
            This system enforces published thermodynamic equations and official biometeorological alert guidelines.
            Forecasts are generated by strictly evaluating physically grounded champion regressors.
          </p>

          <table className="audit-table">
            <thead>
              <tr>
                <th>Standard / Index</th>
                <th>Source Citation</th>
                <th>Key Equations / Critical Action Thresholds</th>
              </tr>
            </thead>
            <tbody>
              <tr>
                <td>IMD Heat Wave</td>
                <td>India Meteorological Department</td>
                <td>Plains base T_max ≥ 40°C; Departure ≥ +4.5°C (Heat Wave), Departure &gt; +6.4°C (Severe Heat Wave)</td>
              </tr>
              <tr>
                <td>NOAA Heat Index</td>
                <td>Rothfusz (1990), NWS SR 90-23</td>
                <td>Caution (27-32°C), Extreme Caution (32-39°C), Danger (39-51°C), Extreme Danger (≥51°C)</td>
              </tr>
              <tr>
                <td>Wet-Bulb Limit</td>
                <td>Stull (2011), J. Appl. Meteorol.</td>
                <td>Twb ≥ 30°C: Severe impairment; Twb ≥ 35°C: Theoretical upper threshold for human survivability</td>
              </tr>
              <tr>
                <td>Simplified WBGT</td>
                <td>Australian Bureau of Meteorology</td>
                <td>sWBGT = 0.567·T_db + 0.393·e_a + 3.94; ISO 7243 action threshold at 32.2°C</td>
              </tr>
            </tbody>
          </table>
        </section>
      </main>
    </div>
  );
}
