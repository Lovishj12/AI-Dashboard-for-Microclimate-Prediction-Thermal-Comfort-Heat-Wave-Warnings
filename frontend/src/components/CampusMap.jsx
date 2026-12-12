import React, { useState, useEffect, useMemo } from 'react';
import { MapContainer, TileLayer, Polygon, Tooltip, useMap } from 'react-leaflet';
import { Layers, Info } from 'lucide-react';
import L from 'leaflet';
import { API_BASE } from '../config';

/**
 * Smoothly flies Leaflet viewport to selected building polygon/multipolygon.
 */
function CampusViewportHandler({ selectedBuilding }) {
  const map = useMap();

  useEffect(() => {
    if (selectedBuilding && selectedBuilding.geometry) {
      let coords = selectedBuilding.geometry.coordinates;
      if (selectedBuilding.geometry.type === 'Polygon') {
        coords = coords[0] || [];
      } else if (selectedBuilding.geometry.type === 'MultiPolygon') {
        coords = coords.flatMap((poly) => poly[0] || []);
      }
      if (Array.isArray(coords) && coords.length > 0) {
        const latlngs = coords.map(([lng, lat]) => [lat, lng]);
        const bounds = L.latLngBounds(latlngs);
        map.flyToBounds(bounds, { padding: [80, 80], maxZoom: 17, duration: 0.9 });
      }
    }
  }, [selectedBuilding, map]);

  return null;
}

/**
 * Perceptual thermal palette:
 * Cool Sage/Teal (#0F766E) -> Soft Mint (#5EEAD4) -> Warm Sand (#E7DEC8) -> Amber (#D97706) -> Terracotta (#C2410C) -> Deep Vermilion (#991B1B)
 */
function getContinuousThermalColor(val, minVal, maxVal) {
  if (val === null || val === undefined || isNaN(val)) return '#78716C';
  const t = Math.max(0.0, Math.min(1.0, (val - minVal) / (maxVal - minVal || 1.0)));

  const stops = [
    { pos: 0.0, r: 15, g: 118, b: 110 },   // #0F766E Cool Sage/Teal
    { pos: 0.25, r: 94, g: 184, b: 168 },  // #5EB8A8 Soft Sage
    { pos: 0.48, r: 231, g: 222, b: 200 }, // #E7DEC8 Warm Sand
    { pos: 0.72, r: 217, g: 119, b: 6 },   // #D97706 Warm Amber
    { pos: 0.88, r: 194, g: 65, b: 12 },   // #C2410C Terracotta
    { pos: 1.0, r: 153, g: 27, b: 27 },    // #991B1B Deep Vermilion
  ];

  let lower = stops[0];
  let upper = stops[stops.length - 1];
  for (let i = 0; i < stops.length - 1; i++) {
    if (t >= stops[i].pos && t <= stops[i + 1].pos) {
      lower = stops[i];
      upper = stops[i + 1];
      break;
    }
  }

  const range = upper.pos - lower.pos || 1;
  const ratio = (t - lower.pos) / range;
  const r = Math.round(lower.r + (upper.r - lower.r) * ratio);
  const g = Math.round(lower.g + (upper.g - lower.g) * ratio);
  const b = Math.round(lower.b + (upper.b - lower.b) * ratio);

  return `rgb(${r}, ${g}, ${b})`;
}

