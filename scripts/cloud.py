"""Optional AWS helpers. Empty settings keep the pipeline local."""
import json
import os
from pathlib import Path

import boto3
from botocore.config import Config


def publish(day, layers):
    bucket = os.getenv("S3_BUCKET")
    if not bucket:
        return

    storage = boto3.resource("s3").Bucket(bucket)
    # Keep supporting files inside the layer that produced them.
    destinations = {"rejects": "silver/rejects", "alerts": "gold/alerts"}
    for layer in layers:
        destination = destinations.get(layer, layer)
        for folder in Path("data", layer).rglob("batch_id=" + day):
            batch = folder.relative_to(Path("data", layer)).as_posix()
            prefix = f"towersense/{destination}/{batch}/"
            uploaded = []
            for file in folder.iterdir():
                if file.suffix in [".csv", ".parquet", ".json"]:
                    key = prefix + file.name
                    storage.upload_file(str(file), key)
                    uploaded.append(key)

            # Spark creates new part names when it replaces a batch.
            if not uploaded:
                raise ValueError("No output files in " + str(folder))
            for obj in storage.objects.filter(Prefix=prefix):
                if obj.key.endswith(".parquet") and obj.key not in uploaded:
                    obj.delete()


def send_alerts(alerts):
    function = os.getenv("ALERT_FUNCTION")
    if function:
        client = boto3.client("lambda")
        response = client.invoke(FunctionName=function, Payload=json.dumps(alerts).encode())
        if "FunctionError" in response:
            raise RuntimeError(response["Payload"].read())


def bedrock_client():
    return boto3.client("bedrock-runtime", config=Config(retries={"max_attempts": 0}))


def ask_bedrock(client, model, message):
    prompt = ("Return only a JSON array of three strings: category (voice, coverage, data, billing, service), "
              "sentiment (negative, neutral, positive), urgency (high, medium, low). Complaint: " + message)
    reply = client.converse(modelId=model, messages=[{"role": "user", "content": [{"text": prompt}]}],
                            inferenceConfig={"maxTokens": 64, "temperature": 0.0})
    labels = json.loads(reply["output"]["message"]["content"][0]["text"])
    if not isinstance(labels, list) or len(labels) != 3:
        raise ValueError("Invalid Bedrock response")
    category, sentiment, urgency = labels
    if category not in ["voice", "coverage", "data", "billing", "service"]:
        raise ValueError("Invalid category")
    if sentiment not in ["negative", "neutral", "positive"]:
        raise ValueError("Invalid sentiment")
    if urgency not in ["high", "medium", "low"]:
        raise ValueError("Invalid urgency")
    return labels
