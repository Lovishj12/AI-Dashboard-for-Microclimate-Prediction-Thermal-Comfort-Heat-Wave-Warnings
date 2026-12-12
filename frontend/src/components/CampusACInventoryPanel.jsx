import React, { useState, useEffect } from 'react';
import { API_BASE } from '../config';

export default function CampusACInventoryPanel({
  onSelectBuilding,
  selectedBuildingId,
  scenario: controlledScenario,
  onScenarioChange,
}) {
  const [internalScenario, setInternalScenario] = useState('dynamic');
  const scenario = controlledScenario || internalScenario;
  const setScenario = onScenarioChange || setInternalScenario;

  const [data, setData] = useState(null);
  const [loading, setLoading] = useState(true);
  const [filterTier, setFilterTier] = useState('all');
  const [searchQuery, setSearchQuery] = useState('');

  useEffect(() => {
    let isMounted = true;
    setLoading(true);

    fetch(`${API_BASE}/campus/ac-inventory?scenario=${scenario}`)
      .then((res) => {
        if (!res.ok) throw new Error('Failed to fetch AC inventory');
        return res.json();
      })
      .then((json) => {
        if (isMounted) {
          setData(json);
          setLoading(false);
        }
      })
      .catch((err) => {
        console.error('Error fetching AC inventory:', err);
        if (isMounted) setLoading(false);
      });

    return () => {
      isMounted = false;
    };
  }, [scenario]);

  const buildings = data?.buildings || [];

  const filteredBuildings = buildings.filter((b) => {
    const matchesTier = filterTier === 'all' || (b.evidence_tier || '').toLowerCase() === filterTier.toLowerCase();
    const matchesSearch = !searchQuery || (b.building_name || '').toLowerCase().includes(searchQuery.toLowerCase());
    return matchesTier && matchesSearch;
  });

  return (
    <div className="paper-card" style={{ padding: '1.25rem' }}>
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', flexWrap: 'wrap', gap: '1rem', marginBottom: '1rem' }}>
        <div>
          <span className="micro-label">First Law Thermodynamic Balance</span>
          <h3 style={{ margin: '2px 0 0 0', fontSize: '16px', fontWeight: 700, color: 'var(--ink-primary)' }}>
            Building-Level HVAC Inventory &amp; Outdoor Heat Rejection
          </h3>
          <p style={{ margin: '0.25rem 0 0 0', fontSize: '12.5px', color: 'var(--ink-secondary)', maxWidth: '760px' }}>
            Computes cooling delivered, COP-derated electrical load, and outdoor sensible heat rejection (Q_reject = Q_cooling + P_electric).
          </p>
        </div>

        <div className="segmented-group">
          {['dynamic', 'peak', 'nominal', 'reduced', 'zero'].map((sc) => (
            <button
              key={sc}
              onClick={() => setScenario(sc)}
              className={`segmented-btn ${scenario === sc ? 'active' : ''}`}
              style={{ textTransform: 'capitalize' }}
            >
              {sc}
            </button>
          ))}
        </div>
      </div>

      {loading && (
        <div style={{ display: 'grid', gridTemplateColumns: 'repeat(4, 1fr)', gap: '0.75rem', marginBottom: '1rem' }}>
          {[1, 2, 3, 4].map((i) => (
            <div key={i} className="skeleton" style={{ height: '74px' }} />
          ))}
        </div>
      )}

      {!loading && data && (
        <div
          style={{
            display: 'grid',
            gridTemplateColumns: 'repeat(auto-fit, minmax(190px, 1fr))',
            gap: '0.75rem',
            marginBottom: '1rem',
          }}
        >
          <div style={{ background: 'var(--bg-canvas)', border: '1px solid var(--border-hairline)', borderRadius: '8px', padding: '0.8rem 0.9rem' }}>
            <div className="micro-label">Active Heat Rejection</div>
            <div className="mono-num" style={{ fontSize: '20px', fontWeight: 700, color: '#C2410C', marginTop: '0.2rem' }}>
              {(data.campus_summary.total_outdoor_heat_rejection_megawatts ?? data.campus_summary.total_outdoor_heat_rejection_kw / 1000).toFixed(2)} MW
            </div>
            <div className="mono-num" style={{ fontSize: '11px', color: 'var(--ink-muted)', marginTop: '2px' }}>
              {data.campus_summary.total_outdoor_heat_rejection_kw?.toLocaleString()} kW total
            </div>
          </div>

          <div style={{ background: 'var(--bg-canvas)', border: '1px solid var(--border-hairline)', borderRadius: '8px', padding: '0.8rem 0.9rem' }}>
            <div className="micro-label">Installed Cooling</div>
            <div className="mono-num" style={{ fontSize: '20px', fontWeight: 700, color: 'var(--ink-primary)', marginTop: '0.2rem' }}>
              {data.campus_summary.total_installed_cooling_capacity_tr?.toLocaleString()} TR
            </div>
            <div className="mono-num" style={{ fontSize: '11px', color: 'var(--ink-muted)', marginTop: '2px' }}>
              {((data.campus_summary.total_installed_cooling_capacity_tr * 3.51685) / 1000).toFixed(1)} MW thermal
            </div>
          </div>

          <div style={{ background: 'var(--bg-canvas)', border: '1px solid var(--border-hairline)', borderRadius: '8px', padding: '0.8rem 0.9rem' }}>
            <div className="micro-label">Electrical Input</div>
            <div className="mono-num" style={{ fontSize: '20px', fontWeight: 700, color: 'var(--ink-primary)', marginTop: '0.2rem' }}>
              {(data.campus_summary.active_electrical_input_kw / 1000).toFixed(2)} MW
            </div>
            <div className="mono-num" style={{ fontSize: '11px', color: 'var(--ink-muted)', marginTop: '2px' }}>
              Ambient {data.operating_scenario?.ambient_air_temp_c ?? 35.0}°C
            </div>
          </div>

          <div style={{ background: 'var(--bg-canvas)', border: '1px solid var(--border-hairline)', borderRadius: '8px', padding: '0.8rem 0.9rem' }}>
            <div className="micro-label">Top Rejecting Precinct</div>
            <div style={{ fontSize: '13.5px', fontWeight: 700, color: 'var(--ink-primary)', marginTop: '0.3rem' }}>
              {data.campus_summary.top_heat_rejecting_building?.name || 'Nalanda Classroom Complex'}
            </div>
            <div className="mono-num" style={{ fontSize: '11px', color: 'var(--ink-muted)', marginTop: '2px' }}>
              {data.campus_summary.total_ac_units_estimated} est. units
            </div>
          </div>
        </div>
      )}

      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: '0.75rem', marginBottom: '0.8rem' }}>
        <div className="segmented-group">
          {['all', 'documented', 'estimated'].map((tier) => (
            <button
              key={tier}
              onClick={() => setFilterTier(tier)}
              className={`segmented-btn ${filterTier === tier ? 'active' : ''}`}
              style={{ textTransform: 'capitalize' }}
            >
              {tier}
            </button>
          ))}
        </div>

        <input
          type="text"
          placeholder="Search buildings..."
          value={searchQuery}
          onChange={(e) => setSearchQuery(e.target.value)}
          style={{
            background: 'var(--bg-surface)',
            border: '1px solid var(--border-hairline)',
            borderRadius: '7px',
            color: 'var(--ink-primary)',
            padding: '0.35rem 0.7rem',
            fontSize: '12.5px',
            outline: 'none',
            minWidth: '200px',
          }}
        />
      </div>

      <div style={{ overflowX: 'auto', border: '1px solid var(--border-hairline)', borderRadius: '8px' }}>
        <table className="data-table">
          <thead>
            <tr>
              <th>Building Precinct</th>
              <th>Tier</th>
              <th>Primary HVAC</th>
              <th>Capacity</th>
              <th>PLR</th>
              <th>Q_reject</th>
              <th>q_anthro</th>
            </tr>
          </thead>
          <tbody>
            {filteredBuildings.map((b) => {
              const isSelected = selectedBuildingId === b.building_id;
              return (
                <tr
                  key={b.building_id}
                  onClick={() => onSelectBuilding && onSelectBuilding(b.building_id)}
                  style={{
                    cursor: 'pointer',
                    background: isSelected ? '#F0FDF4' : undefined,
                  }}
                >
                  <td style={{ fontWeight: 600 }}>{b.building_name}</td>
                  <td>
                    <span
                      style={{
                        fontSize: '10.5px',
                        fontWeight: 600,
                        padding: '1px 6px',
                        borderRadius: '4px',
                        background: b.evidence_tier === 'Documented' ? '#CCFBF1' : 'var(--bg-subtle)',
                        color: b.evidence_tier === 'Documented' ? '#0F766E' : 'var(--ink-secondary)',
                      }}
                    >
                      {b.evidence_tier}
                    </span>
                  </td>
                  <td style={{ fontSize: '12px', color: 'var(--ink-secondary)' }}>{b.primary_hvac_type}</td>
                  <td className="mono-num">{b.cooling_capacity_tons_tr} TR</td>
                  <td className="mono-num">{b.part_load_ratio != null ? `${(b.part_load_ratio * 100).toFixed(0)}%` : '—'}</td>
                  <td className="mono-num" style={{ fontWeight: 600 }}>{b.heat_rejection_kw} kW</td>
                  <td className="mono-num" style={{ fontWeight: 600, color: b.anthropogenic_flux_wm2 > 20 ? '#C2410C' : 'var(--ink-primary)' }}>
                    {b.anthropogenic_flux_wm2} W/m²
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
