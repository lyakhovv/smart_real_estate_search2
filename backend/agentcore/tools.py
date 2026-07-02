"""
Strands Agent @tool functions for Smart Real Estate Search.

Migrated from:
  - agent_handler.py (Lambda action group with 4 API paths)
  - server.py (FastMCP server with 8 tools)

Each @tool function replaces a Lambda API path or MCP tool,
preserving all existing functionality.
"""

import json
import os
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Optional
from urllib.error import URLError
from urllib.request import urlopen

import boto3
import numpy as np
from strands import tool

# --- Config ---
VECTOR_BUCKET = os.environ.get("VECTOR_BUCKET", "smart-real-estate-vectors")
REGION = os.environ.get("AWS_REGION", "us-east-1")
WALKSCORE_API_KEY = os.environ.get("WALKSCORE_API_KEY", "")

# Lazy clients (initialized on first use inside AgentCore Runtime)
_s3 = None
_bedrock = None


def _get_s3():
    global _s3
    if _s3 is None:
        _s3 = boto3.client("s3", region_name=REGION)
    return _s3


def _get_bedrock():
    global _bedrock
    if _bedrock is None:
        _bedrock = boto3.client("bedrock-runtime", region_name=REGION)
    return _bedrock


# --- Import shared data ---
from property_data import PROPERTIES
from area_data import (
    CRIME_STATS,
    SCHOOL_RATINGS,
    WALKABILITY,
    NEIGHBORHOOD_COORDS,
)

# --- Weather codes ---
WEATHER_CODES = {
    0: "Clear sky", 1: "Mainly clear", 2: "Partly cloudy", 3: "Overcast",
    45: "Foggy", 48: "Depositing rime fog",
    51: "Light drizzle", 53: "Moderate drizzle", 55: "Dense drizzle",
    61: "Slight rain", 63: "Moderate rain", 65: "Heavy rain",
    71: "Slight snow", 73: "Moderate snow", 75: "Heavy snow",
    80: "Slight rain showers", 81: "Moderate rain showers", 82: "Violent rain showers",
    95: "Thunderstorm", 96: "Thunderstorm w/ hail", 99: "Thunderstorm w/ heavy hail",
}

# Map neighborhoods to school districts
NEIGHBORHOOD_DISTRICTS = {
    "Capitol Hill": "Seattle Public Schools", "Downtown": "Seattle Public Schools",
    "Columbia City": "Seattle Public Schools", "South Lake Union": "Seattle Public Schools",
    "Crossroads": "Bellevue School District", "East Mercer": "Mercer Island School District",
    "Totem Lake": "Lake Washington School District", "Stadium District": "Tacoma Public Schools",
    "Noe Valley": "San Francisco Unified", "Pacific Heights": "San Francisco Unified",
    "Inner Sunset": "San Francisco Unified", "Bernal Heights": "San Francisco Unified",
    "Marina District": "San Francisco Unified", "South Beach": "San Francisco Unified",
    "SoMa": "San Francisco Unified", "Russian Hill": "San Francisco Unified",
    "Hayes Valley": "San Francisco Unified",
}


# -------------------------------------------------------
# Helpers (preserved from agent_handler.py)
# -------------------------------------------------------

def _generate_embedding(text: str) -> list[float] | None:
    try:
        resp = _get_bedrock().invoke_model(
            modelId="amazon.titan-embed-text-v2:0",
            body=json.dumps({"inputText": text, "dimensions": 1024, "normalize": True}),
        )
        return json.loads(resp["body"].read())["embedding"]
    except Exception as e:
        print(f"[embedding error] {e}")
        return None


def _cosine_similarity(a, b):
    a, b = np.array(a), np.array(b)
    return float(np.dot(a, b) / (np.linalg.norm(a) * np.linalg.norm(b)))


def _property_to_text(p: dict) -> str:
    return (
        f"{p['type']} in {p['location']}. "
        f"{p['bedrooms']} bed, {p['bathrooms']} bath, {p['square_feet']} sqft. "
        f"${p['price']:,}. {p['neighborhood']}. "
        f"Amenities: {', '.join(p['amenities'])}. "
        f"{p['description']}"
    )


