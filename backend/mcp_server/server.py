"""
Smart Real Estate Search — MCP Server

Exposes real estate tools via Model Context Protocol for use by
Bedrock Agents or any MCP-compatible client.

Tools:
  - search_properties: Semantic/filter-based property search
  - get_property_details: Full details for a single listing
  - get_recommendations: AI-powered property recommendations
  - get_market_stats: Market statistics for a location
  - get_weather: Current weather & forecast for a neighborhood
  - get_crime_stats: Crime statistics for a neighborhood
  - get_area_info: Schools, walkability, transit for a neighborhood
  - get_neighborhood_report: Full neighborhood intelligence report
"""

import json
import os
from typing import Optional
from urllib.request import urlopen
from urllib.error import URLError

import boto3
import numpy as np
from fastmcp import FastMCP

from property_data import PROPERTIES
from area_data import CRIME_STATS, SCHOOL_RATINGS, WALKABILITY, NEIGHBORHOOD_COORDS

mcp = FastMCP("smart-real-estate-search", instructions="Real estate property search and recommendations")

# --- Helpers ---

BEDROCK_REGION = os.environ.get("AWS_REGION", "us-east-1")
WALKSCORE_API_KEY = os.environ.get("WALKSCORE_API_KEY", "")


def _get_bedrock_client():
    return boto3.client("bedrock-runtime", region_name=BEDROCK_REGION)


def _generate_embedding(text: str) -> list[float] | None:
    """Generate a text embedding using Amazon Titan."""
    try:
        client = _get_bedrock_client()
        response = client.invoke_model(
            modelId="amazon.titan-embed-text-v2:0",
            body=json.dumps({"inputText": text, "dimensions": 1024, "normalize": True}),
        )
        return json.loads(response["body"].read())["embedding"]
    except Exception as e:
        print(f"[embedding error] {e}")
        return None


def _cosine_similarity(a: list[float], b: list[float]) -> float:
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


# --- MCP Tools ---


@mcp.tool()
def search_properties(
    query: str,
    location: Optional[str] = None,
    min_price: Optional[int] = None,
    max_price: Optional[int] = None,
    min_bedrooms: Optional[int] = None,
    property_type: Optional[str] = None,
    limit: int = 5,
) -> str:
    """Search real estate properties using natural language and optional filters.

    Args:
        query: Natural language search query (e.g. "modern condo with city views")
        location: Filter by city/area (e.g. "Seattle, WA")
        min_price: Minimum price filter
        max_price: Maximum price filter
        min_bedrooms: Minimum number of bedrooms
        property_type: Filter by type (e.g. "Condo", "Family Home")
        limit: Max results to return (default 5)
    """
    # Apply hard filters first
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
        return json.dumps({"results": [], "message": "No properties match your filters."})

    # Attempt semantic ranking via Bedrock embeddings
    query_emb = _generate_embedding(query)
    if query_emb:
        scored = []
        for p in candidates:
            p_emb = _generate_embedding(_property_to_text(p))
            if p_emb:
                scored.append((p, _cosine_similarity(query_emb, p_emb)))
        scored.sort(key=lambda x: x[1], reverse=True)
        results = [
            {**p, "relevance_score": round(s, 3)} for p, s in scored[:limit]
        ]
    else:
        # Fallback: return filtered results without ranking
        results = candidates[:limit]

    return json.dumps({"results": results, "total_matches": len(candidates)}, default=str)


@mcp.tool()
def get_property_details(property_id: str) -> str:
    """Get full details for a specific property listing.

    Args:
        property_id: The property ID (e.g. "prop_001")
    """
    prop = next((p for p in PROPERTIES if p["id"] == property_id), None)
    if not prop:
        return json.dumps({"error": f"Property {property_id} not found"})
    return json.dumps(prop, default=str)


@mcp.tool()
def get_recommendations(property_id: str, limit: int = 3) -> str:
    """Get similar property recommendations based on a given property.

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


@mcp.tool()
def get_market_stats(location: str) -> str:
    """Get real estate market statistics for a given location.

    Args:
        location: City or area name (e.g. "Seattle")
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


# --- Weather Tool (Open-Meteo API — free, no key required) ---

def _fetch_weather(lat: float, lon: float) -> dict | None:
    """Fetch current weather + 7-day forecast from Open-Meteo."""
    url = (
        f"https://api.open-meteo.com/v1/forecast?"
        f"latitude={lat}&longitude={lon}"
        f"&current=temperature_2m,relative_humidity_2m,wind_speed_10m,weather_code"
        f"&daily=temperature_2m_max,temperature_2m_min,precipitation_sum,weather_code"
        f"&temperature_unit=fahrenheit&wind_speed_unit=mph&precipitation_unit=inch"
        f"&timezone=America/Los_Angeles&forecast_days=7"
    )
    try:
        with urlopen(url, timeout=10) as resp:
            return json.loads(resp.read())
    except (URLError, Exception) as e:
        print(f"[weather error] {e}")
        return None


