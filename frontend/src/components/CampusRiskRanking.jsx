import React, { useState } from 'react';

export default function CampusRiskRanking({ buildings, onSelectBuilding, selectedBuildingId }) {
  const [sortBy, setSortBy] = useState('heat_index');
  const [filterCategory, setFilterCategory] = useState('all');

  if (!buildings || buildings.length === 0) return null;

  const filtered = buildings.filter((b) => {
    if (filterCategory === 'all') return true;
    return b.category.toLowerCase().includes(filterCategory.toLowerCase());
  });

  const sorted = [...filtered].sort((a, b) => {
    if (sortBy === 'heat_index') return b.microclimate.heat_index_c - a.microclimate.heat_index_c;
    if (sortBy === 'vulnerability') return b.microclimate.vulnerability_score - a.microclimate.vulnerability_score;
    if (sortBy === 'temp_delta') return b.microclimate.temperature_delta_c - a.microclimate.temperature_delta_c;
    return 0;
  });

  return (
    <div className="paper-card" style={{ padding: '1.25rem' }}>
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '1rem', flexWrap: 'wrap', gap: '0.8rem' }}>
        <div>
          <span className="micro-label">Priority Action Hierarchy</span>
          <h3 style={{ fontSize: '16px', fontWeight: 700, color: 'var(--ink-primary)', marginTop: '2px' }}>
            Campus Heat-Risk &amp; Vulnerability Rankings ({buildings.length} Precincts)
          </h3>
        </div>

        <div style={{ display: 'flex', gap: '0.6rem', alignItems: 'center', flexWrap: 'wrap' }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: '0.35rem', fontSize: '12px' }}>
            <span style={{ color: 'var(--ink-muted)' }}>Filter:</span>
            <select
              value={filterCategory}
              onChange={(e) => setFilterCategory(e.target.value)}
              style={{
                background: 'var(--bg-surface)',
                color: 'var(--ink-primary)',
                border: '1px solid var(--border-hairline)',
                borderRadius: '6px',
                padding: '0.28rem 0.55rem',
                fontSize: '12px',
                fontWeight: 500,
                outline: 'none',
              }}
            >
              <option value="all">All Precincts ({buildings.length})</option>
              <option value="academic">Academic</option>
              <option value="hostel">Hostels (Halls)</option>
              <option value="sports">Sports / Open</option>
              <option value="amenities">Amenities</option>
            </select>
          </div>

          <div style={{ display: 'flex', alignItems: 'center', gap: '0.35rem', fontSize: '12px' }}>
            <span style={{ color: 'var(--ink-muted)' }}>Rank By:</span>
            <select
              value={sortBy}
              onChange={(e) => setSortBy(e.target.value)}
              style={{
                background: 'var(--bg-surface)',
                color: 'var(--ink-primary)',
                border: '1px solid var(--border-strong)',
                borderRadius: '6px',
                padding: '0.28rem 0.55rem',
                fontSize: '12px',
                fontWeight: 600,
                outline: 'none',
              }}
            >
              <option value="heat_index">NOAA Heat Index (°C)</option>
              <option value="vulnerability">Heat Vulnerability Index (0–100)</option>
              <option value="temp_delta">Microclimate Anomaly ΔT (°C)</option>
            </select>
          </div>
        </div>
      </div>

      <div style={{ overflowX: 'auto', border: '1px solid var(--border-hairline)', borderRadius: '8px' }}>
        <table className="data-table">
          <thead>
            <tr>
              <th style={{ width: '52px' }}>Rank</th>
              <th>Building / Precinct</th>
              <th>Typology</th>
              <th>Air Temp</th>
              <th>ΔT Anomaly</th>
              <th>Wet-Bulb</th>
              <th>Heat Index</th>
              <th>HVI Score</th>
              <th style={{ textAlign: 'right' }}>Inspect</th>
            </tr>
          </thead>
          <tbody>
            {sorted.map((b, idx) => {
              const isSelected = selectedBuildingId === b.id;
              const micro = b.microclimate;
              const isTopRisk = idx < 3;

              return (
                <tr
                  key={b.id}
                  onClick={() => onSelectBuilding && onSelectBuilding(b.id)}
                  style={{
                    cursor: 'pointer',
                    background: isSelected ? '#F0FDF4' : undefined,
                  }}
                >
                  <td className="mono-num" style={{ fontWeight: 700, color: isTopRisk ? '#C2410C' : 'var(--ink-muted)' }}>
                    #{idx + 1}
                  </td>
                  <td style={{ fontWeight: 600, color: 'var(--ink-primary)' }}>
                    {b.name}
                    {isTopRisk && (
                      <span
                        style={{
                          marginLeft: '0.45rem',
                          fontSize: '10px',
                          fontWeight: 700,
                          padding: '1px 6px',
                          borderRadius: '999px',
                          background: '#FFEDD5',
                          color: '#C2410C',
                        }}
                      >
                        PRIORITY
                      </span>
                    )}
                  </td>
                  <td style={{ color: 'var(--ink-secondary)', fontSize: '12px' }}>{b.category}</td>
                  <td className="mono-num">{micro.temperature_c}°C</td>
                  <td
                    className="mono-num"
                    style={{
                      fontWeight: 600,
                      color: micro.temperature_delta_c <= 0 ? '#0F766E' : '#C2410C',
                    }}
                  >
                    {micro.temperature_delta_c >= 0 ? '+' : ''}
                    {micro.temperature_delta_c}°C
                  </td>
                  <td className="mono-num" style={{ color: micro.wet_bulb_c >= 30 ? '#991B1B' : 'var(--ink-primary)' }}>
                    {micro.wet_bulb_c.toFixed(1)}°C
                  </td>
                  <td className="mono-num" style={{ fontWeight: 700, color: micro.heat_index_c >= 39 ? '#C2410C' : 'var(--ink-primary)' }}>
                    {micro.heat_index_c.toFixed(1)}°C
                  </td>
                  <td>
                    <div style={{ display: 'flex', alignItems: 'center', gap: '0.5rem' }}>
                      <div style={{ width: '56px', height: '6px', background: 'var(--bg-subtle)', borderRadius: '3px', overflow: 'hidden' }}>
                        <div
                          style={{
                            width: `${Math.min(100, micro.vulnerability_score)}%`,
                            height: '100%',
                            background:
                              micro.vulnerability_score > 70
                                ? '#991B1B'
                                : micro.vulnerability_score > 50
                                ? '#D97706'
                                : '#0F766E',
                          }}
                        />
                      </div>
                      <span className="mono-num" style={{ fontSize: '12px', fontWeight: 600 }}>
                        {micro.vulnerability_score}
                      </span>
                    </div>
                  </td>
                  <td style={{ textAlign: 'right' }}>
                    <button
                      className="btn-outline"
                      onClick={(e) => {
                        e.stopPropagation();
                        onSelectBuilding && onSelectBuilding(b.id);
                      }}
                      style={{ padding: '0.22rem 0.55rem', fontSize: '11.5px' }}
                    >
                      {isSelected ? 'Selected' : 'View'}
                    </button>
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </div>
  );
}