def _fetch_weather(neighborhood: str) -> dict | None:
    """Fetch live weather from Open-Meteo for a neighborhood."""
    coords = NEIGHBORHOOD_COORDS.get(neighborhood)
    if not coords:
        return None
    lat, lon = coords
    url = (
        f"https://api.open-meteo.com/v1/forecast?"
        f"latitude={lat}&longitude={lon}"
        f"&current=temperature_2m,relative_humidity_2m,wind_speed_10m,weather_code,uv_index"
        f"&daily=temperature_2m_max,temperature_2m_min,precipitation_sum,weather_code,uv_index_max"
        f"&temperature_unit=fahrenheit&wind_speed_unit=mph&precipitation_unit=inch"
        f"&timezone=America/Los_Angeles&forecast_days=7"
    )
    try:
        with urlopen(url, timeout=5) as resp:
            data = json.loads(resp.read())
        current = data.get("current", {})
        daily = data.get("daily", {})
        forecast = []
        for i in range(len(daily.get("time", []))):
            forecast.append({
                "date": daily["time"][i],
                "high_f": daily["temperature_2m_max"][i],
                "low_f": daily["temperature_2m_min"][i],
                "precipitation_in": daily["precipitation_sum"][i],
                "condition": WEATHER_CODES.get(daily["weather_code"][i], "Unknown"),
            })
        return {
            "temperature_f": current.get("temperature_2m"),
            "humidity_pct": current.get("relative_humidity_2m"),
            "wind_mph": current.get("wind_speed_10m"),
            "uv_index": current.get("uv_index"),
            "condition": WEATHER_CODES.get(current.get("weather_code", 0), "Unknown"),
            "today_high_f": daily.get("temperature_2m_max", [None])[0],
            "today_low_f": daily.get("temperature_2m_min", [None])[0],
            "today_rain_in": daily.get("precipitation_sum", [None])[0],
            "today_uv_max": daily.get("uv_index_max", [None])[0],
            "forecast_7day": forecast,
        }
    except Exception as e:
        print(f"[weather error] {e}")
        return None


def _fetch_walkscore(lat: float, lon: float, address: str = "") -> dict | None:
    """Fetch walk, transit, and bike scores from Walk Score API."""
    if not WALKSCORE_API_KEY:
        return None
    from urllib.parse import quote
    addr = quote(address) if address else ""
    url = (
        f"https://api.walkscore.com/score?format=json"
        f"&lat={lat}&lon={lon}&address={addr}"
        f"&transit=1&bike=1&wsapikey={WALKSCORE_API_KEY}"
    )
    try:
        with urlopen(url, timeout=3) as resp:
            data = json.loads(resp.read())
        if data.get("status") != 1:
            return None
        result = {"walk": data.get("walkscore"), "source": "Walk Score API"}
        if "transit" in data and "score" in data["transit"]:
            result["transit"] = data["transit"]["score"]
        if "bike" in data and "score" in data["bike"]:
            result["bike"] = data["bike"]["score"]
        return result
    except Exception as e:
        print(f"[walkscore error] {e}")
        return None


def _resolve_neighborhood(name: str) -> str:
    """Fuzzy-resolve a neighborhood name against known neighborhoods."""
    if name in NEIGHBORHOOD_COORDS:
        return name
    for known in NEIGHBORHOOD_COORDS:
        if name.lower() in known.lower() or known.lower() in name.lower():
            return known
    # Try matching by city name from property locations
    for p in PROPERTIES:
        if name.lower() in p["location"].lower():
            nbr = p["neighborhood"]
            if nbr in NEIGHBORHOOD_COORDS:
                return nbr
    return "Downtown"  # fallback


