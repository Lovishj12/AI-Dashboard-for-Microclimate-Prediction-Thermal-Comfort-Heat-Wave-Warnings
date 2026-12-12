"""
Step 2 & 3: Comprehensive IIT Kharagpur Spatial & Environmental Dataset.
Compiles verified spatial landmarks, building footprints, land-use classifications,
and physical microclimate attributes across the IIT Kharagpur campus:
- Bounding Box: 22.308° N to 22.325° N, 87.295° E to 87.320° E (~2,100 acres)
- Physical Attributes per building/precinct:
  - category: Academic, Hostel, Administration, Sports/Open, Healthcare, Amenities
  - geometry_type: Polygon (or verified centroid with footprint radius)
  - albedo: surface solar reflectance (0.12 for dark asphalt/concrete to 0.40 for light gravel/roofs)
  - vegetation_fraction: tree canopy & grass cover in surrounding 100m buffer (0.05 to 0.75)
  - impervious_fraction: paved roads, asphalt, and concrete building footprint fraction
  - sky_view_factor (SVF): open sky visibility (0.40 for narrow canyons to 0.95 for open fields)
  - ac_penetration: central air conditioning fraction (0.10 for older hostels to 0.90 for research labs)
  - estimated_footfall: human density rating (Low, Medium, High, Very High)
  - vulnerability_baseline: inherent human exposure risk during extreme heat
"""

import json
import math
import re
from difflib import SequenceMatcher
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

DATA_DIR = Path("data")
DATA_DIR.mkdir(parents=True, exist_ok=True)

