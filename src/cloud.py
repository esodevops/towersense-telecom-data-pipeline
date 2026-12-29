"""Optional AWS helpers. Empty settings keep the pipeline local."""
import json
import os
from pathlib import Path

import boto3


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
