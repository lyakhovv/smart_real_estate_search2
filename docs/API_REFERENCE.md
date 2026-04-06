# API Reference — Smart Real Estate Search (AgentCore Runtime)

## AgentCore Runtime API (via API Gateway)

### POST /agent

Sends a natural language query to the AgentCore Runtime (Strands Agent) and returns a synthesized response.

**Endpoint:** `{API_GATEWAY_URL}/agent`

**Request:**
```json
{
  "query": "Find me a 3-bedroom home in Seattle under $1M with good schools",
  "sessionId": "optional-session-uuid",
  "model": "lite"
}
```

| Field | Type | Required | Description |
|-------|------|----------|-------------|
| `query` | string | Yes | Natural language search query — always provide a descriptive query for best results |
| `sessionId` | string | No | Session ID for conversation continuity. Auto-generated if omitted |
| `model` | string | No | Model selection: "lite" (default, Nova Lite — faster) or "pro" (Nova Pro — deeper reasoning) |

**Response (200):**
```json
{
  "response": "I found 3 properties matching your criteria...",
  "sessionId": "abc-123-def",
  "model": "Nova Lite",
  "trace": [
    {
      "type": "reasoning",
      "text": "The user wants properties in Seattle under $1M with 3+ bedrooms..."
    },
    {
      "type": "tool_call",
      "tool": "search_properties",
      "input": {
        "query": "3 bedroom home good schools",
        "location": "Seattle, WA",
        "max_price": 1000000,
        "min_bedrooms": 3
      }
    },
    {
      "type": "tool_result",
      "text": "{\"results\": [...], \"query\": \"...\"}"
    }
  ]
}
```

| Field | Type | Description |
|-------|------|-------------|
| `response` | string | Agent's synthesized natural language response |
| `sessionId` | string | Session ID for follow-up queries |
| `model` | string | Which model was used for this response ("Nova Lite" or "Nova Pro") |
| `trace` | array | Agent reasoning steps, tool calls, and results |

**Error Responses:**
- `400` — Missing `query` in request body
- `500` — `AGENTCORE_RUNTIME_ARN` not configured or agent invocation failure

---

## Strands @tool Functions (Internal — AgentCore Runtime)

These are `@tool`-decorated Python functions executed by the Strands Agent inside the AgentCore Runtime. They are **not** called directly by clients. Each function accepts typed arguments and returns a JSON string.

Defined in `backend/agentcore/tools.py`.

### search_properties

Semantic vector search across property listings, enriched with neighborhood intelligence.

```python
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
```

| Parameter | Type | Required | Description |
|-----------|------|----------|-------------|
| `query` | string | Yes | Natural language search query — always provide a descriptive query for best semantic matching |
| `location` | string | No | Filter by city (e.g., "Seattle, WA") |
| `max_price` | integer | No | Maximum price filter |
| `min_price` | integer | No | Minimum price filter |
| `min_bedrooms` | integer | No | Minimum bedroom count |
| `property_type` | string | No | Filter by type (e.g., "Condo", "Family Home") |
| `limit` | integer | No | Max results (default: 5) |

**Returns:** JSON string
```json
{
  "results": [
    {
      "id": "prop_003",
      "type": "Family Home",
      "location": "Bellevue, WA",
      "price": 875000,
      "bedrooms": 4,
      "neighborhood": "Crossroads",
      "relevance_score": 0.847
    }
  ],
  "total_matches": 12,
  "query": "3 bedroom home good schools",
  "neighborhoods": {
    "Crossroads": {
      "crime": { "safety_score": 82, "trend": "decreasing" },
      "walkability": { "walk": 68, "transit": 55, "bike": 52, "source": "Walk Score API" },
      "school_district": "Bellevue School District",
      "schools": { "rating": 9, "grad": 0.95 },
      "weather": {
        "temperature_f": 58.2,
        "humidity_pct": 72,
        "wind_mph": 5.4,
        "uv_index": 3.1,
        "condition": "Partly cloudy",
        "today_rain_in": 0.0,
        "today_high_f": 62.5,
        "today_low_f": 48.1,
        "today_uv_max": 4.2
      }
    }
  }
}
```

### get_property_details

Full property details by ID.

```python
@tool
def get_property_details(property_id: str) -> str:
```

| Parameter | Type | Required | Description |
|-----------|------|----------|-------------|
| `property_id` | string | Yes | Property ID (e.g., "prop_001") |

**Returns:** JSON string — full property metadata object.

### get_market_stats

Price analytics for a location.

```python
@tool
def get_market_stats(location: str) -> str:
```

| Parameter | Type | Required | Description |
|-----------|------|----------|-------------|
| `location` | string | Yes | City or area name (e.g., "Seattle", "San Francisco") |

**Returns:** JSON string
```json
{
  "location": "Seattle",
  "total_listings": 5,
  "avg_price": 1779000,
  "median_price": 1250000,
  "min_price": 695000,
  "max_price": 3100000,
  "avg_sqft": 3200,
  "property_types": ["Luxury Single Family Home", "Condo"]
}
```

### get_neighborhood_info

Comprehensive neighborhood intelligence (crime, walkability, schools, weather).

```python
@tool
def get_neighborhood_info(neighborhood: str) -> str:
```

| Parameter | Type | Required | Description |
|-----------|------|----------|-------------|
| `neighborhood` | string | Yes | Neighborhood name (e.g., "Capitol Hill") |