# 24 core verified campus buildings and spatial precincts
IIT_KGP_BUILDINGS = [
    {
        "id": "main_building",
        "name": "Main Administrative Building (Tower Block)",
        "category": "Administration",
        "latitude": 22.31949,
        "longitude": 87.31066,
        "floors": 3,
        "area_sqm": 8500,
        "albedo": 0.25,
        "vegetation_fraction": 0.35,
        "impervious_fraction": 0.65,
        "sky_view_factor": 0.70,
        "ac_penetration": 0.70,
        "estimated_footfall": "High",
        "vulnerability_baseline": "Medium",
        "notes": "Historic clock tower, administrative offices, central lawn"
    },
    {
        "id": "nalanda_complex",
        "name": "Nalanda Classroom Complex",
        "category": "Academic",
        "latitude": 22.31675,
        "longitude": 87.31703,
        "floors": 4,
        "area_sqm": 16000,
        "albedo": 0.30,
        "vegetation_fraction": 0.20,
        "impervious_fraction": 0.80,
        "sky_view_factor": 0.80,
        "ac_penetration": 0.90,
        "estimated_footfall": "Very High",
        "vulnerability_baseline": "High",
        "notes": "Primary lecture complex with high student density during class hours"
    },
    {
        "id": "takshashila_complex",
        "name": "Takshashila Academic Complex",
        "category": "Academic",
        "latitude": 22.31722,
        "longitude": 87.31225,
        "floors": 4,
        "area_sqm": 12000,
        "albedo": 0.28,
        "vegetation_fraction": 0.25,
        "impervious_fraction": 0.75,
        "sky_view_factor": 0.75,
        "ac_penetration": 0.85,
        "estimated_footfall": "High",
        "vulnerability_baseline": "Medium",
        "notes": "Multistory academic classrooms and examination centers"
    },
    {
        "id": "cse_department",
        "name": "Dept of Computer Science & Engineering",
        "category": "Academic",
        "latitude": 22.31778,
        "longitude": 87.30909,
        "floors": 3,
        "area_sqm": 6200,
        "albedo": 0.24,
        "vegetation_fraction": 0.30,
        "impervious_fraction": 0.70,
        "sky_view_factor": 0.65,
        "ac_penetration": 0.95,
        "estimated_footfall": "Medium",
        "vulnerability_baseline": "Low",
        "notes": "High AC heat rejection; mostly indoor air-conditioned computing labs"
    },
    {
        "id": "mechanical_engineering",
        "name": "Dept of Mechanical Engineering & Workshops",
        "category": "Academic",
        "latitude": 22.31893,
        "longitude": 87.31291,
        "floors": 2,
        "area_sqm": 11500,
        "albedo": 0.18,
        "vegetation_fraction": 0.15,
        "impervious_fraction": 0.85,
        "sky_view_factor": 0.72,
        "ac_penetration": 0.40,
        "estimated_footfall": "High",
        "vulnerability_baseline": "High",
        "notes": "Large industrial metal roofs, high thermal storage, lower AC coverage in workshop bays"
    },
    {
        "id": "kalidas_auditorium",
        "name": "Kalidas Auditorium",
        "category": "Amenities",
        "latitude": 22.31649,
        "longitude": 87.31069,
        "floors": 2,
        "area_sqm": 4500,
        "albedo": 0.25,
        "vegetation_fraction": 0.32,
        "impervious_fraction": 0.68,
        "sky_view_factor": 0.75,
        "ac_penetration": 0.80,
        "estimated_footfall": "Medium",
        "vulnerability_baseline": "Low",
        "notes": "Large auditorium space with concrete plaza surrounding"
    },
    {
        "id": "nehru_hall",
        "name": "Nehru Hall of Residence (PAN Loop)",
        "category": "Hostel",
        "latitude": 22.31979,
        "longitude": 87.29861,
        "floors": 3,
        "area_sqm": 13000,
        "albedo": 0.20,
        "vegetation_fraction": 0.50,
        "impervious_fraction": 0.50,
        "sky_view_factor": 0.60,
        "ac_penetration": 0.15,
        "estimated_footfall": "High",
        "vulnerability_baseline": "Very High",
        "notes": "Student residential hall; high nocturnal thermal exposure; relies on natural ventilation"
    },
    {
        "id": "patel_hall",
        "name": "Patel Hall of Residence (PAN Loop)",
        "category": "Hostel",
        "latitude": 22.32011,
        "longitude": 87.29968,
        "floors": 3,
        "area_sqm": 12500,
        "albedo": 0.20,
        "vegetation_fraction": 0.48,
        "impervious_fraction": 0.52,
        "sky_view_factor": 0.62,
        "ac_penetration": 0.15,
        "estimated_footfall": "High",
        "vulnerability_baseline": "Very High",
        "notes": "Student residential hall; substantial evening heat trap in top-floor rooms"
    },
    {
        "id": "azad_hall",
        "name": "Azad Hall of Residence (PAN Loop)",
        "category": "Hostel",
        "latitude": 22.31810,
        "longitude": 87.29847,
        "floors": 3,
        "area_sqm": 12000,
        "albedo": 0.20,
        "vegetation_fraction": 0.52,
        "impervious_fraction": 0.48,
        "sky_view_factor": 0.60,
        "ac_penetration": 0.15,
        "estimated_footfall": "High",
        "vulnerability_baseline": "Very High",
        "notes": "Student residential hall; high non-AC population exposure"
    },
    {
        "id": "rp_hall",
        "name": "Rajendra Prasad (RP) Hall of Residence",
        "category": "Hostel",
        "latitude": 22.32174,
        "longitude": 87.30809,
        "floors": 3,
        "area_sqm": 14500,
        "albedo": 0.22,
        "vegetation_fraction": 0.40,
        "impervious_fraction": 0.60,
        "sky_view_factor": 0.65,
        "ac_penetration": 0.20,
        "estimated_footfall": "High",
        "vulnerability_baseline": "Very High",
        "notes": "Located on Boundary Road with high residential density"
    },
    {
        "id": "rk_hall",
        "name": "Radhakrishnan (RK) Hall of Residence",
        "category": "Hostel",
        "latitude": 22.32216,
        "longitude": 87.30620,
        "floors": 3,
        "area_sqm": 14000,
        "albedo": 0.22,
        "vegetation_fraction": 0.42,
        "impervious_fraction": 0.58,
        "sky_view_factor": 0.64,
        "ac_penetration": 0.20,
        "estimated_footfall": "High",
        "vulnerability_baseline": "Very High",
        "notes": "Older residential hall; prone to daytime heat buildup on terrace slab"
    },
    {
        "id": "lbs_hall",
        "name": "Lal Bahadur Shastri (LBS) Hall",
        "category": "Hostel",
        "latitude": 22.321245,
        "longitude": 87.298963,
        "floors": 4,
        "area_sqm": 22000,
        "albedo": 0.26,
        "vegetation_fraction": 0.35,
        "impervious_fraction": 0.65,
        "sky_view_factor": 0.72,
        "ac_penetration": 0.25,
        "estimated_footfall": "Very High",
        "vulnerability_baseline": "High",
        "notes": "Large modern multi-block hostel housing ~2000 students"
    },
    {
        "id": "mmm_hall",
        "name": "Madan Mohan Malaviya (MMM) Hall of Residence",
        "category": "Hostel",
        "latitude": 22.321487,
        "longitude": 87.301881,
        "floors": 4,
        "area_sqm": 18000,
        "albedo": 0.25,
        "vegetation_fraction": 0.30,
        "impervious_fraction": 0.70,
        "sky_view_factor": 0.70,
        "ac_penetration": 0.20,
        "estimated_footfall": "Very High",
        "vulnerability_baseline": "High",
        "notes": "Large multi-wing residential hostel near LBS Hall"
    },
    {
        "id": "llr_hall",
        "name": "Lala Lajpat Rai (LLR) Hall of Residence",
        "category": "Hostel",
        "latitude": 22.321653,
        "longitude": 87.303159,
        "floors": 3,
        "area_sqm": 11000,
        "albedo": 0.23,
        "vegetation_fraction": 0.35,
        "impervious_fraction": 0.65,
        "sky_view_factor": 0.68,
        "ac_penetration": 0.15,
        "estimated_footfall": "High",
        "vulnerability_baseline": "High",
        "notes": "Traditional residential hostel block"
    },
    {
        "id": "ms_hall",
        "name": "Meghnad Saha (MS) Hall of Residence",
        "category": "Hostel",
        "latitude": 22.321867,
        "longitude": 87.304785,
        "floors": 3,
        "area_sqm": 12500,
        "albedo": 0.24,
        "vegetation_fraction": 0.32,
        "impervious_fraction": 0.68,
        "sky_view_factor": 0.66,
        "ac_penetration": 0.18,
        "estimated_footfall": "High",
        "vulnerability_baseline": "High",
        "notes": "Multi-wing residential hostel with central courtyard"
    },
    {
        "id": "vs_hall",
        "name": "Vidyasagar (VS) Hall of Residence",
        "category": "Hostel",
        "latitude": 22.319816,
        "longitude": 87.304584,
        "floors": 3,
        "area_sqm": 10500,
        "albedo": 0.23,
        "vegetation_fraction": 0.38,
        "impervious_fraction": 0.62,
        "sky_view_factor": 0.69,
        "ac_penetration": 0.15,
        "estimated_footfall": "High",
        "vulnerability_baseline": "High",
        "notes": "Residential hostel near Scholars' Avenue"
    },
    {
        "id": "hjb_hall",
        "name": "Homi Jehangir Bhabha (HJB) Hall of Residence",
        "category": "Hostel",
        "latitude": 22.319583,
        "longitude": 87.302215,
        "floors": 3,
        "area_sqm": 10000,
        "albedo": 0.24,
        "vegetation_fraction": 0.36,
        "impervious_fraction": 0.64,
        "sky_view_factor": 0.70,
        "ac_penetration": 0.15,
        "estimated_footfall": "High",
        "vulnerability_baseline": "High",
        "notes": "Residential hostel adjacent to Jnan Ghosh Stadium"
    },
    {
        "id": "mt_hall",
        "name": "Mother Teresa (MT) Hall of Residence",
        "category": "Hostel",
        "latitude": 22.317647,
        "longitude": 87.306191,
        "floors": 4,
        "area_sqm": 11000,
        "albedo": 0.26,
        "vegetation_fraction": 0.34,
        "impervious_fraction": 0.66,
        "sky_view_factor": 0.71,
        "ac_penetration": 0.25,
        "estimated_footfall": "High",
        "vulnerability_baseline": "High",
        "notes": "Women's residential hall of residence"
    },
    {
        "id": "ig_hall",
        "name": "Indira Gandhi (IGH) Hall of Residence",
        "category": "Hostel",
        "latitude": 22.317777,
        "longitude": 87.306913,
        "floors": 3,
        "area_sqm": 9000,
        "albedo": 0.25,
        "vegetation_fraction": 0.36,
        "impervious_fraction": 0.64,
        "sky_view_factor": 0.72,
        "ac_penetration": 0.20,
        "estimated_footfall": "High",
        "vulnerability_baseline": "High",
        "notes": "Women's residential hall adjacent to MT and SN Halls"
    },
    {
        "id": "sn_hall",
        "name": "Sarojini Naidu (SN) Hall of Residence",
        "category": "Hostel",
        "latitude": 22.318354,
        "longitude": 87.307487,
        "floors": 3,
        "area_sqm": 10000,
        "albedo": 0.25,
        "vegetation_fraction": 0.38,
        "impervious_fraction": 0.62,
        "sky_view_factor": 0.71,
        "ac_penetration": 0.20,
        "estimated_footfall": "High",
        "vulnerability_baseline": "High",
        "notes": "Women's residential hall near Main Building"
    },
    {
        "id": "brh_hall",
        "name": "B. R. Ambedkar (BRH) Hall of Residence",
        "category": "Hostel",
        "latitude": 22.316625,
        "longitude": 87.295363,
        "floors": 4,
        "area_sqm": 16000,
        "albedo": 0.26,
        "vegetation_fraction": 0.32,
        "impervious_fraction": 0.68,
        "sky_view_factor": 0.72,
        "ac_penetration": 0.22,
        "estimated_footfall": "Very High",
        "vulnerability_baseline": "High",
        "notes": "Large residential hostel on the western campus"
    },
    {
        "id": "bc_roy_hospital",
        "name": "Dr. B. C. Roy Technology Hospital",
        "category": "Healthcare",
        "latitude": 22.31668,
        "longitude": 87.30044,
        "floors": 2,
        "area_sqm": 5000,
        "albedo": 0.30,
        "vegetation_fraction": 0.45,
        "impervious_fraction": 0.55,
        "sky_view_factor": 0.70,
        "ac_penetration": 0.80,
        "estimated_footfall": "High",
        "vulnerability_baseline": "Critical",
        "notes": "Primary campus healthcare facility; vulnerable patients sensitive to heat stress"
    },
    {
        "id": "technology_guest_house",
        "name": "Technology Guest House",
        "category": "Amenities",
        "latitude": 22.31589,
        "longitude": 87.30401,
        "floors": 3,
        "area_sqm": 6500,
        "albedo": 0.28,
        "vegetation_fraction": 0.48,
        "impervious_fraction": 0.52,
        "sky_view_factor": 0.66,
        "ac_penetration": 0.90,
        "estimated_footfall": "Medium",
        "vulnerability_baseline": "Low",
        "notes": "Well-shaded garden campus context with high air-conditioning coverage"
    },
    {
        "id": "tata_sports_complex",
        "name": "Tata Sports Complex & Swimming Pool",
        "category": "Sports/Open",
        "latitude": 22.31579,
        "longitude": 87.30885,
        "floors": 1,
        "area_sqm": 18000,
        "albedo": 0.20,
        "vegetation_fraction": 0.35,
        "impervious_fraction": 0.65,
        "sky_view_factor": 0.90,
        "ac_penetration": 0.20,
        "estimated_footfall": "High",
        "vulnerability_baseline": "Extreme",
        "notes": "Outdoor sports courts, tennis courts, and track; zero afternoon shade"
    },
    {
        "id": "jnan_ghosh_stadium",
        "name": "Jnan Ghosh Stadium (Main Athletic Ground)",
        "category": "Sports/Open",
        "latitude": 22.31816,
        "longitude": 87.30419,
        "floors": 1,
        "area_sqm": 35000,
        "albedo": 0.22,
        "vegetation_fraction": 0.65,
        "impervious_fraction": 0.35,
        "sky_view_factor": 0.95,
        "ac_penetration": 0.05,
        "estimated_footfall": "Medium",
        "vulnerability_baseline": "Extreme",
        "notes": "Massive open turf field; intense direct solar irradiance exposure during midday"
    },
    {
        "id": "gymkhana",
        "name": "Technology Students Gymkhana",
        "category": "Amenities",
        "latitude": 22.318624,
        "longitude": 87.302369,
        "floors": 2,
        "area_sqm": 4200,
        "albedo": 0.25,
        "vegetation_fraction": 0.40,
        "impervious_fraction": 0.60,
        "sky_view_factor": 0.72,
        "ac_penetration": 0.40,
        "estimated_footfall": "High",
        "vulnerability_baseline": "Medium",
        "notes": "Hub of student extracurricular activities, outdoor courts, and plaza"
    }
]

