import React, { useEffect, useState, useMemo } from 'react';
import { API_BASE } from '../config';

export default function ModeComparisonPanel({ activeMode }) {
  const [aiData, setAiData] = useState(null);
  const [litData, setLitData] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const [showAllRows, setShowAllRows] = useState(false);

  useEffect(() => {
    let cancelled = false;
    async function fetchBothModes() {
      try {
        setLoading(true);
        setError(null);
        const [aiRes, litRes] = await Promise.all([
          fetch(`${API_BASE}/campus/microclimate/current?mode=ai`),
          fetch(`${API_BASE}/campus/microclimate/current?mode=literature`),
        ]);
        if (!aiRes.ok || !litRes.ok) {
          throw new Error('Failed to fetch comparison data for both modes');
        }
        const [aiJson, litJson] = await Promise.all([aiRes.json(), litRes.json()]);
        if (!cancelled) {
          setAiData(aiJson);
          setLitData(litJson);
        }
      } catch (err) {
        if (!cancelled) setError(err.message);
      } finally {
        if (!cancelled) setLoading(false);
      }
    }
    fetchBothModes();
    return () => {
      cancelled = true;
    };
  }, [activeMode]);

  const comparisonRows = useMemo(() => {
    if (!aiData?.buildings || !litData?.buildings) return [];
    const litMap = {};
    litData.buildings.forEach((b) => {
      litMap[b.id] = b;
    });

    return aiData.buildings
      .map((aiB) => {
        const litB = litMap[aiB.id];
        if (!litB) return null;
        const aiDelta = aiB.microclimate?.temperature_delta_c ?? 0;
        const litDelta = litB.microclimate?.temperature_delta_c ?? 0;
        const diff = +(aiDelta - litDelta).toFixed(2);
        return {
          id: aiB.id,
          name: aiB.name,
          category: aiB.category,
          floors: aiB.physical_attributes?.floors ?? 3,
          albedo: aiB.physical_attributes?.albedo ?? 0.25,
          svf: aiB.physical_attributes?.sky_view_factor ?? 0.75,
          veg: aiB.physical_attributes?.vegetation_fraction ?? 0.3,
          aiDelta,
          litDelta,
          diff,
          absDiff: Math.abs(diff),
          aiTemp: aiB.microclimate?.temperature_c ?? 0,
          litTemp: litB.microclimate?.temperature_c ?? 0,
        };
      })
      .filter(Boolean)
      .sort((a, b) => b.absDiff - a.absDiff);
  }, [aiData, litData]);

  const summaryStats = useMemo(() => {
    if (!comparisonRows.length) return null;
    const meanAi = comparisonRows.reduce((acc, r) => acc + r.aiDelta, 0) / comparisonRows.length;
    const meanLit = comparisonRows.reduce((acc, r) => acc + r.litDelta, 0) / comparisonRows.length;
    return {
      meanAi: meanAi.toFixed(2),
      meanLit: meanLit.toFixed(2),
      meanDiff: (meanAi - meanLit).toFixed(2),
      maxDiv: comparisonRows[0],
      regTemp: aiData?.regional_reference?.temperature_c,
      regRh: aiData?.regional_reference?.relative_humidity_pct,
    };
  }, [comparisonRows, aiData]);

  if (loading) {
    return (
      <section className="paper-card" style={{ padding: '1.25rem' }}>
        <div className="skeleton" style={{ height: '28px', width: '40%', marginBottom: '0.8rem' }} />
        <div className="skeleton" style={{ height: '180px', width: '100%' }} />
      </section>
    );
  }

  if (error || !summaryStats) return null;

  const chartRows = comparisonRows.slice(0, 8);
  const maxBarVal = Math.max(1.0, ...chartRows.map((r) => Math.max(Math.abs(r.aiDelta), Math.abs(r.litDelta))));
  const tableRows = showAllRows ? comparisonRows : comparisonRows.slice(0, 8);

  return (
    <section className="paper-card" style={{ padding: '1.25rem' }}>
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', flexWrap: 'wrap', gap: '1rem', marginBottom: '1rem' }}>
        <div>
          <span className="micro-label">Cross-City Transfer vs. Literature Baseline</span>
          <h3 style={{ fontSize: '16px', fontWeight: 700, color: 'var(--ink-primary)', marginTop: '2px' }}>
            AI Coefficients vs. Literature Constants
          </h3>
          <p style={{ fontSize: '12.5px', color: 'var(--ink-secondary)', marginTop: '2px' }}>
            Both modes share the live regional baseline (<span className="mono-num">{summaryStats.regTemp}°C, {summaryStats.regRh}% RH</span>). Divergence reflects HK-trained regime weights vs. fixed constants.
          </p>
        </div>
      </div>

      <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(180px, 1fr))', gap: '0.75rem', marginBottom: '1.25rem' }}>
        <div style={{ background: 'var(--bg-canvas)', padding: '0.75rem 0.9rem', borderRadius: '8px', border: '1px solid var(--border-hairline)' }}>
          <div className="micro-label">Mean ΔT (AI Mode)</div>
          <div className="mono-num" style={{ fontSize: '19px', fontWeight: 700, color: '#0F766E', marginTop: '2px' }}>
            {Number(summaryStats.meanAi) >= 0 ? '+' : ''}{summaryStats.meanAi}°C
          </div>
        </div>
        <div style={{ background: 'var(--bg-canvas)', padding: '0.75rem 0.9rem', borderRadius: '8px', border: '1px solid var(--border-hairline)' }}>
          <div className="micro-label">Mean ΔT (Literature)</div>
          <div className="mono-num" style={{ fontSize: '19px', fontWeight: 700, color: '#D97706', marginTop: '2px' }}>
            {Number(summaryStats.meanLit) >= 0 ? '+' : ''}{summaryStats.meanLit}°C
          </div>
        </div>
        <div style={{ background: 'var(--bg-canvas)', padding: '0.75rem 0.9rem', borderRadius: '8px', border: '1px solid var(--border-hairline)' }}>
          <div className="micro-label">Mean Variance (AI − Lit)</div>
          <div className="mono-num" style={{ fontSize: '19px', fontWeight: 700, color: 'var(--ink-primary)', marginTop: '2px' }}>
            {Number(summaryStats.meanDiff) >= 0 ? '+' : ''}{summaryStats.meanDiff}°C
          </div>
        </div>
        <div style={{ background: 'var(--bg-canvas)', padding: '0.75rem 0.9rem', borderRadius: '8px', border: '1px solid var(--border-hairline)' }}>
          <div className="micro-label">Highest Divergence</div>
          <div style={{ fontSize: '13px', fontWeight: 700, color: 'var(--ink-primary)', marginTop: '3px' }}>
            {summaryStats.maxDiv.name}
          </div>
          <div className="mono-num" style={{ fontSize: '11.5px', color: '#C2410C' }}>
            {summaryStats.maxDiv.diff >= 0 ? '+' : ''}{summaryStats.maxDiv.diff}°C diff
          </div>
        </div>
      </div>

      {/* Horizontal Paired Bar Comparison */}
      <div style={{ background: 'var(--bg-canvas)', padding: '0.9rem 1rem', borderRadius: '8px', border: '1px solid var(--border-hairline)', marginBottom: '1.25rem' }}>
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '0.75rem', flexWrap: 'wrap', gap: '0.5rem' }}>
          <span style={{ fontSize: '12.5px', fontWeight: 700, color: 'var(--ink-primary)' }}>
            Top 8 Divergent Precincts (ΔT Comparison)
          </span>
          <div style={{ display: 'flex', gap: '1rem', fontSize: '11.5px', color: 'var(--ink-secondary)' }}>
            <span style={{ display: 'inline-flex', alignItems: 'center', gap: '5px' }}>
              <span style={{ width: 9, height: 9, borderRadius: '2px', background: '#0F766E' }} /> AI Mode
            </span>
            <span style={{ display: 'inline-flex', alignItems: 'center', gap: '5px' }}>
              <span style={{ width: 9, height: 9, borderRadius: '2px', background: '#D97706' }} /> Literature Mode
            </span>
          </div>
        </div>

        <div style={{ display: 'flex', flexDirection: 'column', gap: '0.55rem' }}>
          {chartRows.map((row) => {
            const aiPct = (Math.abs(row.aiDelta) / maxBarVal) * 100;
            const litPct = (Math.abs(row.litDelta) / maxBarVal) * 100;
            return (
              <div key={row.id} style={{ display: 'grid', gridTemplateColumns: 'minmax(150px, 230px) 1fr 70px', alignItems: 'center', gap: '0.75rem', fontSize: '12px' }}>
                <div style={{ fontWeight: 600, color: 'var(--ink-primary)', whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' }}>
                  {row.name}
                </div>
                <div style={{ display: 'flex', flexDirection: 'column', gap: '3px' }}>
                  <div style={{ display: 'flex', alignItems: 'center', gap: '0.4rem' }}>
                    <div style={{ height: '7px', width: `${Math.max(4, aiPct)}%`, background: '#0F766E', borderRadius: '3px' }} />
                    <span className="mono-num" style={{ fontSize: '10.5px', color: '#0F766E' }}>
                      {row.aiDelta >= 0 ? '+' : ''}{row.aiDelta}°C
                    </span>
                  </div>
                  <div style={{ display: 'flex', alignItems: 'center', gap: '0.4rem' }}>
                    <div style={{ height: '7px', width: `${Math.max(4, litPct)}%`, background: '#D97706', borderRadius: '3px' }} />
                    <span className="mono-num" style={{ fontSize: '10.5px', color: '#B45309' }}>
                      {row.litDelta >= 0 ? '+' : ''}{row.litDelta}°C
                    </span>
                  </div>
                </div>
                <div className="mono-num" style={{ textAlign: 'right', fontSize: '11.5px', fontWeight: 600, color: 'var(--ink-secondary)' }}>
                  {row.diff >= 0 ? '+' : ''}{row.diff}°C
                </div>
              </div>
            );
          })}
        </div>
      </div>

      {/* Tabular Breakdown */}
      <div style={{ overflowX: 'auto', border: '1px solid var(--border-hairline)', borderRadius: '8px' }}>
        <table className="data-table">
          <thead>
            <tr>
              <th>Building</th>
              <th>Floors / SVF</th>
              <th>AI Temp</th>
              <th>Lit Temp</th>
              <th>AI ΔT</th>
              <th>Lit ΔT</th>
              <th>Variance</th>
            </tr>
          </thead>
          <tbody>
            {tableRows.map((row) => (
              <tr key={row.id}>
                <td style={{ fontWeight: 600 }}>{row.name}</td>
                <td className="mono-num" style={{ fontSize: '11.5px', color: 'var(--ink-secondary)' }}>
                  {row.floors}F • {row.svf}
                </td>
                <td className="mono-num">{row.aiTemp}°C</td>
                <td className="mono-num">{row.litTemp}°C</td>
                <td className="mono-num" style={{ color: '#0F766E', fontWeight: 600 }}>
                  {row.aiDelta >= 0 ? '+' : ''}{row.aiDelta}°C
                </td>
                <td className="mono-num" style={{ color: '#B45309', fontWeight: 600 }}>
                  {row.litDelta >= 0 ? '+' : ''}{row.litDelta}°C
                </td>
                <td className="mono-num" style={{ fontWeight: 600 }}>
                  {row.diff >= 0 ? '+' : ''}{row.diff}°C
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      {comparisonRows.length > 8 && (
        <div style={{ marginTop: '0.75rem', textAlign: 'right' }}>
          <button className="btn-outline" onClick={() => setShowAllRows((v) => !v)}>
            {showAllRows ? 'Show Top 8' : `Show All ${comparisonRows.length} Precincts`}
          </button>
        </div>
      )}
    </section>
  );
}