WEATHER_CODES = {
    0: "Clear sky", 1: "Mainly clear", 2: "Partly cloudy", 3: "Overcast",
    45: "Foggy", 48: "Depositing rime fog",
    51: "Light drizzle", 53: "Moderate drizzle", 55: "Dense drizzle",
    61: "Slight rain", 63: "Moderate rain", 65: "Heavy rain",
    71: "Slight snow", 73: "Moderate snow", 75: "Heavy snow",
    80: "Slight rain showers", 81: "Moderate rain showers", 82: "Violent rain showers",
    95: "Thunderstorm", 96: "Thunderstorm with slight hail", 99: "Thunderstorm with heavy hail",
}


@mcp.tool()
def get_weather(neighborhood: str) -> str:
    """Get current weather and 7-day forecast for a neighborhood or city.

    Uses the free Open-Meteo API (no API key required).

    Args:
        neighborhood: Neighborhood or city name (e.g. "Capitol Hill", "Downtown", "Seattle", "Bellevue")
    """
    coords = NEIGHBORHOOD_COORDS.get(neighborhood)
    if not coords:
        # Try fuzzy match against neighborhoods
        for name, c in NEIGHBORHOOD_COORDS.items():
            if neighborhood.lower() in name.lower():
                coords = c
                neighborhood = name
                break
    if not coords:
        # Try matching by city name from property locations
        for p in PROPERTIES:
            if neighborhood.lower() in p["location"].lower():
                nbr = p["neighborhood"]
                coords = NEIGHBORHOOD_COORDS.get(nbr)
                if coords:
                    neighborhood = nbr
                    break
    if not coords:
        # Default to Seattle (Downtown)
        neighborhood = "Downtown"
        coords = NEIGHBORHOOD_COORDS["Downtown"]

    data = _fetch_weather(coords[0], coords[1])
    if not data:
        return json.dumps({"error": "Could not fetch weather data"})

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

    return json.dumps({
        "neighborhood": neighborhood,
        "current": {
            "temperature_f": current.get("temperature_2m"),
            "humidity_pct": current.get("relative_humidity_2m"),
            "wind_mph": current.get("wind_speed_10m"),
            "condition": WEATHER_CODES.get(current.get("weather_code", 0), "Unknown"),
        },
        "forecast_7day": forecast,
        "source": "Open-Meteo API (free, no key required)",
    })


# --- Crime Statistics Tool ---

@mcp.tool()
def get_crime_stats(neighborhood: str) -> str:
    """Get crime statistics and safety score for a neighborhood.

    Returns violent/property crime rates, safety score (0-100), trend, and top crime types.

    Args:
        neighborhood: Neighborhood name (e.g. "Capitol Hill", "Downtown")
    """
    stats = CRIME_STATS.get(neighborhood)
    if not stats:
        for name, s in CRIME_STATS.items():
            if neighborhood.lower() in name.lower():
                stats = s
                neighborhood = name
                break
    if not stats:
        # Try matching by city name
        for p in PROPERTIES:
            if neighborhood.lower() in p["location"].lower():
                nbr = p["neighborhood"]
                if nbr in CRIME_STATS:
                    stats = CRIME_STATS[nbr]
                    neighborhood = nbr
                    break
    if not stats:
        # Default to Seattle Downtown
        neighborhood = "Downtown"
        stats = CRIME_STATS["Downtown"]

    return json.dumps({"neighborhood": neighborhood, **stats})


# --- Walk Score API ---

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
        with urlopen(url, timeout=5) as resp:
            data = json.loads(resp.read())
        if data.get("status") != 1:
            return None
        result = {"walk": data.get("walkscore"), "description": data.get("description", "")}
        if "transit" in data and "score" in data["transit"]:
            result["transit"] = data["transit"]["score"]
            result["transit_description"] = data["transit"].get("description", "")
        if "bike" in data and "score" in data["bike"]:
            result["bike"] = data["bike"]["score"]
            result["bike_description"] = data["bike"].get("description", "")
        result["source"] = "Walk Score API"
        return result
    except Exception as e:
        print(f"[walkscore error] {e}")
        return None


# --- Area Info Tool (schools, walkability, transit) ---