def build_geojson_polygon(lat: float, lon: float, size_m: float = 80.0) -> list:
    """
    Creates a square polygon coordinate loop for visualization from centroid.
    1 deg latitude ~ 111,000 m; 1 deg longitude ~ 111,000 * cos(22.31) ~ 102,700 m.
    """
    d_lat = (size_m / 2.0) / 111000.0
    d_lon = (size_m / 2.0) / 102700.0
    return [
        [round(lon - d_lon, 6), round(lat - d_lat, 6)],
        [round(lon + d_lon, 6), round(lat - d_lat, 6)],
        [round(lon + d_lon, 6), round(lat + d_lat, 6)],
        [round(lon - d_lon, 6), round(lat + d_lat, 6)],
        [round(lon - d_lon, 6), round(lat - d_lat, 6)]
    ]

def _ring_area_sqm(ring: List[List[float]]) -> float:
    """Computes approximate planar polygon area in m² from [lon, lat] ring."""
    if len(ring) < 3:
        return 0.0
    area = 0.0
    for i in range(len(ring) - 1):
        x1, y1 = ring[i][0] * 102700.0, ring[i][1] * 111000.0
        x2, y2 = ring[i + 1][0] * 102700.0, ring[i + 1][1] * 111000.0
        area += x1 * y2 - x2 * y1
    return abs(area) * 0.5


