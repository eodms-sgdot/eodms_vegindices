import json
import boto3
import os 

sqs = boto3.client("sqs")
s3 = boto3.client("s3")

#stored as envionment variable 
QUEUE_URL = os.environ["QUEUE_URL"]
INPUT_PREFIX = os.environ["INPUT_PREFIX"]
BUCKET = os.environ["DEFAULT_BUCKET"]
compositeTime = "202607"

def lambda_handler(event, context):
    """Find all tile folders directly under INPUT_PREFIX."""

    paginator = s3.get_paginator("list_objects_v2")
    tiles = []

    for page in paginator.paginate(
        Bucket=BUCKET,
        Prefix=INPUT_PREFIX,
        Delimiter="/"
    ):
        for folder in page.get("CommonPrefixes", []):
            tile = folder["Prefix"].rstrip("/").split("/")[-1]

            # Validate Sentinel-2 tile name (e.g., 07VDH)
            if len(tile) == 5 and tile[:2].isdigit() and tile[2:].isalpha():
                payload = {
                    "tile": tile,
                    "yymm": compositeTime
                    }
                sqs.send_message(
                    QueueUrl=QUEUE_URL,
                    MessageBody=json.dumps(payload)
                )