@mcp.tool()
def get_area_info(neighborhood: str) -> str:
    """Get local area information: school ratings, walkability, transit, and bike scores.

    Uses Walk Score API for live data when WALKSCORE_API_KEY is set, otherwise falls back to cached data.

    Args:
        neighborhood: Neighborhood name (e.g. "Capitol Hill", "Crossroads")
    """
    # Resolve neighborhood name
    resolved = neighborhood
    if resolved not in WALKABILITY:
        for name in WALKABILITY:
            if neighborhood.lower() in name.lower():
                resolved = name
                break
    if resolved not in WALKABILITY:
        for p in PROPERTIES:
            if neighborhood.lower() in p["location"].lower():
                if p["neighborhood"] in WALKABILITY:
                    resolved = p["neighborhood"]
                    break
    if resolved not in WALKABILITY:
        resolved = "Downtown"

    # Try Walk Score API first
    coords = NEIGHBORHOOD_COORDS.get(resolved)
    walk_data = None
    if coords:
        walk_data = _fetch_walkscore(coords[0], coords[1], resolved)

    if walk_data:
        walk = {"walk": walk_data["walk"], "transit": walk_data.get("transit"), "bike": walk_data.get("bike")}
        source = "Walk Score API (live)"
    else:
        raw = WALKABILITY.get(resolved, {})
        walk = {"walk": raw.get("walk_score"), "transit": raw.get("transit_score"), "bike": raw.get("bike_score")}
        source = "Cached data"

    # Find school district
    school_district = None
    for p in PROPERTIES:
        if p["neighborhood"] == resolved:
            school_district = p["school_district"]
            break

    schools = SCHOOL_RATINGS.get(school_district, {}) if school_district else {}

    return json.dumps({
        "neighborhood": resolved,
        "walkability": walk,
        "school_district": school_district or "Unknown",
        "schools": schools,
        "source": source,
    }, default=str)


# --- Full Neighborhood Report ---

@mcp.tool()
def get_neighborhood_report(neighborhood: str) -> str:
    """Get a comprehensive neighborhood intelligence report combining weather, crime, schools, and walkability.

    This is the all-in-one tool for complete area analysis. Ideal for buyers evaluating a neighborhood.

    Args:
        neighborhood: Neighborhood name (e.g. "Capitol Hill", "Downtown", "Crossroads")
    """
    # Resolve neighborhood name
    resolved = neighborhood
    if neighborhood not in NEIGHBORHOOD_COORDS:
        for name in NEIGHBORHOOD_COORDS:
            if neighborhood.lower() in name.lower():
                resolved = name
                break
    if resolved not in NEIGHBORHOOD_COORDS:
        # Try matching by city name
        for p in PROPERTIES:
            if neighborhood.lower() in p["location"].lower():
                nbr = p["neighborhood"]
                if nbr in NEIGHBORHOOD_COORDS:
                    resolved = nbr
                    break
    if resolved not in NEIGHBORHOOD_COORDS:
        # Default to Seattle Downtown
        resolved = "Downtown"

    # Gather all data
    crime = CRIME_STATS.get(resolved, {})
    walk = WALKABILITY.get(resolved, {})
    coords = NEIGHBORHOOD_COORDS.get(resolved)

    school_district = None
    for p in PROPERTIES:
        if p["neighborhood"] == resolved:
            school_district = p["school_district"]
            break
    schools = SCHOOL_RATINGS.get(school_district, {}) if school_district else {}

    # Fetch live weather
    weather = {}
    if coords:
        data = _fetch_weather(coords[0], coords[1])
        if data and "current" in data:
            c = data["current"]
            weather = {
                "temperature_f": c.get("temperature_2m"),
                "humidity_pct": c.get("relative_humidity_2m"),
                "wind_mph": c.get("wind_speed_10m"),
                "condition": WEATHER_CODES.get(c.get("weather_code", 0), "Unknown"),
            }

    # Properties in this neighborhood
    local_props = [p for p in PROPERTIES if p["neighborhood"] == resolved]
    local_prices = [p["price"] for p in local_props]

    report = {
        "neighborhood": resolved,
        "weather": weather or "No data",
        "crime": crime or "No data",
        "walkability": walk or "No data",
        "schools": {
            "district": school_district,
            "rating": schools.get("overall_rating"),
            "graduation_rate": schools.get("graduation_rate"),
            "top_schools": schools.get("top_schools", []),
        },
        "real_estate": {
            "active_listings": len(local_props),
            "avg_price": int(np.mean(local_prices)) if local_prices else None,
            "price_range": f"${min(local_prices):,} - ${max(local_prices):,}" if local_prices else None,
        },
        "data_sources": [
            "Open-Meteo API (weather)",
            "Local Police Departments (crime)",
            "GreatSchools (schools)",
            "WalkScore (walkability)",
        ],
    }

    return json.dumps(report, default=str)


if __name__ == "__main__":
    mcp.run()