def _ensure_closed_ring(coords: List[List[float]]) -> List[List[float]]:
    if not coords:
        return coords
    rounded = [[round(float(c[0]), 6), round(float(c[1]), 6)] for c in coords]
    if rounded[0] != rounded[-1]:
        rounded.append(rounded[0])
    return rounded


def _point_in_ring(lon: float, lat: float, ring: List[List[float]]) -> bool:
    """Ray-casting point-in-polygon check on a [lon, lat] ring."""
    inside = False
    n = len(ring)
    if n < 3:
        return False
    j = n - 1
    for i in range(n):
        xi, yi = ring[i][0], ring[i][1]
        xj, yj = ring[j][0], ring[j][1]
        if ((yi > lat) != (yj > lat)) and (lon < (xj - xi) * (lat - yi) / ((yj - yi) or 1e-12) + xi):
            inside = not inside
        j = i
    return inside


def _point_in_geometry(lon: float, lat: float, geom: Dict[str, Any]) -> bool:
    """Checks if (lon, lat) is inside a Polygon or MultiPolygon (respecting inner holes)."""
    gtype = geom.get("type")
    coords = geom.get("coordinates", [])
    polys = [coords] if gtype == "Polygon" else (coords if gtype == "MultiPolygon" else [])
    for poly in polys:
        if not poly or not _point_in_ring(lon, lat, poly[0]):
            continue
        in_hole = any(_point_in_ring(lon, lat, hole) for hole in poly[1:])
        if not in_hole:
            return True
    return False


