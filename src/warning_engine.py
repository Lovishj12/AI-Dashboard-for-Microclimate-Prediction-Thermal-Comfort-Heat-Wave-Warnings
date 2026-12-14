"""
Advanced Warning System & Multi-Horizon Forecast Engine (Phase 7).
Integrates:
1. Current environmental observations (T_db, RH, WS, Solar, Pressure).
2. Scientific thermodynamic state calculations (T_wb, T_dp, W, Enthalpy, Heat Index, sWBGT).
3. AI/ML Champion multi-horizon forecasting (h in {1, 3, 6, 24 hours}).
4. Official Multi-Tier Warning Rule Engines:
   - IMD Heat Wave Rules (Climatological normal departure & absolute thresholds).
   - NOAA/NWS Heat Index Alert Levels (Normal, Caution, Extreme Caution, Danger, Extreme Danger).
   - OSHA / ISO 7243 WBGT Occupational Risk Levels (Low, Moderate, High, Extreme).
   - Physiological Critical Wet-Bulb Warning (Twb >= 30°C Severe, >= 35°C Lethal).
5. Explainability & Traceability Generator:
   - Human-interpretable rationale detailing which parameters and thresholds triggered the warning.
   - Recommended actions for general public, municipal authorities, and outdoor workers.
"""

import json
import numpy as np
import pandas as pd
from typing import Dict, List, Optional, Tuple, Any

from src.config import load_config
from src.scientific_engine import (
    dew_point_temperature,
    wet_bulb_temperature,
    actual_vapor_pressure,
    humidity_ratio,
    specific_enthalpy,
    heat_index,
    simplified_wbgt,
    classify_heat_index,
    classify_wbgt,
    STANDARD_PRESSURE_HPA
)


