"""
Lambda handler for Bedrock Agent Action Group.

This Lambda is invoked by the Bedrock Agent to execute real estate
search actions. It bridges the agent to S3 Vectors and Bedrock embeddings.
"""

import json
import os
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from urllib.request import urlopen
from urllib.error import URLError

import boto3
import numpy as np

BUCKET_NAME = os.environ.get("VECTOR_BUCKET", "smart-real-estate-vectors")
REGION = os.environ.get("AWS_REGION", "us-east-1")
WALKSCORE_API_KEY = os.environ.get("WALKSCORE_API_KEY", "")

s3 = boto3.client("s3", region_name=REGION)
bedrock = boto3.client("bedrock-runtime", region_name=REGION)

# --- Neighborhood intelligence data (crime, walkability, schools) ---
CRIME_STATS = {
    "Capitol Hill": {"safety_score": 62, "violent": 4.2, "property": 38.5, "trend": "decreasing", "top": ["theft", "burglary", "vehicle_theft"]},
    "Downtown": {"safety_score": 45, "violent": 8.1, "property": 52.3, "trend": "stable", "top": ["theft", "assault", "vandalism"]},
    "Columbia City": {"safety_score": 68, "violent": 3.8, "property": 28.1, "trend": "decreasing", "top": ["theft", "burglary", "vehicle_theft"]},
    "South Lake Union": {"safety_score": 70, "violent": 2.9, "property": 31.2, "trend": "stable", "top": ["theft", "vehicle_theft", "fraud"]},
    "Crossroads": {"safety_score": 82, "violent": 1.8, "property": 18.4, "trend": "decreasing", "top": ["theft", "burglary"]},
    "East Mercer": {"safety_score": 95, "violent": 0.5, "property": 8.2, "trend": "stable", "top": ["theft"]},
    "Totem Lake": {"safety_score": 85, "violent": 1.2, "property": 15.6, "trend": "decreasing", "top": ["theft", "vehicle_theft"]},
    "Stadium District": {"safety_score": 58, "violent": 5.1, "property": 35.8, "trend": "stable", "top": ["theft", "burglary", "assault"]},
    "Noe Valley": {"safety_score": 78, "violent": 1.5, "property": 22.3, "trend": "stable", "top": ["theft", "vehicle_theft"]},
    "Pacific Heights": {"safety_score": 82, "violent": 1.2, "property": 19.8, "trend": "stable", "top": ["theft", "burglary"]},
    "Inner Sunset": {"safety_score": 80, "violent": 1.3, "property": 20.5, "trend": "decreasing", "top": ["theft", "vehicle_theft"]},
    "Bernal Heights": {"safety_score": 72, "violent": 2.4, "property": 26.1, "trend": "decreasing", "top": ["theft", "vehicle_theft", "burglary"]},
    "Marina District": {"safety_score": 76, "violent": 1.8, "property": 24.5, "trend": "stable", "top": ["theft", "vehicle_theft"]},
    "South Beach": {"safety_score": 60, "violent": 3.2, "property": 35.4, "trend": "stable", "top": ["theft", "vehicle_theft", "assault"]},
    "SoMa": {"safety_score": 42, "violent": 7.5, "property": 48.2, "trend": "stable", "top": ["theft", "assault", "vehicle_theft"]},
    "Russian Hill": {"safety_score": 74, "violent": 2.0, "property": 25.3, "trend": "stable", "top": ["theft", "vehicle_theft"]},
    "Hayes Valley": {"safety_score": 64, "violent": 3.8, "property": 32.1, "trend": "decreasing", "top": ["theft", "vehicle_theft", "burglary"]},
}

WALKABILITY = {
    "Capitol Hill": {"walk": 92, "transit": 78, "bike": 85},
    "Downtown": {"walk": 98, "transit": 95, "bike": 72},
    "Columbia City": {"walk": 82, "transit": 72, "bike": 78},
    "South Lake Union": {"walk": 90, "transit": 82, "bike": 80},
    "Crossroads": {"walk": 68, "transit": 55, "bike": 52},
    "East Mercer": {"walk": 35, "transit": 28, "bike": 40},
    "Totem Lake": {"walk": 62, "transit": 45, "bike": 48},
    "Stadium District": {"walk": 75, "transit": 52, "bike": 60},
    "Noe Valley": {"walk": 93, "transit": 72, "bike": 78},
    "Pacific Heights": {"walk": 90, "transit": 80, "bike": 65},
    "Inner Sunset": {"walk": 88, "transit": 75, "bike": 82},
    "Bernal Heights": {"walk": 85, "transit": 68, "bike": 75},
    "Marina District": {"walk": 92, "transit": 76, "bike": 70},
    "South Beach": {"walk": 96, "transit": 88, "bike": 80},
    "SoMa": {"walk": 97, "transit": 92, "bike": 85},
    "Russian Hill": {"walk": 94, "transit": 82, "bike": 62},
    "Hayes Valley": {"walk": 96, "transit": 85, "bike": 82},
}

