import boto3
from datetime import datetime, timezone, timedelta
import shutil
import eodms_s2_cogsMaker as cogsMaker
import os
import traceback
s3 = boto3.client("s3")

def lambda_handler(event, context):
    start_time = datetime.now(timezone.utc)
    print(f"event: {event}")
    print(f"context: {context}")
    bands = ["B03","B04","B05","B06","B07", "B08", "B8A","B11","B12","SCL"]#Oct 28 expt for Dr.Richard, B8A for fire mapping 
    try:
        records = event.get('Records')
        for rec in records:
            product_link = rec["body"]
            # these asterisks help separate the log for each file processed
            print("**************************************************************************************************")
            print(f"Sending {product_link} for COG making")
            cogsMaker.make_cog_from_safeZip(product_link, bands)
        elapsed = (datetime.now(timezone.utc) - start_time).total_seconds()
        print(f"Time taken to complete the process {elapsed} seconds")
    except Exception:
        #trc_back = traceback.format_exc()
        #return {'event': event, 'Error': trc_back}
        #recommended for Queue failure:
        traceback.print_exc()
        raise