export default function CampusMap({ selectedBuildingId, onSelectBuilding, mode = 'ai' }) {
  const [geoData, setGeoData] = useState(null);
  const [microclimateData, setMicroclimateData] = useState(null);
  const [layerMode, setLayerMode] = useState('air_temp');
  const [hoveredId, setHoveredId] = useState(null);

  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);

  const campusCenter = [22.3182, 87.3075];
  const defaultZoom = 15;

  useEffect(() => {
    async function fetchCampusData() {
      try {
        setLoading(true);
        setError(null);
        const [geoRes, microRes] = await Promise.all([
          fetch(`${API_BASE}/campus/buildings`),
          fetch(`${API_BASE}/campus/microclimate/current?mode=${mode}`),
        ]);

        if (!geoRes.ok) throw new Error(`GeoJSON fetch failed: HTTP ${geoRes.status}`);
        if (!microRes.ok) {
          let errDetail = `HTTP ${microRes.status}`;
          try {
            const errJson = await microRes.json();
            if (errJson.detail) errDetail += ` - ${typeof errJson.detail === 'string' ? errJson.detail : JSON.stringify(errJson.detail)}`;
          } catch (_) {}
          throw new Error(`Microclimate fetch failed: ${errDetail}`);
        }

        const geo = await geoRes.json();
        const micro = await microRes.json();

        setGeoData(geo);
        setMicroclimateData(micro);
      } catch (err) {
        console.error('Error fetching campus spatial data:', err);
        setError(err.message);
      } finally {
        setLoading(false);
      }
    }
    fetchCampusData();
  }, [mode]);

  const activeBuildings = useMemo(() => {
    return microclimateData?.buildings || [];
  }, [microclimateData]);

  const microclimateMap = useMemo(() => {
    const map = {};
    activeBuildings.forEach((b) => {
      map[b.id] = b;
    });
    return map;
  }, [activeBuildings]);

  const layerMeta = useMemo(() => {
    switch (layerMode) {
      case 'surface_temp':
        return {
          title: 'Surface Temperature (LST)',
          units: '°C',
          min: 22.0,
          max: 48.0,
          source: 'Sentinel-2 Albedo + Solar Energy Balance',
        };
      case 'air_temp':
        return {
          title: 'Downscaled Air Temperature',
          units: '°C',
          min: 18.0,
          max: 42.0,
          source: 'Open-Meteo Baseline + Morphology Perturbation',
        };
      case 'thermal_comfort':
        return {
          title: 'NOAA Heat Index',
          units: '°C',
          min: 22.0,
          max: 46.0,
          source: 'Rothfusz Vapor Pressure Coupling',
        };
      case 'temp_delta':
        return {
          title: 'Local UHI Anomaly (ΔT)',
          units: '°C',
          min: -1.5,
          max: 2.5,
          source: 'Albedo, NDVI, Impervious, SVF & HVAC Flux',
        };
      case 'vulnerability':
        return {
          title: 'Heat Vulnerability Index',
          units: 'pts',
          min: 15.0,
          max: 85.0,
          source: 'Hazard (40%) + AC Deficit (35%) + Footfall (25%)',
        };
      case 'ac_heat_rejection':
        return {
          title: 'HVAC Waste Heat Rejection',
          units: 'kW',
          min: 0.0,
          max: 1500.0,
          source: 'Dynamic PLR & Derated COP Balance',
        };
      case 'category':
      default:
        return {
          title: 'Campus Land-Use Typology',
          units: '',
          min: 0,
          max: 0,
          source: 'OpenStreetMap & IIT KGP Registry',
        };
    }
  }, [layerMode]);

  const getFeatureColor = (feature) => {
    const bId = feature.properties.id;
    const bObj = microclimateMap[bId];
    const micro = bObj?.microclimate;
    const ac = bObj?.ac_inventory;
    const cat = feature.properties.category;

    if (layerMode === 'category') {
      if (cat === 'Hostel') return '#6366F1';
      if (cat === 'Sports' || cat === 'Sports/Open') return '#0F766E';
      if (cat === 'Healthcare' || cat === 'Hospital') return '#C2410C';
      if (cat === 'Amenities') return '#D97706';
      if (cat === 'Administration') return '#334155';
      return '#2563EB';
    }

    if (layerMode === 'ac_heat_rejection') {
      return getContinuousThermalColor(ac ? ac.heat_rejection_kw : 0.0, layerMeta.min, layerMeta.max);
    }
    if (layerMode === 'surface_temp') {
      return getContinuousThermalColor(micro ? (micro.surface_temperature_c || micro.temperature_c + 2.5) : 30.0, layerMeta.min, layerMeta.max);
    }
    if (layerMode === 'air_temp') {
      return getContinuousThermalColor(micro ? micro.temperature_c : 28.0, layerMeta.min, layerMeta.max);
    }
    if (layerMode === 'thermal_comfort') {
      return getContinuousThermalColor(micro ? micro.heat_index_c : 32.0, layerMeta.min, layerMeta.max);
    }
    if (layerMode === 'temp_delta') {
      return getContinuousThermalColor(micro ? micro.temperature_delta_c : 0.0, layerMeta.min, layerMeta.max);
    }
    if (layerMode === 'vulnerability') {
      return getContinuousThermalColor(micro ? micro.vulnerability_score : 45.0, layerMeta.min, layerMeta.max);
    }
    return '#2563EB';
  };

  const getPolygonStyle = (feature) => {
    const id = feature.properties.id;
    const isSelected = selectedBuildingId === id;
    const isHovered = hoveredId === id;
    const fillColor = getFeatureColor(feature);

    return {
      fillColor,
      fillOpacity: isSelected ? 0.92 : isHovered ? 0.88 : 0.78,
      color: isSelected ? '#18181B' : isHovered ? '#3F3F46' : '#52524E',
      weight: isSelected ? 2.5 : isHovered ? 1.8 : 1.0,
    };
  };

  const selectedBuilding = geoData?.features?.find(
    (f) => f.properties.id === selectedBuildingId
  );

  return (
    <div style={{ position: 'relative', width: '100%', height: '100%' }}>
      {/* Loading Skeleton */}
      {loading && (
        <div
          className="paper-card"
          style={{
            height: 'clamp(520px, 68vh, 720px)',
            padding: '1.5rem',
            display: 'flex',
            flexDirection: 'column',
            justifyContent: 'space-between',
          }}
        >
          <div style={{ display: 'flex', justifyContent: 'space-between' }}>
            <div className="skeleton" style={{ width: '260px', height: '32px' }} />
            <div className="skeleton" style={{ width: '180px', height: '32px' }} />
          </div>
          <div className="skeleton" style={{ width: '100%', height: '78%' }} />
          <div className="skeleton" style={{ width: '320px', height: '24px' }} />
        </div>
      )}

      {/* Error State */}
      {error && (
        <div
          className="paper-card"
          style={{
            height: 'clamp(520px, 68vh, 720px)',
            display: 'flex',
            flexDirection: 'column',
            alignItems: 'center',
            justifyContent: 'center',
            gap: '0.5rem',
            color: '#991B1B',
            padding: '2rem',
          }}
        >
          <strong style={{ fontSize: '15px' }}>Unable to load campus spatial layer</strong>
          <span className="mono-num" style={{ fontSize: '12px', color: 'var(--ink-secondary)' }}>{error}</span>
        </div>
      )}

      {/* Map Hero Canvas */}
      {!loading && !error && geoData && (
        <div
          className="paper-card"
          style={{
            position: 'relative',
            height: 'clamp(520px, 68vh, 720px)',
            overflow: 'hidden',
          }}
        >
          {/* Floating Top-Left Layer Switcher */}
          <div
            style={{
              position: 'absolute',
              top: '12px',
              left: '54px',
              zIndex: 450,
              display: 'flex',
              alignItems: 'center',
              gap: '0.5rem',
              background: 'rgba(255, 255, 255, 0.95)',
              backdropFilter: 'blur(6px)',
              border: '1px solid var(--border-hairline)',
              borderRadius: '8px',
              padding: '0.35rem 0.65rem',
              boxShadow: 'var(--shadow-sm)',
            }}
          >
            <Layers size={14} strokeWidth={1.75} color="#52524E" />
            <span className="micro-label" style={{ marginRight: '0.15rem' }}>Layer</span>
            <select
              value={layerMode}
              onChange={(e) => setLayerMode(e.target.value)}
              aria-label="Map Thermal Layer"
              style={{
                border: 'none',
                background: 'transparent',
                color: 'var(--ink-primary)',
                fontFamily: 'var(--font-sans)',
                fontSize: '12.5px',
                fontWeight: 600,
                cursor: 'pointer',
                outline: 'none',
              }}
            >
              <option value="air_temp">Air Temperature (T_db °C)</option>
              <option value="temp_delta">Local UHI Anomaly (ΔT °C)</option>
              <option value="surface_temp">Surface Temperature (LST °C)</option>
              <option value="thermal_comfort">NOAA Heat Index (°C)</option>
              <option value="vulnerability">Heat Vulnerability Index (0–100)</option>
              <option value="ac_heat_rejection">HVAC Waste Heat (Q_reject kW)</option>
              <option value="category">Campus Land-Use Typology</option>
            </select>
            <span
              className="mono-num"
              style={{
                fontSize: '11px',
                color: 'var(--ink-muted)',
                borderLeft: '1px solid var(--border-hairline)',
                paddingLeft: '0.5rem',
              }}
            >
              {geoData.features.length} precincts
            </span>
          </div>

          {/* Floating Bottom-Left Horizontal Thermal Color-Bar Legend */}
          <div
            style={{
              position: 'absolute',
              bottom: '16px',
              left: '14px',
              zIndex: 450,
              background: 'rgba(255, 255, 255, 0.95)',
              backdropFilter: 'blur(6px)',
              border: '1px solid var(--border-hairline)',
              borderRadius: '8px',
              padding: '0.55rem 0.8rem',
              boxShadow: 'var(--shadow-sm)',
              minWidth: '250px',
              maxWidth: '340px',
            }}
          >
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '0.35rem', gap: '0.5rem' }}>
              <span style={{ fontSize: '11.5px', fontWeight: 700, color: 'var(--ink-primary)' }}>{layerMeta.title}</span>
              <span title={layerMeta.source} style={{ display: 'inline-flex', alignItems: 'center', color: 'var(--ink-muted)' }}>
                <Info size={12} strokeWidth={1.75} />
              </span>
            </div>

            {layerMode !== 'category' ? (
              <div>
                <div
                  style={{
                    width: '100%',
                    height: '8px',
                    borderRadius: '4px',
                    background: 'linear-gradient(to right, #0F766E, #5EB8A8, #E7DEC8, #D97706, #C2410C, #991B1B)',
                    border: '1px solid rgba(24, 24, 27, 0.1)',
                  }}
                />
                <div
                  className="mono-num"
                  style={{
                    display: 'flex',
                    justifyContent: 'space-between',
                    fontSize: '10.5px',
                    color: 'var(--ink-secondary)',
                    marginTop: '0.25rem',
                  }}
                >
                  <span>{layerMeta.min} {layerMeta.units}</span>
                  <span>{((layerMeta.min + layerMeta.max) / 2).toFixed(1)} {layerMeta.units}</span>
                  <span>{layerMeta.max} {layerMeta.units}</span>
                </div>
              </div>
            ) : (
              <div style={{ display: 'flex', flexWrap: 'wrap', gap: '0.55rem', fontSize: '11px', color: 'var(--ink-secondary)' }}>
                {[
                  ['Academic', '#2563EB'],
                  ['Hostel', '#6366F1'],
                  ['Sports/Open', '#0F766E'],
                  ['Amenities', '#D97706'],
                  ['Healthcare', '#C2410C'],
                ].map(([label, col]) => (
                  <span key={label} style={{ display: 'inline-flex', alignItems: 'center', gap: '4px' }}>
                    <span style={{ width: 8, height: 8, borderRadius: '2px', background: col }} />
                    {label}
                  </span>
                ))}
              </div>
            )}
          </div>

          <MapContainer
            center={campusCenter}
            zoom={defaultZoom}
            minZoom={14}
            maxZoom={19}
            scrollWheelZoom={true}
            style={{ height: '100%', width: '100%' }}
          >
            {/* OpenStreetMap Basemap (Crisp campus roads & labels up to zoom 19, muted via .leaflet-tile-pane CSS) */}
            <TileLayer
              attribution='&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors'
              url="https://tile.openstreetmap.org/{z}/{x}/{y}.png"
              maxNativeZoom={19}
              maxZoom={20}
            />

            <CampusViewportHandler selectedBuilding={selectedBuilding} />

            {geoData.features.map((feature) => {
              const latlngs =
                feature.geometry.type === 'MultiPolygon'
                  ? feature.geometry.coordinates.map((poly) =>
                      poly.map((ring) => ring.map(([lng, lat]) => [lat, lng]))
                    )
                  : feature.geometry.coordinates.map((ring) =>
                      ring.map(([lng, lat]) => [lat, lng])
                    );

              const props = feature.properties;
              const micro = microclimateMap[props.id]?.microclimate;
              const ac = microclimateMap[props.id]?.ac_inventory;

              return (
                <Polygon
                  key={props.id}
                  positions={latlngs}
                  pathOptions={getPolygonStyle(feature)}
                  eventHandlers={{
                    mouseover: () => setHoveredId(props.id),
                    mouseout: () => setHoveredId((prev) => (prev === props.id ? null : prev)),
                    click: () => {
                      if (onSelectBuilding) onSelectBuilding(props.id);
                    },
                  }}
                >
                  <Tooltip direction="top" offset={[0, -8]} opacity={0.98}>
                    <div style={{ minWidth: '175px' }}>
                      <div style={{ fontSize: '12px', fontWeight: 700, color: '#18181B', marginBottom: '2px' }}>
                        {props.name}
                      </div>
                      <div className="mono-num" style={{ fontSize: '11.5px', color: '#52524E' }}>
                        {layerMode === 'surface_temp' && micro
                          ? `LST: ${micro.surface_temperature_c || (micro.temperature_c + 2.5).toFixed(1)}°C`
                          : layerMode === 'air_temp' && micro
                          ? `Air: ${micro.temperature_c}°C (${micro.temperature_delta_c > 0 ? '+' : ''}${micro.temperature_delta_c}°C)`
                          : layerMode === 'thermal_comfort' && micro
                          ? `Heat Index: ${micro.heat_index_c}°C`
                          : layerMode === 'temp_delta' && micro
                          ? `ΔT: ${micro.temperature_delta_c > 0 ? '+' : ''}${micro.temperature_delta_c}°C`
                          : layerMode === 'vulnerability' && micro
                          ? `HVI: ${micro.vulnerability_score} / 100`
                          : layerMode === 'ac_heat_rejection' && ac
                          ? `Q_reject: ${ac.heat_rejection_kw} kW`
                          : props.category}
                      </div>
                    </div>
                  </Tooltip>
                </Polygon>
              );
            })}
          </MapContainer>
        </div>
      )}
    </div>
  );
}