def _geometry_area_sqm(geom: Dict[str, Any]) -> float:
    gtype = geom.get("type")
    coords = geom.get("coordinates", [])
    polys = [coords] if gtype == "Polygon" else (coords if gtype == "MultiPolygon" else [])
    total = 0.0
    for poly in polys:
        if poly:
            total += _ring_area_sqm(poly[0])
            for hole in poly[1:]:
                total -= _ring_area_sqm(hole)
    return max(0.0, total)


def _geometry_centroid(geom: Dict[str, Any]) -> Tuple[float, float]:
    gtype = geom.get("type")
    coords = geom.get("coordinates", [])
    ring = coords[0] if gtype == "Polygon" else (coords[0][0] if gtype == "MultiPolygon" and coords else [])
    if not ring:
        return 0.0, 0.0
    pts = ring[:-1] if len(ring) > 1 and ring[0] == ring[-1] else ring
    return sum(p[1] for p in pts) / len(pts), sum(p[0] for p in pts) / len(pts)


def _dist_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    return math.hypot((lat1 - lat2) * 111000.0, (lon1 - lon2) * 102700.0)


def _dist_to_geometry_m(lat: float, lon: float, geom: Dict[str, Any]) -> float:
    """Returns 0 if inside, otherwise minimum distance in meters to vertices or centroid."""
    if _point_in_geometry(lon, lat, geom):
        return 0.0
    gtype = geom.get("type")
    coords = geom.get("coordinates", [])
    polys = [coords] if gtype == "Polygon" else (coords if gtype == "MultiPolygon" else [])
    best = 1e9
    for poly in polys:
        for ring in poly:
            for pt in ring:
                d = _dist_m(lat, lon, pt[1], pt[0])
                if d < best:
                    best = d
    clat, clon = _geometry_centroid(geom)
    return min(best, _dist_m(lat, lon, clat, clon))


def _stitch_segments_to_rings(segments: List[List[List[float]]]) -> List[List[List[float]]]:
    """Stitches OSM relation member segments into closed [lon, lat] rings."""
    rings: List[List[List[float]]] = []
    remaining = [list(seg) for seg in segments if len(seg) >= 2]
    while remaining:
        curr = remaining.pop(0)
        changed = True
        while changed and curr[0] != curr[-1]:
            changed = False
            for idx, seg in enumerate(remaining):
                if seg[0] == curr[-1]:
                    curr.extend(seg[1:])
                    remaining.pop(idx)
                    changed = True
                    break
                if seg[-1] == curr[-1]:
                    curr.extend(list(reversed(seg[:-1])))
                    remaining.pop(idx)
                    changed = True
                    break
                if seg[-1] == curr[0]:
                    curr = seg[:-1] + curr
                    remaining.pop(idx)
                    changed = True
                    break
                if seg[0] == curr[0]:
                    curr = list(reversed(seg[1:])) + curr
                    remaining.pop(idx)
                    changed = True
                    break
        if len(curr) >= 3:
            rings.append(_ensure_closed_ring(curr))
    return rings


