import json

import boto3
from botocore.config import Config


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