**Returns:** JSON string
```json
{
  "neighborhood": "Capitol Hill",
  "crime": {
    "safety_score": 62,
    "violent": 4.2,
    "property": 38.5,
    "trend": "decreasing",
    "top": ["theft", "burglary", "vehicle_theft"]
  },
  "walkability": { "walk": 92, "transit": 78, "bike": 85, "source": "Walk Score API" },
  "school_district": "Seattle Public Schools",
  "schools": { "rating": 7, "grad": 0.83, "ratio": "18:1" },
  "weather": {
    "temperature_f": 55.8,
    "humidity_pct": 68,
    "wind_mph": 7.2,
    "uv_index": 2.8,
    "condition": "Partly cloudy",
    "today_rain_in": 0.02,
    "today_high_f": 60.1,
    "today_low_f": 46.3,
    "today_uv_max": 3.5
  }
}
```

### get_recommendations

Similar property recommendations based on embedding similarity.

```python
@tool
def get_recommendations(property_id: str, limit: int = 3) -> str:
```

| Parameter | Type | Required | Description |
|-----------|------|----------|-------------|
| `property_id` | string | Yes | Property ID to base recommendations on |
| `limit` | integer | No | Number of recommendations (default: 3) |

**Returns:** JSON string
```json
{
  "source": "prop_001",
  "recommendations": [
    {
      "id": "prop_005",
      "type": "Luxury Single Family Home",
      "location": "Bellevue, WA",
      "price": 1250000,
      "similarity": 0.912
    }
  ]
}
```

### get_weather

Current weather and forecast for a neighborhood. Uses the free Open-Meteo API (no API key required).

```python
@tool
def get_weather(neighborhood: str) -> str:
```

| Parameter | Type | Required | Description |
|-----------|------|----------|-------------|
| `neighborhood` | string | Yes | Neighborhood or city name (e.g., "Capitol Hill", "Seattle") |

**Returns:** JSON string
```json
{
  "neighborhood": "Capitol Hill",
  "temperature_f": 55.8,
  "humidity_pct": 68,
  "wind_mph": 7.2,
  "uv_index": 2.8,
  "condition": "Partly cloudy",
  "today_rain_in": 0.02,
  "today_high_f": 60.1,
  "today_low_f": 46.3,
  "today_uv_max": 3.5,
  "source": "Open-Meteo API"
}
```

### get_crime_stats

Crime statistics and safety score for a neighborhood.

```python
@tool
def get_crime_stats(neighborhood: str) -> str:
```

| Parameter | Type | Required | Description |
|-----------|------|----------|-------------|
| `neighborhood` | string | Yes | Neighborhood name (e.g., "Capitol Hill", "Downtown") |

**Returns:** JSON string
```json
{
  "neighborhood": "Capitol Hill",
  "safety_score": 62,
  "violent": 4.2,
  "property": 38.5,
  "trend": "decreasing",
  "top": ["theft", "burglary", "vehicle_theft"]
}
```

---

## MCP Server Tools

The FastMCP server (`backend/mcp_server/server.py`) exposes these tools for MCP-compatible clients. These tools can also be registered via AgentCore Gateway for centralized tool management and access control.

### search_properties

```python
search_properties(
    query: str,                        # Natural language query
    location: Optional[str] = None,    # City filter
    min_price: Optional[int] = None,   # Min price
    max_price: Optional[int] = None,   # Max price
    min_bedrooms: Optional[int] = None,# Min bedrooms
    property_type: Optional[str] = None,# Type filter
    limit: int = 5                     # Max results
) -> str  # JSON
```

### get_property_details

```python
get_property_details(property_id: str) -> str  # JSON
```

### get_recommendations

```python
get_recommendations(property_id: str, limit: int = 3) -> str  # JSON
```

### get_market_stats

```python
get_market_stats(location: str) -> str  # JSON
```

### get_weather

```python
get_weather(neighborhood: str) -> str  # JSON
```
Uses Open-Meteo API (free, no key). Returns current conditions + 7-day forecast in Fahrenheit.

### get_crime_stats

```python
get_crime_stats(neighborhood: str) -> str  # JSON
```
Returns safety score (0-100), crime rates per 1,000 residents, trend, and top crime types.

### get_area_info

```python
get_area_info(neighborhood: str) -> str  # JSON
```
Returns walk/transit/bike scores and school district ratings. Uses Walk Score API for live data when `WALKSCORE_API_KEY` is set; falls back to cached data otherwise. Response includes a `source` field indicating the data origin.

### get_neighborhood_report

```python
get_neighborhood_report(neighborhood: str) -> str  # JSON
```
Comprehensive report combining weather, crime, schools, walkability, and local real estate stats.

---

## Property Data Schema

Each property in the system has this structure:

| Field | Type | Example |
|-------|------|---------|
| `id` | string | `"prop_001"` |
| `type` | string | `"Luxury Single Family Home"` |
| `location` | string | `"Seattle, WA"` |
| `bedrooms` | int | `5` |
| `bathrooms` | float | `4.5` |
| `square_feet` | int | `4500` |
| `price` | int | `2850000` |
| `amenities` | string[] | `["pool", "smart_home", "wine_cellar"]` |
| `neighborhood` | string | `"Capitol Hill"` |
| `school_district` | string | `"Seattle Public Schools"` |
| `description` | string | Free-text description |
| `listing_date` | string | `"2025-01-10"` |
| `image_url` | string | Unsplash URL |
| `agent` | string | `"Sarah Mitchell"` |
| `status` | string | `"Active"` |