def _reconstruct_osm_geometry(elem: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """Reconstructs a closed OSM way or multipolygon relation into GeoJSON Polygon/MultiPolygon."""
    etype = elem.get("type")
    if etype == "way":
        geom = elem.get("geometry", [])
        if len(geom) < 3:
            return None
        ring = _ensure_closed_ring([[p["lon"], p["lat"]] for p in geom])
        if len(ring) < 4:
            return None
        return {"type": "Polygon", "coordinates": [ring]}

    if etype == "relation":
        outer_segs: List[List[List[float]]] = []
        inner_segs: List[List[List[float]]] = []
        for m in elem.get("members", []):
            geom = m.get("geometry", [])
            if len(geom) < 2:
                continue
            seg = [[round(float(p["lon"]), 6), round(float(p["lat"]), 6)] for p in geom]
            if m.get("role") == "inner":
                inner_segs.append(seg)
            else:
                outer_segs.append(seg)
        outer_rings = _stitch_segments_to_rings(outer_segs)
        inner_rings = _stitch_segments_to_rings(inner_segs)
        if not outer_rings:
            return None
        if len(outer_rings) == 1:
            return {"type": "Polygon", "coordinates": [outer_rings[0]] + inner_rings}
        polys = []
        for outer in outer_rings:
            holes = [h for h in inner_rings if _point_in_ring(h[0][0], h[0][1], outer)]
            polys.append([outer] + holes)
        return {"type": "MultiPolygon", "coordinates": polys}
    return None


ABBREVIATION_ALIASES = {
    "rk": ["radhakrishnan"],
    "rp": ["rajendra prasad"],
    "lbs": ["lal bahadur shastri"],
    "mmm": ["madan mohan malaviya"],
    "vs": ["vidyasagar"],
    "hjb": ["homi jehangir bhabha"],
    "jcb": ["j c bose", "jagadish chandra bose"],
    "llr": ["lala lajpat rai"],
    "ms": ["meghnad saha"],
    "sn": ["sarojini naidu"],
    "ig": ["indira gandhi"],
    "igh": ["indira gandhi"],
    "mt": ["mother teresa", "mother terese"],
    "brh": ["b r ambedkar", "brh"],
    "cse": ["computer science and engineering", "computer science"],
    "tsg": ["technology students gymkhana", "gymkhana"],
    "main_building": ["main building", "iit kharagpur main building"],
    "nalanda": ["nalanda classroom complex", "nalanda"],
    "vikramshila": ["vikramshila"],
    "takshashila": ["takshashila complex", "takshashila"],
    "central_library": ["central library"],
    "tata_sports": ["tata sports complex"],
    "jnan_ghosh": ["jnan ghosh stadium"],
}


def _normalize_name(text: str) -> str:
    s = text.lower().replace("&", " and ")
    s = re.sub(r"\([^)]*\)", " ", s)
    s = re.sub(r"[^a-z0-9\s]", " ", s)
    stop = {"of", "the", "dept", "department", "complex", "hall", "residence", "and", "iit", "kharagpur", "kgp"}
    tokens = [t for t in s.split() if t not in stop]
    return " ".join(tokens)


def _name_match_score(b_id: str, b_name: str, osm_name: str) -> float:
    if not osm_name:
        return 0.0
    osm_low = osm_name.lower()
    norm_b = _normalize_name(b_name)
    norm_o = _normalize_name(osm_name)
    if norm_b and norm_b == norm_o:
        return 1.0

    # Check abbreviation/alias expansions
    candidates = [norm_b]
    for tok in re.split(r"[\s_]+", b_id.lower() + " " + b_name.lower()):
        for alias in ABBREVIATION_ALIASES.get(tok, []):
            candidates.append(_normalize_name(alias))
    for alias in ABBREVIATION_ALIASES.get(b_id.lower(), []):
        candidates.append(_normalize_name(alias))

    best = 0.0
    for cand in candidates:
        if not cand or not norm_o:
            continue
        if cand in norm_o or norm_o in cand or cand in osm_low:
            best = max(best, 0.92)
        best = max(best, SequenceMatcher(None, cand, norm_o).ratio())
    return best


def _load_osm_candidates() -> List[Dict[str, Any]]:
    """Loads OSM ways and multipolygon relations from local OSM datasets."""
    candidates: List[Dict[str, Any]] = []
    seen_ids = set()
    for fname in ["iit_kgp_osm_full.json", "iit_kgp_buildings_osm.json"]:
        fpath = DATA_DIR / fname
        if not fpath.exists():
            continue
        with open(fpath, "r", encoding="utf-8") as f:
            raw = json.load(f)
        for elem in raw.get("elements", []):
            key = f"{elem.get('type')}_{elem.get('id')}"
            if key in seen_ids:
                continue
            tags = elem.get("tags", {})
            name = tags.get("name", "")
            if name.strip().lower() == "indian institute of technology kharagpur":
                continue
            geom = _reconstruct_osm_geometry(elem)
            if not geom:
                continue
            area = _geometry_area_sqm(geom)
            if area > 400000.0:
                continue
            seen_ids.add(key)
            candidates.append({
                "osm_key": key,
                "name": name,
                "norm_name": _normalize_name(name) if name else "",
                "geometry": geom,
                "area_sqm": area,
                "centroid": _geometry_centroid(geom),
            })
    return candidates


def _merge_cluster_multipolygon(
    matched: Dict[str, Any],
    osm_candidates: List[Dict[str, Any]],
    cluster_radius_m: float = 250.0
) -> Tuple[Dict[str, Any], int]:
    """Step 4: Merges adjacent OSM building parts sharing the same name into a MultiPolygon."""
    if not matched["norm_name"]:
        return matched["geometry"], 1
    mlat, mlon = matched["centroid"]
    parts = [
        c for c in osm_candidates
        if c["norm_name"] == matched["norm_name"]
        and _dist_m(mlat, mlon, c["centroid"][0], c["centroid"][1]) <= cluster_radius_m
    ]
    if len(parts) <= 1:
        return matched["geometry"], 1

    poly_coords: List[Any] = []
    for p in parts:
        g = p["geometry"]
        if g["type"] == "Polygon":
            poly_coords.append(g["coordinates"])
        elif g["type"] == "MultiPolygon":
            poly_coords.extend(g["coordinates"])
    return {"type": "MultiPolygon", "coordinates": poly_coords}, len(parts)


def _match_building_to_osm(
    b: Dict[str, Any],
    osm_candidates: List[Dict[str, Any]],
    fallback_polys: Dict[str, Any]
) -> Tuple[Dict[str, Any], str]:
    """4-step OSM geometry matcher: PiP -> Fuzzy Name (75m) -> Nearest Footprint (50m, >=150m²) -> Square fallback."""
    lat, lon = b["latitude"], b["longitude"]

    # Step 1: Point-in-Polygon
    containing = [c for c in osm_candidates if _point_in_geometry(lon, lat, c["geometry"])]
    if containing:
        best = min(
            containing,
            key=lambda c: (-_name_match_score(b["id"], b["name"], c["name"]), c["area_sqm"])
        )
        geom, n_parts = _merge_cluster_multipolygon(best, osm_candidates)
        tag = f"Step 1 PiP ({best['osm_key']}, parts={n_parts})"
        return geom, tag

    # Step 2: Fuzzy Name + Proximity (75m)
    named_near = []
    for c in osm_candidates:
        if not c["name"]:
            continue
        d = _dist_to_geometry_m(lat, lon, c["geometry"])
        if d <= 75.0:
            score = _name_match_score(b["id"], b["name"], c["name"])
            if score >= 0.65:
                named_near.append((score, -d, c))
    if named_near:
        named_near.sort(key=lambda x: (x[0], x[1]), reverse=True)
        best = named_near[0][2]
        geom, n_parts = _merge_cluster_multipolygon(best, osm_candidates)
        tag = f"Step 2 FuzzyName ({best['osm_key']}, score={named_near[0][0]:.2f}, parts={n_parts})"
        return geom, tag

    # Step 3: Nearest Footprint (50m, area >= 150 m²)
    nearest_valid = []
    for c in osm_candidates:
        if c["area_sqm"] < 150.0:
            continue
        d = _dist_to_geometry_m(lat, lon, c["geometry"])
        if d <= 50.0:
            nearest_valid.append((d, c))
    if nearest_valid:
        nearest_valid.sort(key=lambda x: x[0])
        best = nearest_valid[0][1]
        geom, n_parts = _merge_cluster_multipolygon(best, osm_candidates)
        tag = f"Step 3 Nearest ({best['osm_key']}, dist={nearest_valid[0][0]:.1f}m)"
        return geom, tag

    # Optional pre-extracted OSM polygon cache (for buildings matched via Nominatim)
    if b["id"] in fallback_polys:
        ring = _ensure_closed_ring(fallback_polys[b["id"]])
        return {"type": "Polygon", "coordinates": [ring]}, "OSM Cache (Nominatim)"

    # Fallback: Square polygon
    side_m = max(50.0, min(140.0, (b["area_sqm"] ** 0.5)))
    poly_coords = build_geojson_polygon(lat, lon, side_m)
    return {"type": "Polygon", "coordinates": [poly_coords]}, "Fallback Square"


def _count_vertices(geom: Dict[str, Any]) -> int:
    gtype = geom.get("type")
    coords = geom.get("coordinates", [])
    if gtype == "Polygon":
        return sum(len(r) for r in coords)
    if gtype == "MultiPolygon":
        return sum(len(r) for poly in coords for r in poly)
    return 0


def _match_targeted_complex(
    b: Dict[str, Any],
    osm_candidates: List[Dict[str, Any]]
) -> Optional[Tuple[Dict[str, Any], List[str]]]:
    """
    Targeted multi-wing & courtyard matcher for MMM Hall, Main Building, and VS Hall.
    Searches within 150m of (latitude, longitude), ignoring tiny sheds < 100 m².
    """
    bid = b["id"]
    lat, lon = b["latitude"], b["longitude"]
    in_radius = [
        c for c in osm_candidates
        if c["area_sqm"] >= 100.0
        and _dist_m(lat, lon, c["centroid"][0], c["centroid"][1]) <= 150.0
    ]

    if bid == "mmm_hall":
        aliases = ("madan mohan malaviya", "mmm hall", "malaviya")
        parts = [c for c in in_radius if any(a in c["name"].lower() for a in aliases)]
    elif bid == "main_building":
        aliases = ("main building", "iit kharagpur - main building", "administrative")
        parts = [c for c in in_radius if any(a in c["name"].lower() for a in aliases)]
        if not parts and in_radius:
            parts = [max(in_radius, key=lambda c: c["area_sqm"])]
    elif bid == "vs_hall":
        aliases = ("vidyasagar", "vs hall")
        parts = [c for c in in_radius if any(a in c["name"].lower() for a in aliases)]
        if not parts:
            # Unnamed 5-wing VS Hall residential cluster (ways 1492008830-1492008834), excluding sports pitches
            vs_wing_ids = {f"way_{i}" for i in range(1492008830, 1492008835)}
            parts = [c for c in in_radius if c["osm_key"] in vs_wing_ids]
    else:
        return None

    if not parts:
        return None

    osm_ids = [p["osm_key"] for p in parts]
    if len(parts) == 1:
        return parts[0]["geometry"], osm_ids

    poly_coords: List[Any] = []
    for p in parts:
        g = p["geometry"]
        if g["type"] == "Polygon":
            poly_coords.append(g["coordinates"])
        elif g["type"] == "MultiPolygon":
            poly_coords.extend(g["coordinates"])
    return {"type": "MultiPolygon", "coordinates": poly_coords}, osm_ids


def generate_campus_spatial_dataset() -> dict:
    """
    Generates standard GeoJSON FeatureCollection of IIT Kharagpur campus buildings.
    Updates ONLY MMM Hall, Main Building, and VS Hall via targeted multi-wing OSM matching,
    preserving all other existing building geometries and properties unchanged.
    """
    osm_candidates = _load_osm_candidates()
    osm_polys_path = DATA_DIR / "osm_building_polygons.json"
    fallback_polys = {}
    if osm_polys_path.exists():
        with open(osm_polys_path, "r", encoding="utf-8") as f:
            fallback_polys = json.load(f)

    existing_geoms: Dict[str, Any] = {}
    existing_geojson_path = DATA_DIR / "iit_kgp_campus.geojson"
    if existing_geojson_path.exists():
        with open(existing_geojson_path, "r", encoding="utf-8") as f:
            existing_data = json.load(f)
        for feat in existing_data.get("features", []):
            fid = feat.get("properties", {}).get("id") or feat.get("id")
            if fid and feat.get("geometry"):
                existing_geoms[fid] = feat["geometry"]

    targeted_ids = {"mmm_hall", "main_building", "vs_hall"}
    features = []
    target_reports = []

    for b in IIT_KGP_BUILDINGS:
        if b["id"] in targeted_ids:
            matched = _match_targeted_complex(b, osm_candidates)
            if matched:
                geometry, osm_ids = matched
            else:
                geometry, _ = _match_building_to_osm(b, osm_candidates, fallback_polys)
                osm_ids = ["fallback"]
            n_parts = len(geometry["coordinates"]) if geometry["type"] == "MultiPolygon" else 1
            n_verts = _count_vertices(geometry)
            target_reports.append(
                f"  - {b['name']} ({b['id']}): osm_ids={osm_ids}, "
                f"type={geometry['type']}, parts={n_parts}, vertices={n_verts}"
            )
        elif b["id"] in existing_geoms:
            geometry = existing_geoms[b["id"]]
        else:
            geometry, _ = _match_building_to_osm(b, osm_candidates, fallback_polys)

        feature = {
            "type": "Feature",
            "id": b["id"],
            "geometry": geometry,
            "properties": {
                "id": b["id"],
                "name": b["name"],
                "category": b["category"],
                "latitude": b["latitude"],
                "longitude": b["longitude"],
                "floors": b["floors"],
                "area_sqm": b["area_sqm"],
                "albedo": b["albedo"],
                "vegetation_fraction": b["vegetation_fraction"],
                "impervious_fraction": b["impervious_fraction"],
                "sky_view_factor": b["sky_view_factor"],
                "ac_penetration": b["ac_penetration"],
                "estimated_footfall": b["estimated_footfall"],
                "vulnerability_baseline": b["vulnerability_baseline"],
                "notes": b["notes"],
                "verified_coordinates": True
            }
        }
        features.append(feature)

    print("Targeted OSM Geometry Verification (MMM Hall, Main Building, VS Hall):")
    for line in target_reports:
        print(line)
        
    geojson = {
        "type": "FeatureCollection",
        "crs": {
            "type": "name",
            "properties": {"name": "urn:ogc:def:crs:OGC:1.3:CRS84"}
        },
        "campus_metadata": {
            "institution": "Indian Institute of Technology Kharagpur",
            "location": "Kharagpur, Paschim Medinipur, West Bengal, India",
            "centroid": [22.3160, 87.3080],
            "bbox": [87.2950, 22.3080, 87.3220, 22.3250],
            "total_features": len(features),
            "sources": "OpenStreetMap, IIT KGP Campus Directory, BTP Local Climate Zone Modeling"
        },
        "features": features
    }
    return geojson

def save_spatial_dataset():
    geojson_data = generate_campus_spatial_dataset()
    out_path = DATA_DIR / "iit_kgp_campus.geojson"
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(geojson_data, f, indent=2)
    print(f"Generated and saved IIT KGP Spatial Dataset to {out_path} ({len(geojson_data['features'])} features)")
    return out_path

def sync_gee_morphology():
    """Updates morphology parameters in data/iit_kgp_campus.geojson from GEE without altering geometries."""
    from src.fetch_gee_morphology import fetch_and_update_gee_morphology
    return fetch_and_update_gee_morphology(DATA_DIR / "iit_kgp_campus.geojson")


if __name__ == "__main__":
    save_spatial_dataset()
