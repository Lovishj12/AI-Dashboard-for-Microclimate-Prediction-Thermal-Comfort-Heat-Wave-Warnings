import React, { useState, useEffect, useMemo, useCallback } from 'react';
import { MapPin, Thermometer, Droplets, Wind, Sun, AlertTriangle, CheckCircle2 } from 'lucide-react';
import TrendChart from './components/TrendChart';
import PsychrometricChart from './components/PsychrometricChart';
import CampusMap from './components/CampusMap';
import BuildingInspector from './components/BuildingInspector';
import CampusRiskRanking from './components/CampusRiskRanking';
import CampusACInventoryPanel from './components/CampusACInventoryPanel';
import ModeComparisonPanel from './components/ModeComparisonPanel';
import { computeAirState } from './utils/psychrometrics';
import { API_BASE } from './config';

export function App() {
  const [selectedBuildingId, setSelectedBuildingId] = useState('nalanda_complex');

  // Persistent Global Downscaling Mode Switch: 'ai' (HKO Transfer Weights) vs 'real' (Literature Constants)
  const [dataMode, setDataMode] = useState(() => {
    return localStorage.getItem('btp_data_mode') || 'ai';
  });

  // Global HVAC Scenario selector ('dynamic', 'peak', 'nominal', 'reduced', 'zero')
  const [hvacScenario, setHvacScenario] = useState('dynamic');

  // Active analytical tab below the hero map
  const [activeTab, setActiveTab] = useState('ranking');

  const [currentData, setCurrentData] = useState(null);
  const [forecastData, setForecastData] = useState(null);
  const [historyData, setHistoryData] = useState(null);
  const [psychroData, setPsychroData] = useState(null);
  const [campusMicroclimate, setCampusMicroclimate] = useState(null);
  const [loading, setLoading] = useState(true);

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
      fetch(`${API_BASE}/current/kharagpur?mode=${dataMode}`).then((r) => (r.ok ? r.json() : Promise.reject(r.status))),
      fetch(`${API_BASE}/forecast/kharagpur?mode=real`).then((r) => (r.ok ? r.json() : Promise.reject(r.status))),
      fetch(`${API_BASE}/history/kharagpur?days=3`).then((r) => (r.ok ? r.json() : Promise.reject(r.status))),
      fetch(`${API_BASE}/psychrometrics/kharagpur?mode=${dataMode}`).then((r) => (r.ok ? r.json() : Promise.reject(r.status))),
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

  const handleResetToLive = useCallback(() => {
    if (currentData?.status?.thermodynamic_state) {
      setPsychroTemp(currentData.status.thermodynamic_state.temperature_c);
      setPsychroRH(currentData.status.thermodynamic_state.relative_humidity_pct);
    }
  }, [currentData]);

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
  const alertLevel = statusObj?.overall_level || 'NORMAL';
  const isAlertActive = alertLevel !== 'NORMAL';

  return (
    <div style={{ minHeight: '100vh', display: 'flex', flexDirection: 'column' }}>
      {/* Slim Top Command Strip */}
      <header className="command-bar">
        {/* Brand & Location */}
        <div style={{ display: 'flex', alignItems: 'center', gap: '0.75rem', flexWrap: 'wrap' }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: '0.45rem' }}>
            <MapPin size={16} strokeWidth={1.85} color="#18181B" />
            <h1 style={{ fontSize: '15px', fontWeight: 700, letterSpacing: '-0.02em', color: 'var(--ink-primary)' }}>
              IIT Kharagpur Microclimate Observatory
            </h1>
          </div>
          <span
            className="mono-num"
            style={{
              fontSize: '11px',
              color: 'var(--ink-muted)',
              borderLeft: '1px solid var(--border-hairline)',
              paddingLeft: '0.65rem',
            }}
          >
            22.3149°N, 87.3105°E
          </span>
        </div>

        {/* Live Regional Weather Pill */}
        {loading && !thermo ? (
          <div className="skeleton" style={{ width: '280px', height: '30px' }} />
        ) : (
          thermo && (
            <div
              className="mono-num"
              style={{
                display: 'inline-flex',
                alignItems: 'center',
                gap: '0.85rem',
                background: 'var(--bg-canvas)',
                border: '1px solid var(--border-hairline)',
                borderRadius: '8px',
                padding: '0.32rem 0.75rem',
                fontSize: '12px',
                color: 'var(--ink-primary)',
                flexWrap: 'wrap',
              }}
            >
              <span style={{ display: 'inline-flex', alignItems: 'center', gap: '4px' }} title="Live Regional Dry-Bulb Temp">
                <Thermometer size={13} strokeWidth={1.75} color="#D97706" />
                <strong>{thermo.temperature_c}°C</strong>
              </span>
              <span style={{ display: 'inline-flex', alignItems: 'center', gap: '4px' }} title="Relative Humidity">
                <Droplets size={13} strokeWidth={1.75} color="#0F766E" />
                <span>{thermo.relative_humidity_pct}%</span>
              </span>
              <span style={{ display: 'inline-flex', alignItems: 'center', gap: '4px' }} title="Wind Speed">
                <Wind size={13} strokeWidth={1.75} color="#52524E" />
                <span>{currentData?.wind_speed_ms ?? 2.0} m/s</span>
              </span>
              <span style={{ display: 'inline-flex', alignItems: 'center', gap: '4px' }} title="Direct Normal Irradiance">
                <Sun size={13} strokeWidth={1.75} color="#D97706" />
                <span>{currentData?.solar_radiation_wm2 ?? 0} W/m²</span>
              </span>
            </div>
          )
        )}

        {/* Controls: Model Mode + HVAC Scenario + Heat-Wave Pill */}
        <div style={{ display: 'flex', alignItems: 'center', gap: '0.65rem', flexWrap: 'wrap' }}>
          {/* Model Mode Segmented Pill */}
          <div className="segmented-group" title="Switch downscaling coefficients">
            <button
              onClick={() => handleModeSwitch('ai')}
              className={`segmented-btn ${dataMode === 'ai' ? 'active' : ''}`}
            >
              AI Mode
            </button>
            <button
              onClick={() => handleModeSwitch('real')}
              className={`segmented-btn ${dataMode === 'real' ? 'active' : ''}`}
            >
              Literature
            </button>
          </div>

          {/* HVAC Scenario Selector */}
          <div className="segmented-group" title="HVAC Waste-Heat Operating Scenario">
            {['dynamic', 'peak', 'nominal', 'reduced', 'zero'].map((sc) => (
              <button
                key={sc}
                onClick={() => setHvacScenario(sc)}
                className={`segmented-btn ${hvacScenario === sc ? 'active' : ''}`}
                style={{ textTransform: 'capitalize', padding: '0.32rem 0.5rem' }}
              >
                {sc}
              </button>
            ))}
          </div>

          {/* Subtle Heat-Wave Advisory Badge */}
          {statusObj && (
            <div
              title={statusObj.explainability?.primary_triggers?.join(' | ')}
              style={{
                display: 'inline-flex',
                alignItems: 'center',
                gap: '5px',
                padding: '0.3rem 0.65rem',
                borderRadius: '999px',
                fontSize: '11.5px',
                fontWeight: 700,
                background: isAlertActive
                  ? alertLevel.includes('DANGER') || alertLevel.includes('CRITICAL')
                    ? '#FEE2E2'
                    : '#FEF3C7'
                  : '#CCFBF1',
                color: isAlertActive
                  ? alertLevel.includes('DANGER') || alertLevel.includes('CRITICAL')
                    ? '#991B1B'
                    : '#B45309'
                  : '#0F766E',
                border: `1px solid ${
                  isAlertActive
                    ? alertLevel.includes('DANGER') || alertLevel.includes('CRITICAL')
                      ? '#FCA5A5'
                      : '#FCD34D'
                    : '#5EEAD4'
                }`,
              }}
            >
              {isAlertActive ? <AlertTriangle size={13} strokeWidth={2} /> : <CheckCircle2 size={13} strokeWidth={2} />}
              <span>{alertLevel}</span>
            </div>
          )}
        </div>
      </header>

      {/* Main Content Container */}
      <main
        style={{
          width: '100%',
          maxWidth: '1560px',
          margin: '0 auto',
          padding: '1rem 1.25rem 3rem 1.25rem',
          display: 'flex',
          flexDirection: 'column',
          gap: '1.25rem',
        }}
      >
        {/* Observed & Calculated Atmospheric Metrics Strip */}
        {thermo && (
          <section
            style={{
              display: 'grid',
              gridTemplateColumns: 'repeat(auto-fit, minmax(195px, 1fr))',
              gap: '0.75rem',
            }}
          >
            {[
              {
                label: 'Dry-Bulb Temp (T_DB)',
                badge: 'OBSERVED (REGIONAL BASELINE)',
                badgeBg: '#E0F2FE',
                badgeColor: '#0369A1',
                value: `${thermo.temperature_c}°C`,
                valColor: 'var(--ink-primary)',
                sub: 'Ambient air at 2m height',
              },
              {
                label: 'Relative Humidity (RH)',
                badge: 'OBSERVED (REGIONAL BASELINE)',
                badgeBg: '#E0F2FE',
                badgeColor: '#0369A1',
                value: `${thermo.relative_humidity_pct}%`,
                valColor: 'var(--ink-primary)',
                sub: 'Moisture fraction',
              },
              {
                label: 'Wet-Bulb Temp (T_WB)',
                badge: 'CALCULATED',
                badgeBg: '#CCFBF1',
                badgeColor: '#0F766E',
                value: `${thermo.wet_bulb_c}°C`,
                valColor: thermo.wet_bulb_c >= 30 ? '#991B1B' : '#0F766E',
                sub: 'Stull (2011) Evaporative Limit',
              },
              {
                label: 'NOAA Heat Index',
                badge: 'CALCULATED',
                badgeBg: '#FEF3C7',
                badgeColor: '#B45309',
                value: `${thermo.heat_index_c}°C`,
                valColor: thermo.heat_index_c >= 39 ? '#C2410C' : '#B45309',
                sub: 'Rothfusz Apparent Heat',
              },
              {
                label: 'Simplified WBGT',
                badge: 'CALCULATED',
                badgeBg: '#F3F4F6',
                badgeColor: '#374151',
                value: `${thermo.swbgt_c}°C`,
                valColor: 'var(--ink-primary)',
                sub: 'BoM Outdoor Heat Stress',
              },
              {
                label: 'Humidity Ratio (W)',
                badge: 'CALCULATED',
                badgeBg: '#F3E8FF',
                badgeColor: '#6B21A8',
                value: `${thermo.humidity_ratio_g_kg} g/kg`,
                valColor: 'var(--ink-primary)',
                sub: 'ASHRAE Psychrometrics',
              },
            ].map((card) => (
              <div
                key={card.label}
                className="paper-card"
                style={{
                  padding: '0.85rem 0.95rem',
                  display: 'flex',
                  flexDirection: 'column',
                  justifyContent: 'space-between',
                  gap: '0.35rem',
                }}
              >
                <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', gap: '0.4rem' }}>
                  <span className="micro-label" style={{ lineHeight: 1.3 }}>{card.label}</span>
                  <span
                    style={{
                      fontSize: '9.5px',
                      fontWeight: 700,
                      padding: '2px 5px',
                      borderRadius: '4px',
                      background: card.badgeBg,
                      color: card.badgeColor,
                      lineHeight: 1.2,
                      textAlign: 'right',
                      flexShrink: 0,
                      maxWidth: '110px',
                    }}
                  >
                    {card.badge}
                  </span>
                </div>
                <div className="mono-num" style={{ fontSize: '22px', fontWeight: 700, color: card.valColor, lineHeight: 1.15 }}>
                  {card.value}
                </div>
                <div style={{ fontSize: '11.5px', color: 'var(--ink-muted)' }}>{card.sub}</div>
              </div>
            ))}
          </section>
        )}

        {/* Hero Campus Map + Slide-Over Building Inspector */}
        <section style={{ position: 'relative', width: '100%' }}>
          <CampusMap
            selectedBuildingId={selectedBuildingId}
            onSelectBuilding={(id) => setSelectedBuildingId(id)}
            mode={dataMode}
          />
          <BuildingInspector
            buildingId={selectedBuildingId}
            mode={dataMode}
            hvacScenario={hvacScenario}
            onClose={() => setSelectedBuildingId(null)}
          />
        </section>

        {/* Analytical Workspace Tab Navigation */}
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: '0.75rem', borderBottom: '1px solid var(--border-hairline)', paddingBottom: '0.65rem' }}>
          <div className="segmented-group">
            {[
              { id: 'ranking', label: 'Precinct Rankings & HVAC' },
              { id: 'comparison', label: 'AI vs. Literature' },
              { id: 'psychrometrics', label: 'Psychrometrics & 72h Trends' },
              { id: 'forecast', label: 'NWP Forecast & Calculator' },
            ].map((tab) => (
              <button
                key={tab.id}
                onClick={() => setActiveTab(tab.id)}
                className={`segmented-btn ${activeTab === tab.id ? 'active' : ''}`}
              >
                {tab.label}
              </button>
            ))}
          </div>

          <div className="mono-num" style={{ fontSize: '11.5px', color: 'var(--ink-muted)' }}>
            Source: {currentData?.source_name || 'Open-Meteo High-Resolution'} • Active: {dataMode === 'ai' ? 'HK Cross-City Transfer' : 'Literature Constants'}
          </div>
        </div>

        {/* Tab 1: Precinct Rankings & HVAC */}
        {activeTab === 'ranking' && (
          <div style={{ display: 'flex', flexDirection: 'column', gap: '1.25rem' }}>
            <CampusRiskRanking
              buildings={campusMicroclimate?.buildings}
              selectedBuildingId={selectedBuildingId}
              onSelectBuilding={(id) => setSelectedBuildingId(id)}
            />
            <CampusACInventoryPanel
              selectedBuildingId={selectedBuildingId}
              onSelectBuilding={(id) => setSelectedBuildingId(id)}
              scenario={hvacScenario}
              onScenarioChange={setHvacScenario}
            />
          </div>
        )}

        {/* Tab 2: AI vs Literature Comparison */}
        {activeTab === 'comparison' && <ModeComparisonPanel activeMode={dataMode} />}

        {/* Tab 3: Psychrometrics & 72h Trends */}
        {activeTab === 'psychrometrics' && (
          <div className="charts-grid">
            <div className="paper-card" style={{ padding: '1.25rem' }}>
              <div style={{ marginBottom: '0.9rem' }}>
                <span className="micro-label">ASHRAE Standard 55</span>
                <h3 style={{ fontSize: '16px', fontWeight: 700, color: 'var(--ink-primary)', marginTop: '2px' }}>
                  Interactive Psychrometric Chart
                </h3>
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

            <div className="paper-card" style={{ padding: '1.25rem' }}>
              <div style={{ marginBottom: '0.9rem' }}>
                <span className="micro-label">Diurnal Trajectory</span>
                <h3 style={{ fontSize: '16px', fontWeight: 700, color: 'var(--ink-primary)', marginTop: '2px' }}>
                  72-Hour Microclimate Trajectory
                </h3>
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
        )}

        {/* Tab 4: Open-Meteo NWP Forecast, Calculator & Methodology */}
        {activeTab === 'forecast' && (
          <div style={{ display: 'flex', flexDirection: 'column', gap: '1.25rem' }}>
            {/* Open-Meteo NWP Forecast Strip */}
            {forecastData?.forecasts && (
              <section className="paper-card" style={{ padding: '1.25rem' }}>
                <div style={{ marginBottom: '0.9rem' }}>
                  <span className="micro-label">Open-Meteo / ECMWF NWP Outlook</span>
                  <h3 style={{ fontSize: '16px', fontWeight: 700, color: 'var(--ink-primary)', marginTop: '2px' }}>
                    Multi-Horizon Synoptic Forecast (No ML Temp Prediction)
                  </h3>
                </div>
                <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(210px, 1fr))', gap: '0.85rem' }}>
                  {Object.values(forecastData.forecasts).map((fc) => (
                    <div
                      key={fc.horizon_hours}
                      style={{
                        background: 'var(--bg-canvas)',
                        border: '1px solid var(--border-hairline)',
                        borderRadius: '8px',
                        padding: '0.85rem 1rem',
                      }}
                    >
                      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '0.35rem' }}>
                        <span className="mono-num" style={{ fontSize: '12px', fontWeight: 700, color: 'var(--ink-primary)' }}>
                          t+{fc.horizon_hours}h
                        </span>
                        <span
                          style={{
                            fontSize: '10.5px',
                            fontWeight: 700,
                            padding: '1px 6px',
                            borderRadius: '4px',
                            background: fc.heat_index_risk?.includes('Danger') ? '#FEE2E2' : '#CCFBF1',
                            color: fc.heat_index_risk?.includes('Danger') ? '#991B1B' : '#0F766E',
                          }}
                        >
                          {fc.heat_index_risk}
                        </span>
                      </div>
                      <div className="mono-num" style={{ fontSize: '20px', fontWeight: 700, color: 'var(--ink-primary)' }}>
                        {fc.predicted_temperature_c}°C
                      </div>
                      <div className="mono-num" style={{ fontSize: '11.5px', color: 'var(--ink-secondary)', marginTop: '0.25rem' }}>
                        RH: {fc.predicted_relative_humidity_pct}% • HI: {fc.heat_index_c}°C • Twb: {fc.wet_bulb_c}°C
                      </div>
                    </div>
                  ))}
                </div>
              </section>
            )}

            {/* Custom Thermodynamic Calculator */}
            <section className="paper-card" style={{ padding: '1.25rem' }}>
              <div style={{ marginBottom: '1rem' }}>
                <span className="micro-label">Interactive Simulator</span>
                <h3 style={{ fontSize: '16px', fontWeight: 700, color: 'var(--ink-primary)', marginTop: '2px' }}>
                  On-Demand Thermodynamic &amp; Biometeorological Calculator
                </h3>
              </div>

              <div className="calculator-grid">
                <div style={{ display: 'flex', flexDirection: 'column', gap: '1rem' }}>
                  <div>
                    <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: '12.5px', marginBottom: '0.3rem' }}>
                      <span style={{ fontWeight: 600 }}>Dry-Bulb Temperature</span>
                      <span className="mono-num" style={{ fontWeight: 700 }}>{calcTemp}°C</span>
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
                      style={{ width: '100%' }}
                    />
                  </div>

                  <div>
                    <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: '12.5px', marginBottom: '0.3rem' }}>
                      <span style={{ fontWeight: 600 }}>Relative Humidity</span>
                      <span className="mono-num" style={{ fontWeight: 700 }}>{calcRH}%</span>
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
                      style={{ width: '100%' }}
                    />
                  </div>

                  <button className="btn-ink" onClick={handleCalculate} disabled={calcLoading}>
                    {calcLoading ? 'Evaluating...' : 'Evaluate Thermodynamic State'}
                  </button>
                </div>

                {calcResult && (
                  <div style={{ background: 'var(--bg-canvas)', padding: '1rem', borderRadius: '8px', border: '1px solid var(--border-hairline)' }}>
                    <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                      <span className="micro-label">Evaluated Warning Level</span>
                      <span
                        style={{
                          fontSize: '11.5px',
                          fontWeight: 700,
                          padding: '2px 8px',
                          borderRadius: '4px',
                          backgroundColor: calcResult.overall_color,
                          color: '#FFFFFF',
                        }}
                      >
                        {calcResult.overall_level}
                      </span>
                    </div>

                    <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '0.75rem', marginTop: '0.85rem' }}>
                      {[
                        ['Heat Index', `${calcResult.thermodynamic_state.heat_index_c}°C`],
                        ['Wet-Bulb (Twb)', `${calcResult.thermodynamic_state.wet_bulb_c}°C`],
                        ['Dew Point (Tdp)', `${calcResult.thermodynamic_state.dew_point_c}°C`],
                        ['Simplified WBGT', `${calcResult.thermodynamic_state.swbgt_c}°C`],
                      ].map(([k, v]) => (
                        <div key={k}>
                          <span style={{ fontSize: '11px', color: 'var(--ink-muted)' }}>{k}</span>
                          <div className="mono-num" style={{ fontSize: '16px', fontWeight: 700 }}>{v}</div>
                        </div>
                      ))}
                    </div>

                    <div style={{ marginTop: '0.75rem', fontSize: '12px', color: 'var(--ink-secondary)' }}>
                      <strong>Trigger: </strong>
                      {calcResult.explainability.primary_triggers[0]}
                    </div>
                  </div>
                )}
              </div>
            </section>

            {/* Scientific Methodology Reference */}
            <section className="paper-card" style={{ padding: '1.25rem' }}>
              <span className="micro-label">Standards &amp; Citations</span>
              <h3 style={{ fontSize: '16px', fontWeight: 700, color: 'var(--ink-primary)', margin: '2px 0 0.75rem 0' }}>
                Scientific Methodology &amp; Threshold Standards
              </h3>
              <div style={{ overflowX: 'auto', border: '1px solid var(--border-hairline)', borderRadius: '8px' }}>
                <table className="data-table">
                  <thead>
                    <tr>
                      <th>Standard / Index</th>
                      <th>Citation</th>
                      <th>Key Equations / Thresholds</th>
                    </tr>
                  </thead>
                  <tbody>
                    <tr>
                      <td style={{ fontWeight: 600 }}>IMD Heat Wave</td>
                      <td>India Meteorological Dept.</td>
                      <td>Plains T_max ≥ 40°C; Departure ≥ +4.5°C (Heat Wave), &gt; +6.4°C (Severe)</td>
                    </tr>
                    <tr>
                      <td style={{ fontWeight: 600 }}>NOAA Heat Index</td>
                      <td>Rothfusz (1990), NWS SR 90-23</td>
                      <td>Caution (27–32°C), Extreme Caution (32–39°C), Danger (39–51°C), Extreme (≥51°C)</td>
                    </tr>
                    <tr>
                      <td style={{ fontWeight: 600 }}>Wet-Bulb Limit</td>
                      <td>Stull (2011), J. Appl. Meteorol.</td>
                      <td>Twb ≥ 30°C severe heat strain; Twb ≥ 35°C physiological limit</td>
                    </tr>
                    <tr>
                      <td style={{ fontWeight: 600 }}>Simplified WBGT</td>
                      <td>Australian BoM / ISO 7243</td>
                      <td>sWBGT = 0.567·T_db + 0.393·e_a + 3.94; action threshold at 32.2°C</td>
                    </tr>
                  </tbody>
                </table>
              </div>
            </section>
          </div>
        )}
      </main>
    </div>
  );
}

export default App;
