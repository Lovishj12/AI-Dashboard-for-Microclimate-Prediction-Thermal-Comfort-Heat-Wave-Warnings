import React, { useState, useEffect } from 'react';
import { motion, AnimatePresence } from 'framer-motion';
import { X, Thermometer, Wind, ShieldAlert, Cpu } from 'lucide-react';
import { API_BASE } from '../config';

export default function BuildingInspector({ buildingId, mode = 'ai', hvacScenario = 'dynamic', onClose }) {
  const [data, setData] = useState(null);
  const [acOverride, setAcOverride] = useState(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState(null);

  useEffect(() => {
    if (!buildingId) {
      setData(null);
      setAcOverride(null);
      return;
    }

    let cancelled = false;
    async function fetchDetail() {
      try {
        setLoading(true);
        setError(null);
        const res = await fetch(`${API_BASE}/campus/building/${buildingId}?mode=${mode}`);
        if (!res.ok) throw new Error(`HTTP ${res.status}`);
        const json = await res.json();
        if (!cancelled) setData(json);

        if (hvacScenario && hvacScenario !== 'dynamic') {
          const acRes = await fetch(`${API_BASE}/campus/building/${buildingId}/ac-profile?scenario=${hvacScenario}`);
          if (acRes.ok) {
            const acJson = await acRes.json();
            if (!cancelled) setAcOverride(acJson);
          }
        } else if (!cancelled) {
          setAcOverride(null);
        }
      } catch (err) {
        if (!cancelled) setError(err.message);
      } finally {
        if (!cancelled) setLoading(false);
      }
    }

    fetchDetail();
    return () => {
      cancelled = true;
    };
  }, [buildingId, mode, hvacScenario]);

  const micro = data?.modelled_microclimate;
  const props = data?.properties;
  const ac = acOverride || data?.ac_inventory;

  const drivers = micro?.components
    ? [
        { label: 'Albedo (α)', val: micro.components.albedo_effect },
        { label: 'Vegetation (f_v)', val: micro.components.vegetation_effect },
        { label: 'Impervious (f_i)', val: micro.components.impervious_effect },
        { label: 'Sky View (SVF)', val: micro.components.svf_effect },
        { label: 'HVAC Rejection', val: micro.components.anthropogenic_ac_effect },
      ]
    : [];

  const maxAbsDriver = Math.max(0.5, ...drivers.map((d) => Math.abs(d.val || 0)));

  const riskLabel = micro?.heat_index_risk || 'Normal';
  const riskBadgeStyle =
    riskLabel.includes('Danger')
      ? { bg: '#FEE2E2', text: '#991B1B', border: '#FCA5A5' }
      : riskLabel.includes('Extreme Caution')
      ? { bg: '#FFEDD5', text: '#C2410C', border: '#FDBA74' }
      : riskLabel.includes('Caution')
      ? { bg: '#FEF3C7', text: '#B45309', border: '#FCD34D' }
      : { bg: '#CCFBF1', text: '#0F766E', border: '#5EEAD4' };

  return (
    <AnimatePresence>
      {buildingId && (
        <motion.aside
          key={buildingId}
          initial={{ x: 24, opacity: 0 }}
          animate={{ x: 0, opacity: 1 }}
          exit={{ x: 24, opacity: 0 }}
          transition={{ type: 'spring', stiffness: 320, damping: 32 }}
          aria-label="Building Microclimate Inspector"
          className="paper-card"
          style={{
            position: 'absolute',
            top: '12px',
            right: '12px',
            bottom: '12px',
            width: 'min(410px, calc(100% - 24px))',
            zIndex: 500,
            display: 'flex',
            flexDirection: 'column',
            overflow: 'hidden',
            boxShadow: 'var(--shadow-md)',
          }}
        >
          {/* Sticky Drawer Header */}
          <div
            style={{
              padding: '0.9rem 1.1rem',
              borderBottom: '1px solid var(--border-hairline)',
              display: 'flex',
              justifyContent: 'space-between',
              alignItems: 'flex-start',
              gap: '0.75rem',
              background: '#FFFFFF',
            }}
          >
            <div style={{ minWidth: 0 }}>
              <div style={{ display: 'flex', alignItems: 'center', gap: '0.45rem', marginBottom: '0.2rem', flexWrap: 'wrap' }}>
                <span className="micro-label" style={{ color: 'var(--ink-muted)' }}>
                  {props?.category || 'Precinct'}
                </span>
                <span
                  style={{
                    fontSize: '10.5px',
                    fontWeight: 600,
                    padding: '1px 7px',
                    borderRadius: '999px',
                    background: riskBadgeStyle.bg,
                    color: riskBadgeStyle.text,
                    border: `1px solid ${riskBadgeStyle.border}`,
                  }}
                >
                  {riskLabel}
                </span>
              </div>
              <h3
                style={{
                  fontSize: '15px',
                  fontWeight: 700,
                  color: 'var(--ink-primary)',
                  lineHeight: 1.3,
                  letterSpacing: '-0.01em',
                }}
              >
                {props?.name || buildingId}
              </h3>
            </div>

            <button
              onClick={onClose}
              aria-label="Close inspector"
              style={{
                border: '1px solid var(--border-hairline)',
                background: 'var(--bg-canvas)',
                color: 'var(--ink-secondary)',
                borderRadius: '6px',
                width: '28px',
                height: '28px',
                display: 'inline-flex',
                alignItems: 'center',
                justifyContent: 'center',
                cursor: 'pointer',
                flexShrink: 0,
              }}
            >
              <X size={15} strokeWidth={1.75} />
            </button>
          </div>

          {/* Scrollable Body */}
          <div style={{ padding: '1rem 1.1rem', overflowY: 'auto', flex: 1, display: 'flex', flexDirection: 'column', gap: '1.1rem' }}>
            {loading && (
              <div style={{ display: 'flex', flexDirection: 'column', gap: '0.75rem' }}>
                <div className="skeleton" style={{ height: '64px' }} />
                <div className="skeleton" style={{ height: '140px' }} />
                <div className="skeleton" style={{ height: '100px' }} />
              </div>
            )}

            {error && (
              <div style={{ padding: '0.8rem', borderRadius: '8px', background: '#FEE2E2', color: '#991B1B', fontSize: '12.5px' }}>
                Failed to load building details: {error}
              </div>
            )}

            {!loading && !error && data && micro && props && (
              <>
                {/* 1. Primary Temperature & Delta Hero */}
                <div
                  style={{
                    display: 'grid',
                    gridTemplateColumns: '1fr auto',
                    alignItems: 'center',
                    gap: '0.75rem',
                    padding: '0.85rem 0.95rem',
                    borderRadius: '8px',
                    background: 'var(--bg-canvas)',
                    border: '1px solid var(--border-hairline)',
                  }}
                >
                  <div>
                    <div className="micro-label" style={{ marginBottom: '2px' }}>Downscaled Air Temp</div>
                    <div className="mono-num" style={{ fontSize: '26px', fontWeight: 700, color: 'var(--ink-primary)', lineHeight: 1.1 }}>
                      {micro.temperature_c}°C
                    </div>
                    <div className="mono-num" style={{ fontSize: '11.5px', color: 'var(--ink-secondary)', marginTop: '3px' }}>
                      Surface LST: {micro.surface_temperature_c}°C • RH: {micro.relative_humidity_pct}%
                    </div>
                  </div>
                  <div style={{ textAlign: 'right' }}>
                    <div className="micro-label" style={{ marginBottom: '4px' }}>Local ΔT</div>
                    <span
                      className="mono-num"
                      style={{
                        display: 'inline-block',
                        fontSize: '14px',
                        fontWeight: 700,
                        padding: '4px 10px',
                        borderRadius: '6px',
                        background: micro.temperature_delta_c <= 0 ? '#CCFBF1' : '#FFEDD5',
                        color: micro.temperature_delta_c <= 0 ? '#0F766E' : '#C2410C',
                      }}
                    >
                      {micro.temperature_delta_c > 0 ? '+' : ''}{micro.temperature_delta_c}°C
                    </span>
                  </div>
                </div>

                {/* 2. Microclimate Breakdown (Diverging Horizontal Bars) */}
                <div>
                  <div style={{ display: 'flex', alignItems: 'center', gap: '0.4rem', marginBottom: '0.55rem' }}>
                    <Thermometer size={13} strokeWidth={1.75} color="#52524E" />
                    <span className="micro-label">Microclimate ΔT Drivers ({mode === 'ai' ? 'AI Coefficients' : 'Literature'})</span>
                  </div>
                  <div style={{ display: 'flex', flexDirection: 'column', gap: '0.45rem' }}>
                    {drivers.map((d) => {
                      const val = Number(d.val || 0);
                      const pct = Math.min(100, (Math.abs(val) / maxAbsDriver) * 100);
                      const isCool = val < 0;
                      return (
                        <div key={d.label} style={{ display: 'grid', gridTemplateColumns: '108px 1fr 56px', alignItems: 'center', gap: '0.5rem', fontSize: '12px' }}>
                          <span style={{ color: 'var(--ink-secondary)', whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' }}>
                            {d.label}
                          </span>
                          {/* Diverging track centered at 50% */}
                          <div style={{ position: 'relative', height: '8px', background: 'var(--bg-subtle)', borderRadius: '4px', overflow: 'hidden' }}>
                            <div style={{ position: 'absolute', left: '50%', top: 0, bottom: 0, width: '1px', background: 'var(--border-strong)' }} />
                            <div
                              style={{
                                position: 'absolute',
                                top: '1px',
                                bottom: '1px',
                                borderRadius: '3px',
                                width: `${pct / 2}%`,
                                left: isCool ? `${50 - pct / 2}%` : '50%',
                                background: isCool ? '#0F766E' : val > 0 ? '#C2410C' : '#A8A29E',
                              }}
                            />
                          </div>
                          <span
                            className="mono-num"
                            style={{
                              textAlign: 'right',
                              fontSize: '11.5px',
                              fontWeight: 600,
                              color: isCool ? '#0F766E' : val > 0 ? '#C2410C' : 'var(--ink-muted)',
                            }}
                          >
                            {val > 0 ? '+' : ''}{val.toFixed(2)}°C
                          </span>
                        </div>
                      );
                    })}
                  </div>
                </div>

                {/* 3. Thermal Comfort & Vulnerability */}
                <div>
                  <div style={{ display: 'flex', alignItems: 'center', gap: '0.4rem', marginBottom: '0.55rem' }}>
                    <ShieldAlert size={13} strokeWidth={1.75} color="#52524E" />
                    <span className="micro-label">Thermal Comfort &amp; Vulnerability</span>
                  </div>
                  <div
                    style={{
                      display: 'grid',
                      gridTemplateColumns: 'repeat(4, 1fr)',
                      gap: '0.45rem',
                    }}
                  >
                    {[
                      { k: 'HVI', v: `${micro.vulnerability_index_score}`, sub: '/100' },
                      { k: 'Wet-Bulb', v: `${micro.wet_bulb_c}°`, sub: 'C' },
                      { k: 'Heat Idx', v: `${micro.heat_index_c}°`, sub: 'C' },
                      { k: 'sWBGT', v: `${micro.swbgt_c}°`, sub: 'C' },
                    ].map((item) => (
                      <div
                        key={item.k}
                        style={{
                          padding: '0.5rem 0.45rem',
                          borderRadius: '7px',
                          border: '1px solid var(--border-hairline)',
                          background: '#FFFFFF',
                        }}
                      >
                        <div style={{ fontSize: '10px', color: 'var(--ink-muted)', fontWeight: 600, textTransform: 'uppercase' }}>{item.k}</div>
                        <div className="mono-num" style={{ fontSize: '14px', fontWeight: 700, color: 'var(--ink-primary)', marginTop: '2px' }}>
                          {item.v}
                          <span style={{ fontSize: '10px', fontWeight: 500, color: 'var(--ink-muted)' }}>{item.sub}</span>
                        </div>
                      </div>
                    ))}
                  </div>
                </div>

                {/* 4. HVAC Profile */}
                {ac && (
                  <div>
                    <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', marginBottom: '0.5rem' }}>
                      <div style={{ display: 'flex', alignItems: 'center', gap: '0.4rem' }}>
                        <Wind size={13} strokeWidth={1.75} color="#52524E" />
                        <span className="micro-label">HVAC Waste Heat Profile</span>
                      </div>
                      <span className="mono-num" style={{ fontSize: '10.5px', color: 'var(--ink-muted)' }}>
                        {ac.operating_scenario || hvacScenario}
                      </span>
                    </div>
                    <div
                      style={{
                        padding: '0.7rem 0.85rem',
                        borderRadius: '8px',
                        border: '1px solid var(--border-hairline)',
                        background: 'var(--bg-canvas)',
                        fontSize: '12px',
                        display: 'grid',
                        gridTemplateColumns: '1fr 1fr',
                        gap: '0.45rem 0.75rem',
                      }}
                    >
                      <div>
                        <span style={{ color: 'var(--ink-muted)', display: 'block', fontSize: '10.5px' }}>Part-Load Ratio (PLR)</span>
                        <strong className="mono-num">{ac.part_load_ratio != null ? `${(ac.part_load_ratio * 100).toFixed(0)}%` : '—'}</strong>
                      </div>
                      <div>
                        <span style={{ color: 'var(--ink-muted)', display: 'block', fontSize: '10.5px' }}>Actual COP (Derated)</span>
                        <strong className="mono-num">{ac.actual_cop_derated ?? '—'}</strong>
                      </div>
                      <div>
                        <span style={{ color: 'var(--ink-muted)', display: 'block', fontSize: '10.5px' }}>Heat Rejection (Q_reject)</span>
                        <strong className="mono-num">{ac.heat_rejection_kw} kW</strong>
                      </div>
                      <div>
                        <span style={{ color: 'var(--ink-muted)', display: 'block', fontSize: '10.5px' }}>Sensible Flux (q_anthro)</span>
                        <strong className="mono-num" style={{ color: ac.anthropogenic_flux_wm2 > 20 ? '#C2410C' : 'var(--ink-primary)' }}>
                          {ac.anthropogenic_flux_wm2} W/m²
                        </strong>
                      </div>
                      <div style={{ gridColumn: '1 / -1', fontSize: '11px', color: 'var(--ink-secondary)', borderTop: '1px solid var(--border-hairline)', paddingTop: '0.4rem', marginTop: '0.1rem' }}>
                        {ac.primary_hvac_type}
                      </div>
                    </div>
                  </div>
                )}

                {/* 5. Surface Morphology & Data Provenance */}
                <div>
                  <div style={{ display: 'flex', alignItems: 'center', gap: '0.4rem', marginBottom: '0.5rem' }}>
                    <Cpu size={13} strokeWidth={1.75} color="#52524E" />
                    <span className="micro-label">Surface Morphology &amp; Sources</span>
                  </div>
                  <div style={{ border: '1px solid var(--border-hairline)', borderRadius: '8px', overflow: 'hidden' }}>
                    {[
                      { k: 'Albedo (α)', v: props.albedo, src: props.parameter_sources?.albedo },
                      { k: 'Vegetation (f_v)', v: `${(props.vegetation_fraction * 100).toFixed(1)}%`, src: props.parameter_sources?.vegetation_fraction },
                      { k: 'Impervious (f_i)', v: `${(props.impervious_fraction * 100).toFixed(1)}%`, src: props.parameter_sources?.impervious_fraction },
                      { k: 'Sky View (SVF)', v: props.sky_view_factor, src: props.parameter_sources?.sky_view_factor },
                      {
                        k: 'Area & Height',
                        v: `${props.area_sqm.toLocaleString()} m² · ${props.height_m != null ? `${props.height_m}m (${props.floors}F)` : `${props.floors}F`}`,
                        src: props.parameter_sources?.height_m || props.parameter_sources?.area_sqm,
                      },
                    ].map((row, i) => (
                      <div
                        key={row.k}
                        style={{
                          padding: '0.45rem 0.7rem',
                          borderTop: i > 0 ? '1px solid var(--border-hairline)' : 'none',
                          display: 'flex',
                          justifyContent: 'space-between',
                          alignItems: 'baseline',
                          gap: '0.5rem',
                          background: i % 2 === 0 ? '#FFFFFF' : 'var(--bg-canvas)',
                        }}
                      >
                        <div>
                          <div style={{ fontSize: '12px', color: 'var(--ink-secondary)' }}>{row.k}</div>
                          {row.src && <div style={{ fontSize: '10px', color: 'var(--ink-muted)' }}>{row.src}</div>}
                        </div>
                        <span className="mono-num" style={{ fontSize: '12px', fontWeight: 600, color: 'var(--ink-primary)', whiteSpace: 'nowrap' }}>
                          {row.v}
                        </span>
                      </div>
                    ))}
                  </div>
                </div>
              </>
            )}
          </div>
        </motion.aside>
      )}
    </AnimatePresence>
  );
}
