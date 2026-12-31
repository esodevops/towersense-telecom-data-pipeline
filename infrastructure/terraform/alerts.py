"""Lambda receives the list of alerts from the Gold task."""
import os
from decimal import Decimal

import boto3


def handler(alerts, context):
    table = boto3.resource("dynamodb").Table(os.environ["ALERT_TABLE"])
    for alert in alerts:
        # The same batch and tower always update the same record.
        item = {
            "batch_id": alert["batch_id"],
            "tower_id": str(alert["tower_id"]),
            "drop_pct": Decimal(str(alert["drop_pct"])),
        }
        table.put_item(Item=item)
        print("Tower alert", item["batch_id"], item["tower_id"], item["drop_pct"])
    return {"processed": len(alerts)}