SCHOOL_RATINGS = {
    "Seattle Public Schools": {"rating": 7, "grad": 0.83, "ratio": "18:1"},
    "Bellevue School District": {"rating": 9, "grad": 0.95, "ratio": "15:1"},
    "Mercer Island School District": {"rating": 10, "grad": 0.97, "ratio": "14:1"},
    "Lake Washington School District": {"rating": 8, "grad": 0.92, "ratio": "16:1"},
    "Tacoma Public Schools": {"rating": 5, "grad": 0.78, "ratio": "20:1"},
    "San Francisco Unified": {"rating": 6, "grad": 0.87, "ratio": "17:1"},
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

NEIGHBORHOOD_COORDS = {
    "Capitol Hill": (47.6253, -122.3222), "Downtown": (47.6062, -122.3321),
    "Columbia City": (47.5603, -122.2868), "South Lake Union": (47.6275, -122.3366),
    "Crossroads": (47.6168, -122.1590), "East Mercer": (47.5707, -122.2221),
    "Totem Lake": (47.7154, -122.1785), "Stadium District": (47.2529, -122.4443),
    "Noe Valley": (37.7502, -122.4337), "Pacific Heights": (37.7925, -122.4382),
    "Inner Sunset": (37.7599, -122.4634), "Bernal Heights": (37.7389, -122.4153),
    "Marina District": (37.8012, -122.4364), "South Beach": (37.7849, -122.3894),
    "SoMa": (37.7785, -122.3950), "Russian Hill": (37.8011, -122.4194),
    "Hayes Valley": (37.7759, -122.4245),
}

WEATHER_CODES = {
    0: "Clear sky", 1: "Mainly clear", 2: "Partly cloudy", 3: "Overcast",
    45: "Foggy", 48: "Depositing rime fog",
    51: "Light drizzle", 53: "Moderate drizzle", 55: "Dense drizzle",
    61: "Slight rain", 63: "Moderate rain", 65: "Heavy rain",
    71: "Slight snow", 73: "Moderate snow", 75: "Heavy snow",
    80: "Slight rain showers", 81: "Moderate rain showers", 82: "Violent rain showers",
    95: "Thunderstorm", 96: "Thunderstorm w/ hail", 99: "Thunderstorm w/ heavy hail",
}


def fetch_weather(neighborhood):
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
        f"&timezone=America/Los_Angeles&forecast_days=3"
    )
    try:
        with urlopen(url, timeout=3) as resp:
            data = json.loads(resp.read())
        current = data.get("current", {})
        daily = data.get("daily", {})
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
        }
    except Exception as e:
        print(f"[weather error] {e}")
        return None


def fetch_walkscore(lat, lon, address=""):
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


def generate_embedding(text: str) -> list[float] | None:
    try:
        resp = bedrock.invoke_model(
            modelId="amazon.titan-embed-text-v2:0",
            body=json.dumps({"inputText": text, "dimensions": 1024, "normalize": True}),
        )
        return json.loads(resp["body"].read())["embedding"]
    except Exception as e:
        print(f"Embedding error: {e}")
        return None


def cosine_similarity(a, b):
    a, b = np.array(a), np.array(b)
    return float(np.dot(a, b) / (np.linalg.norm(a) * np.linalg.norm(b)))


def search_vectors(query_text: str, filters: dict = None, limit: int = 5):
    """Search property vectors stored in S3."""
    query_emb = generate_embedding(query_text)
    if not query_emb:
        return []

    try:
        response = s3.list_objects_v2(Bucket=BUCKET_NAME, Prefix="vectors/properties/")
        results = []
        for obj in response.get("Contents", []):
            vector_obj = s3.get_object(Bucket=BUCKET_NAME, Key=obj["Key"])
            data = json.loads(vector_obj["Body"].read())
            meta = data["metadata"]

            # Apply filters
            if filters:
                if "location" in filters and filters["location"].lower() not in meta["location"].lower():
                    continue
                if "max_price" in filters and meta["price"] > filters["max_price"]:
                    continue
                if "min_bedrooms" in filters and meta["bedrooms"] < filters["min_bedrooms"]:
                    continue

            sim = cosine_similarity(query_emb, data["vector"])
            results.append({"property": meta, "score": round(sim, 3)})

        results.sort(key=lambda x: x["score"], reverse=True)
        return results[:limit]
    except Exception as e:
        print(f"Search error: {e}")
        return []