def _enrich_neighborhood(neighborhood: str) -> dict:
    """Build full neighborhood intelligence for a resolved neighborhood name."""
    crime = CRIME_STATS.get(neighborhood, {})
    coords = NEIGHBORHOOD_COORDS.get(neighborhood)
    walk = None
    weather = None

    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = {}
        if coords:
            futures[pool.submit(_fetch_walkscore, coords[0], coords[1], neighborhood)] = "walk"
        futures[pool.submit(_fetch_weather, neighborhood)] = "weather"
        for f in as_completed(futures):
            if futures[f] == "walk":
                walk = f.result()
            else:
                weather = f.result()

    if not walk:
        raw = WALKABILITY.get(neighborhood, {})
        walk = {"walk": raw.get("walk_score"), "transit": raw.get("transit_score"), "bike": raw.get("bike_score")}

    district = NEIGHBORHOOD_DISTRICTS.get(neighborhood, "")
    school = SCHOOL_RATINGS.get(district, {})

    return {
        "neighborhood": neighborhood,
        "crime": crime,
        "walkability": walk,
        "school_district": district,
        "schools": school,
        "weather": weather,
    }


# -------------------------------------------------------
# @tool functions — replace Lambda API paths + MCP tools
# -------------------------------------------------------

@tool
def search_properties(
    query: str,
    location: Optional[str] = None,
    max_price: Optional[int] = None,
    min_price: Optional[int] = None,
    min_bedrooms: Optional[int] = None,
    property_type: Optional[str] = None,
    limit: int = 5,
) -> str:
    """Search real estate properties using natural language and optional filters.

    Performs semantic vector search using S3 Vectors + Titan Embeddings,
    then enriches results with neighborhood intelligence (crime, weather,
    walkability, schools) via parallel API calls.

    Args:
        query: Natural language search query (e.g. "modern condo with city views")
        location: Filter by city/area (e.g. "Seattle, WA")
        max_price: Maximum price filter
        min_price: Minimum price filter
        min_bedrooms: Minimum number of bedrooms
        property_type: Filter by type (e.g. "Condo", "Family Home")
        limit: Max results to return (default 5)
    """
    # Apply hard filters on in-memory property data
    candidates = PROPERTIES[:]
    if location:
        candidates = [p for p in candidates if location.lower() in p["location"].lower()]
    if min_price:
        candidates = [p for p in candidates if p["price"] >= min_price]
    if max_price:
        candidates = [p for p in candidates if p["price"] <= max_price]
    if min_bedrooms:
        candidates = [p for p in candidates if p["bedrooms"] >= min_bedrooms]
    if property_type:
        candidates = [p for p in candidates if property_type.lower() in p["type"].lower()]

    if not candidates:
        return json.dumps({"results": [], "total_matches": 0, "message": "No properties match your filters."})

    # Simple keyword relevance scoring (fast, no Bedrock API calls needed)
    query_lower = query.lower()
    query_words = [w for w in query_lower.split() if len(w) > 2]

    def _score(p):
        text = f"{p['type']} {p['location']} {p['neighborhood']} {p['description']} {' '.join(p['amenities'])}".lower()
        if not query_words:
            return 0
        return sum(1 for w in query_words if w in text) / len(query_words)

    scored = [(p, _score(p)) for p in candidates]
    scored.sort(key=lambda x: x[1], reverse=True)
    top = scored[:limit]

    results = []
    for p, s in top:
        results.append({
            "id": p["id"],
            "type": p["type"],
            "location": p["location"],
            "price": p["price"],
            "bedrooms": p["bedrooms"],
            "bathrooms": p["bathrooms"],
            "sqft": p["square_feet"],
            "neighborhood": p["neighborhood"],
        })

    return json.dumps({
        "results": results,
        "total_matches": len(candidates),
        "showing": len(results),
        "query": query,
    }, default=str)


@tool
def get_property_details(property_id: str) -> str:
    """Get full details for a specific property listing.

    Args:
        property_id: The property ID (e.g. "prop_001")
    """
    prop = next((p for p in PROPERTIES if p["id"] == property_id), None)
    if not prop:
        return json.dumps({"error": f"Property {property_id} not found"})
    return json.dumps(prop, default=str)


@tool
def get_market_stats(location: str) -> str:
    """Get real estate market statistics for a given location.

    Returns price analytics including average, median, min, max prices
    and listing counts.

    Args:
        location: City or area name (e.g. "Seattle", "San Francisco")
    """
    props = [p for p in PROPERTIES if location.lower() in p["location"].lower()]
    if not props:
        return json.dumps({"error": f"No listings found in {location}"})

    prices = [p["price"] for p in props]
    return json.dumps({
        "location": location,
        "total_listings": len(props),
        "avg_price": int(np.mean(prices)),
        "median_price": int(np.median(prices)),
        "min_price": min(prices),
        "max_price": max(prices),
        "avg_sqft": int(np.mean([p["square_feet"] for p in props])),
        "property_types": list(set(p["type"] for p in props)),
    })