class AdvancedWarningEngine:
    """
    Core warning engine combining physical thermodynamics and official meteorological guidelines.
    """
    def __init__(self, config: Optional[Dict] = None):
        self.config = config or load_config()
        self.locations = self.config["locations"]
        self.thresholds = self.config["warning_thresholds"]

    def evaluate_imd_heat_wave_status(
        self,
        location_key: str,
        current_t_max: float,
        month: int = 5
    ) -> Dict[str, Any]:
        """
        Evaluates current or predicted temperature against official IMD heat-wave criteria:
        1. Base threshold for plains: T_max >= 40.0°C.
        2. Absolute Criteria:
           - Heat Wave: T_max >= 45.0°C
           - Severe Heat Wave: T_max >= 47.0°C
        3. Departure from Normal Criteria:
           - Normal climatology loaded from config (e.g. May/June Safdarjung normal).
           - Departure 4.5°C to 6.4°C: Heat Wave
           - Departure > 6.4°C: Severe Heat Wave
        """
        loc_cfg = self.locations.get(location_key, {})
        base_t = self.thresholds["imd"]["plains_base_t_max"]
        
        # Determine applicable climatological normal
        if month == 6 and "imd_normal_max_t_june" in loc_cfg:
            normal_t = loc_cfg["imd_normal_max_t_june"]
        else:
            normal_t = loc_cfg.get("imd_normal_max_t_may", 40.0)
            
        departure = current_t_max - normal_t
        is_heat_wave = False
        is_severe = False
        reasons = []

        if current_t_max >= base_t:
            # Check absolute threshold
            if current_t_max >= self.thresholds["imd"]["heat_wave_absolute_severe"]:
                is_severe = True
                reasons.append(f"Absolute max temp ({current_t_max:.1f}°C) exceeds IMD Severe Heat Wave threshold (≥47.0°C)")
            elif current_t_max >= self.thresholds["imd"]["heat_wave_absolute_min"]:
                is_heat_wave = True
                reasons.append(f"Absolute max temp ({current_t_max:.1f}°C) exceeds IMD Heat Wave threshold (≥45.0°C)")
                
            # Check departure threshold
            if departure > self.thresholds["imd"]["heat_wave_departure_severe"]:
                is_severe = True
                reasons.append(f"Temperature departure (+{departure:.1f}°C) exceeds Severe Heat Wave normal (+6.4°C above {normal_t}°C)")
            elif departure >= self.thresholds["imd"]["heat_wave_departure_min"]:
                is_heat_wave = True
                reasons.append(f"Temperature departure (+{departure:.1f}°C) exceeds Heat Wave normal (+4.5°C above {normal_t}°C)")
        else:
            reasons.append(f"Max temp ({current_t_max:.1f}°C) below IMD plains base threshold ({base_t}°C)")

        if is_severe:
            status = "Severe Heat Wave"
            alert_color = "#900c3f"  # Maroon / Red
            severity_rank = 3
        elif is_heat_wave:
            status = "Heat Wave"
            alert_color = "#e74c3c"  # Red
            severity_rank = 2
        else:
            status = "No Heat Wave"
            alert_color = "#27ae60"  # Green
            severity_rank = 0

        return {
            "status": status,
            "severity_rank": severity_rank,
            "alert_color": alert_color,
            "current_max_t": round(current_t_max, 1),
            "climatological_normal_t": round(normal_t, 1),
            "departure_c": round(departure, 1),
            "reasons": reasons
        }

    def generate_comprehensive_warning(
        self,
        temperature_c: float,
        relative_humidity_pct: float,
        location_key: str,
        wind_speed_ms: float = 2.0,
        surface_pressure_hpa: float = STANDARD_PRESSURE_HPA,
        solar_radiation_wm2: float = 0.0,
        is_forecast: bool = False,
        horizon_hours: int = 0
    ) -> Dict[str, Any]:
        """
        Evaluates physical parameters through all thermodynamic and meteorological warning tiers,
        synthesizing an overall alert level with explainability and actionable guidance.
        """
        # 1. Physical Calculations
        t_dp = float(dew_point_temperature(temperature_c, relative_humidity_pct))
        t_wb = float(wet_bulb_temperature(temperature_c, relative_humidity_pct))
        hi = float(heat_index(temperature_c, relative_humidity_pct))
        swbgt = float(simplified_wbgt(temperature_c, relative_humidity_pct))
        w_ratio = float(humidity_ratio(t_dp, surface_pressure_hpa) * 1000.0)  # g/kg
        enthalpy = float(specific_enthalpy(temperature_c, w_ratio / 1000.0))

        # 2. Risk Classifications
        hi_category, hi_color = classify_heat_index(hi)
        wbgt_category, wbgt_color = classify_wbgt(swbgt)
        imd_eval = self.evaluate_imd_heat_wave_status(location_key, temperature_c)

        # 3. Critical Wet-Bulb Physiological Strain Check
        twb_critical = False
        twb_reason = None
        if t_wb >= 35.0:
            twb_critical = True
            twb_reason = f"CRITICAL LETHAL LIMIT: Wet-Bulb ({t_wb:.1f}°C) ≥ 35°C. Evaporative cooling mathematically impossible."
        elif t_wb >= 30.0:
            twb_critical = True
            twb_reason = f"SEVERE PHYSIOLOGICAL STRAIN: Wet-Bulb ({t_wb:.1f}°C) ≥ 30°C. Perspiration cooling severely impaired."

        # 4. Synthesize Overall Alert Level
        # Hierarchy: Critical Wet-Bulb > Severe Heat Wave / Extreme Danger HI > Heat Wave / Danger HI > Extreme Caution > Caution > Normal
        triggers = []
        action_recommendations = []

        if twb_critical:
            overall_level = "CRITICAL EMERGENCY"
            overall_color = "#512e5f"
            triggers.append(twb_reason)
            action_recommendations.extend([
                "Immediate indoor shelter with air conditioning required.",
                "Halt all physical exertion and outdoor labor.",
                "Provide active cooling (ice baths, mist fans) for exposed individuals."
            ])
        elif imd_eval["status"] == "Severe Heat Wave" or hi_category == "Extreme Danger":
            overall_level = "EXTREME DANGER"
            overall_color = "#900c3f"
            if imd_eval["status"] == "Severe Heat Wave":
                triggers.extend(imd_eval["reasons"])
            if hi_category == "Extreme Danger":
                triggers.append(f"NOAA Heat Index ({hi:.1f}°C) in Extreme Danger category (≥51°C)")
            action_recommendations.extend([
                "Heat stroke imminent with continued outdoor exposure.",
                "Enforce shutdown of outdoor construction and sports between 11:00 and 16:00.",
                "Municipalities should open public cooling shelters and supply drinking water."
            ])
        elif imd_eval["status"] == "Heat Wave" or hi_category == "Danger" or wbgt_category == "Extreme Risk":
            overall_level = "DANGER"
            overall_color = "#e74c3c"
            if imd_eval["status"] == "Heat Wave":
                triggers.extend(imd_eval["reasons"])
            if hi_category == "Danger":
                triggers.append(f"NOAA Heat Index ({hi:.1f}°C) in Danger zone (39°C - 51°C)")
            if wbgt_category == "Extreme Risk":
                triggers.append(f"Simplified WBGT ({swbgt:.1f}°C) in Extreme Risk zone (≥32.2°C)")
            action_recommendations.extend([
                "High probability of heat cramps and heat exhaustion.",
                "Mandatory 15-minute rest breaks per hour for outdoor workers.",
                "Stay hydrated and avoid direct sunlight during midday hours."
            ])
        elif hi_category == "Extreme Caution" or wbgt_category == "High Risk":
            overall_level = "EXTREME CAUTION"
            overall_color = "#e67e22"
            triggers.append(f"Heat Index ({hi:.1f}°C) in Extreme Caution (32°C - 39°C)")
            if wbgt_category == "High Risk":
                triggers.append(f"WBGT ({swbgt:.1f}°C) indicates High Risk for strenuous labor")
            action_recommendations.extend([
                "Fatigue possible with prolonged activity. Limit strenuous exercise.",
                "Ensure regular water consumption and shade access."
            ])
        elif hi_category == "Caution" or wbgt_category == "Moderate Risk":
            overall_level = "CAUTION"
            overall_color = "#f1c40f"
            triggers.append(f"Heat Index ({hi:.1f}°C) in Caution zone (27°C - 32°C)")
            action_recommendations.append("Normal activity acceptable with adequate hydration.")
        else:
            overall_level = "NORMAL"
            overall_color = "#2ecc71"
            triggers.append("Environmental conditions within acceptable thermal comfort envelope.")
            action_recommendations.append("No thermal stress restrictions.")

        return {
            "is_forecast": is_forecast,
            "horizon_hours": horizon_hours,
            "overall_level": overall_level,
            "overall_color": overall_color,
            "thermodynamic_state": {
                "temperature_c": round(temperature_c, 1),
                "relative_humidity_pct": round(relative_humidity_pct, 1),
                "dew_point_c": round(t_dp, 1),
                "wet_bulb_c": round(t_wb, 1),
                "humidity_ratio_g_kg": round(w_ratio, 2),
                "enthalpy_kj_kg": round(enthalpy, 1),
                "heat_index_c": round(hi, 1),
                "swbgt_c": round(swbgt, 1)
            },
            "category_assessments": {
                "imd_heat_wave": imd_eval,
                "noaa_heat_index": {
                    "category": hi_category,
                    "color": hi_color,
                    "value": round(hi, 1)
                },
                "osha_wbgt": {
                    "category": wbgt_category,
                    "color": wbgt_color,
                    "value": round(swbgt, 1)
                }
            },
            "explainability": {
                "primary_triggers": triggers,
                "action_recommendations": action_recommendations,
                "dominant_risk_factor": "Dry Ambient Convection" if (temperature_c >= 40.0 and relative_humidity_pct < 30.0) 
                                        else ("Moisture Evaporation Impedance" if t_wb >= 28.0 else "Normal Balance")
            }
        }

if __name__ == "__main__":
    engine = AdvancedWarningEngine()
    print("Testing Warning Engine on a severe simulated heat wave condition:")
    res = engine.generate_comprehensive_warning(
        temperature_c=46.2,
        relative_humidity_pct=35.0,
        location_key="kharagpur"
    )
    print("Overall Warning Level:", res["overall_level"])
    print("Primary Triggers:", json.dumps(res["explainability"]["primary_triggers"], indent=2))
    print("Action Recommendations:", json.dumps(res["explainability"]["action_recommendations"], indent=2))
