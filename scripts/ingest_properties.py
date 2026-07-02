"""
Ingest property data into S3 Vectors.

Generates embeddings via Bedrock Titan and stores them in S3
for semantic search by the Bedrock Agent.

Usage:
    python scripts/ingest_properties.py
"""

import json
import os
import sys
import time

import boto3
import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "backend", "mcp_server"))
from property_data import PROPERTIES

BUCKET_NAME = os.environ.get("VECTOR_BUCKET", "smart-real-estate-vectors")
REGION = os.environ.get("AWS_REGION", "us-east-1")

s3 = boto3.client("s3", region_name=REGION)
bedrock = boto3.client("bedrock-runtime", region_name=REGION)


def ensure_bucket():
    try:
        if REGION == "us-east-1":
            s3.create_bucket(Bucket=BUCKET_NAME)
        else:
            s3.create_bucket(
                Bucket=BUCKET_NAME,
                CreateBucketConfiguration={"LocationConstraint": REGION},
            )
        print(f"Created bucket: {BUCKET_NAME}")
    except s3.exceptions.BucketAlreadyOwnedByYou:
        print(f"Bucket exists: {BUCKET_NAME}")
    except Exception as e:
        print(f"Bucket error: {e}")


def generate_embedding(text: str) -> list[float] | None:
    try:
        resp = bedrock.invoke_model(
            modelId="amazon.titan-embed-text-v2:0",
            body=json.dumps({"inputText": text, "dimensions": 1024, "normalize": True}),
        )
        return json.loads(resp["body"].read())["embedding"]
    except Exception as e:
        print(f"  Embedding error: {e}")
        return None


def property_to_text(p: dict) -> str:
    return (
        f"{p['type']} in {p['location']}. "
        f"{p['bedrooms']} bed, {p['bathrooms']} bath, {p['square_feet']} sqft. "
        f"${p['price']:,}. Neighborhood: {p['neighborhood']}. "
        f"School district: {p['school_district']}. "
        f"Amenities: {', '.join(p['amenities'])}. "
        f"{p['description']}"
    )


def ingest():
    ensure_bucket()
    success = 0
    for prop in PROPERTIES:
        pid = prop["id"]
        print(f"Processing {pid}...")
        text = property_to_text(prop)
        embedding = generate_embedding(text)
        if not embedding:
            print(f"  Skipped {pid}")
            continue

        vector_data = {"vector": embedding, "metadata": prop}
        s3.put_object(
            Bucket=BUCKET_NAME,
            Key=f"vectors/properties/{pid}.json",
            Body=json.dumps(vector_data, default=str),
            ContentType="application/json",
            Metadata={"vector-enabled": "true", "dimensions": "1024"},
        )
        success += 1
        print(f"  Stored {pid}")
        time.sleep(0.5)

    print(f"\nIngested {success}/{len(PROPERTIES)} properties into {BUCKET_NAME}")


if __name__ == "__main__":
    ingest()