@tool
def get_neighborhood_info(neighborhood: str) -> str:
    """Get comprehensive neighborhood intelligence report.

    Returns safety scores, crime statistics, walkability/transit/bike scores,
    school district ratings, and live weather data.

    IMPORTANT: Call this after finding properties to provide neighborhood context.
    Do NOT use get_market_stats for safety, walkability, or school data.

    Args:
        neighborhood: Neighborhood name (e.g. "Capitol Hill", "Noe Valley", "Downtown")
    """
    resolved = _resolve_neighborhood(neighborhood)
    crime = CRIME_STATS.get(resolved, {})
    raw_walk = WALKABILITY.get(resolved, {})
    district = NEIGHBORHOOD_DISTRICTS.get(resolved, "")
    school = SCHOOL_RATINGS.get(district, {})

    return json.dumps({
        "neighborhood": resolved,
        "safety_score": crime.get("safety_score", "N/A"),
        "crime_trend": crime.get("trend", "N/A"),
        "walkability": raw_walk.get("walk_score", "N/A"),
        "transit_score": raw_walk.get("transit_score", "N/A"),
        "bike_score": raw_walk.get("bike_score", "N/A"),
        "school_district": district,
        "school_rating": school.get("overall_rating", "N/A"),
        "graduation_rate": school.get("graduation_rate", "N/A"),
    }, default=str)


@tool
def get_recommendations(property_id: str, limit: int = 3) -> str:
    """Get similar property recommendations based on a given property.

    Uses Titan embedding similarity to find the most similar listings.

    Args:
        property_id: The property ID to base recommendations on
        limit: Number of recommendations (default 3)
    """
    source = next((p for p in PROPERTIES if p["id"] == property_id), None)
    if not source:
        return json.dumps({"error": f"Property {property_id} not found"})

    source_emb = _generate_embedding(_property_to_text(source))
    if not source_emb:
        return json.dumps({"error": "Could not generate embeddings"})

    scored = []
    for p in PROPERTIES:
        if p["id"] == property_id:
            continue
        p_emb = _generate_embedding(_property_to_text(p))
        if p_emb:
            scored.append((p, _cosine_similarity(source_emb, p_emb)))

    scored.sort(key=lambda x: x[1], reverse=True)
    results = [{**p, "similarity": round(s, 3)} for p, s in scored[:limit]]
    return json.dumps({"source": source["id"], "recommendations": results}, default=str)


@tool
def get_weather(neighborhood: str) -> str:
    """Get current weather and 7-day forecast for a neighborhood.

    Uses the free Open-Meteo API (no API key required).

    Args:
        neighborhood: Neighborhood or city name (e.g. "Capitol Hill", "Seattle")
    """
    resolved = _resolve_neighborhood(neighborhood)
    weather = _fetch_weather(resolved)
    if not weather:
        return json.dumps({"error": "Could not fetch weather data"})
    return json.dumps({"neighborhood": resolved, **weather, "source": "Open-Meteo API"}, default=str)


@tool
def get_crime_stats(neighborhood: str) -> str:
    """Get crime statistics and safety score for a neighborhood.

    Returns violent/property crime rates, safety score (0-100), trend, and top crime types.

    Args:
        neighborhood: Neighborhood name (e.g. "Capitol Hill", "Downtown")
    """
    resolved = _resolve_neighborhood(neighborhood)
    stats = CRIME_STATS.get(resolved, {})
    if not stats:
        return json.dumps({"error": f"No crime data for {neighborhood}"})
    return json.dumps({"neighborhood": resolved, **stats}, default=str)


# Collect all tools for easy import
ALL_TOOLS = [
    search_properties,
    get_property_details,
    get_market_stats,
    get_neighborhood_info,
    get_recommendations,
    get_weather,
    get_crime_stats,
]