def lambda_handler(event, context):
    """Bedrock Agent action group handler."""
    action = event.get("actionGroup", "")
    api_path = event.get("apiPath", "")
    parameters = {p["name"]: p["value"] for p in event.get("parameters", [])}
    request_body = event.get("requestBody", {})

    response_body = {"error": "Unknown action"}

    if api_path == "/search":
        query = parameters.get("query", "")
        filters = {}
        if "location" in parameters:
            filters["location"] = parameters["location"]
        if "max_price" in parameters:
            filters["max_price"] = int(parameters["max_price"])
        if "min_bedrooms" in parameters:
            filters["min_bedrooms"] = int(parameters["min_bedrooms"])

        results = search_vectors(query, filters, limit=int(parameters.get("limit", 5)))
        # Enrich results with neighborhood intelligence (parallel API calls)
        neighborhoods_data = {}
        unique_nbrs = []
        for r in results:
            nbr = r["property"].get("neighborhood", "")
            if nbr and nbr not in [n for n in unique_nbrs]:
                unique_nbrs.append(nbr)

        def enrich_neighborhood(nbr):
            crime = CRIME_STATS.get(nbr, {})
            if not crime:
                return nbr, None
            coords = NEIGHBORHOOD_COORDS.get(nbr)
            walk = None
            weather = None
            # Parallel fetch weather + walkscore
            with ThreadPoolExecutor(max_workers=2) as pool:
                futures = {}
                if coords:
                    futures[pool.submit(fetch_walkscore, coords[0], coords[1], nbr)] = "walk"
                futures[pool.submit(fetch_weather, nbr)] = "weather"
                for f in as_completed(futures):
                    if futures[f] == "walk":
                        walk = f.result()
                    else:
                        weather = f.result()
            if not walk:
                walk = WALKABILITY.get(nbr, {})
            district = NEIGHBORHOOD_DISTRICTS.get(nbr, "")
            school = SCHOOL_RATINGS.get(district, {})
            return nbr, {
                "neighborhood": nbr,
                "crime": crime,
                "walkability": walk,
                "school_district": district,
                "schools": school,
                "weather": weather,
            }

        # Run all neighborhoods in parallel
        with ThreadPoolExecutor(max_workers=5) as executor:
            futures = {executor.submit(enrich_neighborhood, nbr): nbr for nbr in unique_nbrs}
            for f in as_completed(futures):
                nbr, data = f.result()
                if data:
                    neighborhoods_data[nbr] = data
        response_body = {"results": results, "query": query, "neighborhoods": neighborhoods_data}

    elif api_path == "/property/{propertyId}":
        property_id = parameters.get("propertyId", "")
        try:
            obj = s3.get_object(
                Bucket=BUCKET_NAME,
                Key=f"vectors/properties/{property_id}.json",
            )
            data = json.loads(obj["Body"].read())
            response_body = data["metadata"]
        except Exception:
            response_body = {"error": f"Property {property_id} not found"}

    elif api_path == "/market-stats":
        location = parameters.get("location", "")
        results = search_vectors(f"properties in {location}", {"location": location}, limit=50)
        if results:
            prices = [r["property"]["price"] for r in results]
            response_body = {
                "location": location,
                "total_listings": len(results),
                "avg_price": int(np.mean(prices)),
                "median_price": int(np.median(prices)),
                "min_price": min(prices),
                "max_price": max(prices),
            }
        else:
            response_body = {"error": f"No data for {location}"}

    elif api_path == "/neighborhood-info":
        neighborhood = parameters.get("neighborhood", "")
        # Try exact match first, then fuzzy
        crime = CRIME_STATS.get(neighborhood)
        if not crime:
            for name in CRIME_STATS:
                if neighborhood.lower() in name.lower() or name.lower() in neighborhood.lower():
                    neighborhood = name
                    crime = CRIME_STATS[name]
                    break
        if crime:
            coords = NEIGHBORHOOD_COORDS.get(neighborhood)
            walk = None
            weather = None
            # Parallel fetch weather + walkscore
            with ThreadPoolExecutor(max_workers=2) as pool:
                futures = {}
                if coords:
                    futures[pool.submit(fetch_walkscore, coords[0], coords[1], neighborhood)] = "walk"
                futures[pool.submit(fetch_weather, neighborhood)] = "weather"
                for f in as_completed(futures):
                    if futures[f] == "walk":
                        walk = f.result()
                    else:
                        weather = f.result()
            if not walk:
                walk = WALKABILITY.get(neighborhood, {})
            district = NEIGHBORHOOD_DISTRICTS.get(neighborhood, "")
            school = SCHOOL_RATINGS.get(district, {})
            response_body = {
                "neighborhood": neighborhood,
                "crime": crime,
                "walkability": walk,
                "school_district": district,
                "schools": school,
                "weather": weather,
            }
        else:
            response_body = {"error": f"No neighborhood data for {neighborhood}"}

    return {
        "messageVersion": "1.0",
        "response": {
            "actionGroup": action,
            "apiPath": api_path,
            "httpMethod": event.get("httpMethod", "GET"),
            "httpStatusCode": 200,
            "responseBody": {"application/json": {"body": json.dumps(response_body, default=str)}},
        },
    }
