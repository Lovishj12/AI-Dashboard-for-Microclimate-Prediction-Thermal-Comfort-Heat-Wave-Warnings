import React, { useState } from 'react';

/**
 * Multi-parameter Temporal Trend Viewer.
 * Plots continuous 72 hours of Dry-Bulb Temperature, Heat Index, and Wet-Bulb for IIT Kharagpur.
 * Fully localized to Asia/Kolkata (IST, UTC+5:30).
 */
export default function TrendChart({
  series,
  dataSource = 'live_telemetry',
  dataSourceLabel,
  timezone = 'Asia/Kolkata',
  startTimestamp,
  endTimestamp,
}) {
  const [hoverIndex, setHoverIndex] = useState(null);

  if (!series || series.length === 0) {
    return (
      <div style={{ display: 'flex', flexDirection: 'column', gap: '0.6rem', padding: '1rem 0' }}>
        <div className="skeleton" style={{ height: '24px', width: '60%' }} />
        <div className="skeleton" style={{ height: '260px', width: '100%' }} />
      </div>
    );
  }

  const width = 580;
  const height = 360;
  const padding = { top: 32, right: 24, bottom: 50, left: 45 };

  const plotWidth = width - padding.left - padding.right;
  const plotHeight = height - padding.top - padding.bottom;

  const yMin = 15;
  const yMax = 50;

  const scaleX = (i) => padding.left + (i / Math.max(1, series.length - 1)) * plotWidth;
  const scaleY = (val) => padding.top + plotHeight - ((val - yMin) / (yMax - yMin)) * plotHeight;

  const makeLinePath = (key) => {
    return series
      .map((d, i) => `${i === 0 ? 'M' : 'L'} ${scaleX(i).toFixed(1)} ${scaleY(d[key]).toFixed(1)}`)
      .join(' ');
  };

  /**
   * Format timestamp in Asia/Kolkata time format: "DD MMM HH:mm" (e.g., "08 Oct 00:00")
   */
  const formatTickLabel = (tsStr) => {
    if (!tsStr) return '';
    try {
      // Handles both "YYYY-MM-DD HH:mm:ss" and ISO formats
      const cleanStr = tsStr.replace(' ', 'T');
      const d = new Date(cleanStr);
      if (isNaN(d.getTime())) {
        return tsStr.substring(5, 16);
      }
      return d.toLocaleDateString('en-GB', {
        day: '2-digit',
        month: 'short',
        hour: '2-digit',
        minute: '2-digit',
        hour12: false,
      });
    } catch {
      return tsStr.substring(5, 16);
    }
  };

  // Determine tick indices for exactly 4 evenly spaced points across the timeline: start, +24h, +48h, end (+72h)
  const tickIndices = [];
  if (series.length > 0) {
    tickIndices.push(0);
    if (series.length >= 3) {
      tickIndices.push(Math.round(series.length / 3));
      tickIndices.push(Math.round((2 * series.length) / 3));
    }
    tickIndices.push(series.length - 1);
  }

  const isLive = dataSource === 'live_telemetry';
  const badgeText = isLive ? 'LIVE TELEMETRY (IST)' : 'HISTORICAL BENCHMARK';
  const badgeColor = isLive ? '#0F766E' : '#B45309';
  const badgeBg = isLive ? '#CCFBF1' : '#FEF3C7';
  const badgeBorder = isLive ? '#5EEAD4' : '#FCD34D';

  const activePoint = hoverIndex !== null && series[hoverIndex] ? series[hoverIndex] : null;

  return (
    <div style={{ width: '100%' }}>
      {/* Telemetry Status Bar */}
      <div
        style={{
          display: 'flex',
          justifyContent: 'space-between',
          alignItems: 'center',
          marginBottom: '0.6rem',
          padding: '0.35rem 0.65rem',
          background: 'var(--bg-canvas)',
          borderRadius: '6px',
          border: '1px solid var(--border-hairline)',
        }}
      >
        <div style={{ display: 'flex', alignItems: 'center', gap: '0.45rem' }}>
          <span
            style={{
              fontSize: '10.5px',
              fontWeight: 700,
              padding: '2px 8px',
              borderRadius: '999px',
              color: badgeColor,
              backgroundColor: badgeBg,
              border: `1px solid ${badgeBorder}`,
              letterSpacing: '0.04em',
            }}
          >
            {badgeText}
          </span>
          <span className="mono-num" style={{ fontSize: '11.5px', color: 'var(--ink-secondary)' }}>
            {series.length}h • Asia/Kolkata (IST)
          </span>
        </div>

        <div className="mono-num" style={{ fontSize: '11px', color: 'var(--ink-muted)' }}>
          22.3149°N, 87.3105°E
        </div>
      </div>

      <svg
        viewBox={`0 0 ${width} ${height}`}
        style={{ width: '100%', height: 'auto', background: '#FFFFFF', borderRadius: '8px', border: '1px solid var(--border-hairline)' }}
        onMouseLeave={() => setHoverIndex(null)}
      >
        {/* Horizontal grid lines */}
        {[20, 30, 40, 50].map((v) => (
          <g key={`grid-y-${v}`}>
            <line
              x1={padding.left}
              y1={scaleY(v)}
              x2={padding.left + plotWidth}
              y2={scaleY(v)}
              stroke="#EAE8E1"
              strokeDasharray="3 3"
            />
            <text
              x={padding.left - 6}
              y={scaleY(v) + 3}
              fill="#71716A"
              fontSize="10"
              textAnchor="end"
              fontFamily="JetBrains Mono, monospace"
            >
              {v}°C
            </text>
          </g>
        ))}

        {/* IMD 45°C Heat wave line */}
        <line
          x1={padding.left}
          y1={scaleY(45)}
          x2={padding.left + plotWidth}
          y2={scaleY(45)}
          stroke="rgba(153, 27, 27, 0.35)"
          strokeDasharray="4 2"
        />
        <text
          x={padding.left + plotWidth - 4}
          y={scaleY(45) - 4}
          fill="#991B1B"
          fontSize="8.5"
          textAnchor="end"
          fontFamily="Plus Jakarta Sans, sans-serif"
        >
          IMD Heat Wave Threshold (45°C)
        </text>

        {/* Series Lines */}
        <path d={makeLinePath('heat_index_c')} fill="none" stroke="#C2410C" strokeWidth="2.1" />
        <path d={makeLinePath('temperature_c')} fill="none" stroke="#D97706" strokeWidth="1.8" />
        <path d={makeLinePath('wet_bulb_c')} fill="none" stroke="#0F766E" strokeWidth="1.7" />

        {/* Axes */}
        <line
          x1={padding.left}
          y1={padding.top + plotHeight}
          x2={padding.left + plotWidth}
          y2={padding.top + plotHeight}
          stroke="#CFCBC1"
        />
        <line
          x1={padding.left}
          y1={padding.top}
          x2={padding.left}
          y2={padding.top + plotHeight}
          stroke="#CFCBC1"
        />

        {/* Interactive Hover Vertical Cursor */}
        {activePoint && hoverIndex !== null && (
          <g>
            <line
              x1={scaleX(hoverIndex)}
              y1={padding.top}
              x2={scaleX(hoverIndex)}
              y2={padding.top + plotHeight}
              stroke="#71716A"
              strokeDasharray="2 2"
            />
            <circle cx={scaleX(hoverIndex)} cy={scaleY(activePoint.heat_index_c)} r="3.5" fill="#C2410C" />
            <circle cx={scaleX(hoverIndex)} cy={scaleY(activePoint.temperature_c)} r="3.5" fill="#D97706" />
            <circle cx={scaleX(hoverIndex)} cy={scaleY(activePoint.wet_bulb_c)} r="3.5" fill="#0F766E" />
          </g>
        )}

        {/* X Axis Time Labels in Asia/Kolkata */}
        {tickIndices.map((idx) => {
          const item = series[idx];
          if (!item) return null;
          const formatted = formatTickLabel(item.timestamp);
          const isFirst = idx === 0;
          const isLast = idx === series.length - 1;
          const textAnchor = isFirst ? 'start' : isLast ? 'end' : 'middle';
          const xPos = scaleX(idx);

          return (
            <text
              key={`x-lbl-${idx}`}
              x={xPos}
              y={padding.top + plotHeight + 18}
              fill="#71716A"
              fontSize="9"
              textAnchor={textAnchor}
              fontFamily="JetBrains Mono, monospace"
            >
              {formatted}
            </text>
          );
        })}

        {/* Timezone label on bottom axis */}
        <text
          x={padding.left + plotWidth / 2}
          y={height - 8}
          fill="#71716A"
          fontSize="9"
          textAnchor="middle"
          fontFamily="Plus Jakarta Sans, sans-serif"
        >
          Timeline: 72 Hours (IST / Asia/Kolkata)
        </text>

        {/* Invisible Overlay Bars for Crisp Mouse Hover Tracking */}
        {series.map((d, i) => {
          const barW = plotWidth / series.length;
          const barX = padding.left + i * barW;
          return (
            <rect
              key={`hover-col-${i}`}
              x={barX}
              y={padding.top}
              width={barW}
              height={plotHeight}
              fill="transparent"
              style={{ cursor: 'crosshair' }}
              onMouseEnter={() => setHoverIndex(i)}
            />
          );
        })}
      </svg>

      {/* Active Point Readout / Tooltip Banner */}
      {activePoint ? (
        <div
          className="mono-num"
          style={{
            display: 'flex',
            justifyContent: 'space-between',
            alignItems: 'center',
            marginTop: '0.45rem',
            padding: '0.4rem 0.8rem',
            background: '#FFFFFF',
            borderRadius: '6px',
            fontSize: '12px',
            border: '1px solid var(--border-hairline)',
            boxShadow: 'var(--shadow-xs)',
          }}
        >
          <span style={{ color: 'var(--ink-secondary)' }}>
            {activePoint.timestamp} IST
          </span>
          <span style={{ color: '#C2410C' }}>
            HI: <strong>{activePoint.heat_index_c}°C</strong>
          </span>
          <span style={{ color: '#D97706' }}>
            T_db: <strong>{activePoint.temperature_c}°C</strong>
          </span>
          <span style={{ color: '#0F766E' }}>
            T_wb: <strong>{activePoint.wet_bulb_c}°C</strong>
          </span>
          <span style={{ color: 'var(--ink-muted)' }}>
            RH: {activePoint.relative_humidity_pct}%
          </span>
        </div>
      ) : (
        <div
          style={{
            display: 'flex',
            gap: '1.2rem',
            justifyContent: 'center',
            marginTop: '0.55rem',
            fontSize: '12px',
            color: 'var(--ink-secondary)',
          }}
        >
          <span style={{ display: 'flex', alignItems: 'center', gap: '5px' }}>
            <span style={{ width: 12, height: 2.5, background: '#C2410C' }} /> NOAA Heat Index
          </span>
          <span style={{ display: 'flex', alignItems: 'center', gap: '5px' }}>
            <span style={{ width: 12, height: 2, background: '#D97706' }} /> Dry-Bulb Temp (T_db)
          </span>
          <span style={{ display: 'flex', alignItems: 'center', gap: '5px' }}>
            <span style={{ width: 12, height: 2, background: '#0F766E' }} /> Wet-Bulb Temp (T_wb)
          </span>
        </div>
      )}
    </div>
  );
}

