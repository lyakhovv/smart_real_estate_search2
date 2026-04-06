import boto3, json, time

bedrock = boto3.client("bedrock-runtime", region_name="us-east-1")

test_queries = [
    "Find me a 3 bedroom home in Seattle under $1 million with good schools",
    "Compare neighborhoods Capitol Hill and Noe Valley for safety and walkability",
    "What are the most affordable family homes in San Francisco?",
    "Show me luxury properties with pools and smart home features",
    "Give me market stats for Seattle and recommend the best value property",
]

models = [
    ("amazon.nova-pro-v1:0", "Nova Pro"),
    ("amazon.nova-lite-v1:0", "Nova Lite"),
]

system_prompt = """You are a real estate search assistant. You have access to these tools:
- searchProperties(query, location, max_price, min_bedrooms, limit) - semantic vector search
- getPropertyDetails(propertyId) - full listing by ID
- getMarketStats(location) - price analytics
- getNeighborhoodInfo(neighborhood) - crime, weather, walkability, schools

Given a user query, explain which tools you would call and with what parameters. Be concise."""

results = {}

for model_id, model_name in models:
    results[model_name] = []
    print(f"\n{'='*60}")
    print(f"Testing: {model_name} ({model_id})")
    print(f"{'='*60}")

    for i, query in enumerate(test_queries):
        start = time.time()
        try:
            resp = bedrock.converse(
                modelId=model_id,
                messages=[{"role": "user", "content": [{"text": query}]}],
                system=[{"text": system_prompt}],
                inferenceConfig={"maxTokens": 500, "temperature": 0.1},
            )
            elapsed = time.time() - start
            output = resp["output"]["message"]["content"][0]["text"]
            input_tokens = resp["usage"]["inputTokens"]
            output_tokens = resp["usage"]["outputTokens"]

            results[model_name].append({
                "query": query,
                "time": round(elapsed, 2),
                "response": output,
                "input_tokens": input_tokens,
                "output_tokens": output_tokens,
            })
            print(f"\nQ{i+1}: {query[:60]}...")
            print(f"  Time: {elapsed:.2f}s | Tokens: {input_tokens}in/{output_tokens}out")
            print(f"  Response: {output[:250]}")
        except Exception as e:
            elapsed = time.time() - start
            print(f"\nQ{i+1}: ERROR after {elapsed:.2f}s - {e}")
            results[model_name].append({"query": query, "time": round(elapsed, 2), "response": f"ERROR: {e}", "input_tokens": 0, "output_tokens": 0})

with open("scripts/model_comparison.json", "w") as f:
    json.dump(results, f, indent=2)

print("\n\n" + "=" * 60)
print("SUMMARY")
print("=" * 60)
for model_name in ["Nova Pro", "Nova Lite"]:
    times = [r["time"] for r in results[model_name]]
    tokens = [r["output_tokens"] for r in results[model_name]]
    print(f"\n{model_name}:")
    print(f"  Avg latency: {sum(times)/len(times):.2f}s")
    print(f"  Min/Max: {min(times):.2f}s / {max(times):.2f}s")
    print(f"  Avg output tokens: {sum(tokens)/len(tokens):.0f}")
    print(f"  Total time: {sum(times):.2f}s")
