import json
import makeMonthlyComposite  as composite 
import boto3

def lambda_handler(event, context):
    s3 = boto3.client("s3")

    BUCKET = "sentinel-2-ard"
    INPUT_PREFIX = "s2-ard-input/ProcessedProducts/LeafAreaIndex/"
    OUTPUT_PREFIX = "s2-ard-input/ProcessedProducts/LeafAreaIndex/LAI_monthly_composites/"
    yymm = "202607"
    
    for record in event["Records"]:
        message = json.loads(record["body"])
        print(f"Check message: {message}")
        tile = message["tile"]
        yymm = message["yymm"]
        print(f"Processing {tile} for {yymm}")
        composite.create_monthly_composite(tile, yymm)
    
