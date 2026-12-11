import os
import requests
import io
import zipfile
import boto3
import time # used only in time.sleep(30) last line
from datetime import datetime, timezone, timedelta
import subprocess
import sys
import shutil
import os
import traceback
sqs = boto3.client("sqs")
s3 = boto3.client("s3")

#stored as envionment variable - https://sqs.ca-central-1.amazonaws.com/411117364717/s2-safezip-watch-queue
QUEUE_URL = os.environ["QUEUE_URL"]


def lambda_handler(event, context):
    aws_account_id = context.invoked_function_arn.split(":")[4]
    #print(f"event: {event}")
    #print(f"context: {context}")
    now = datetime.now(timezone.utc)
    #s3_folder_today = now.strftime("Sentinel-2/S2MSI2A/%Y/%m/%d/")
    #S2_PREFIX now stored in environment variable as Sentinel-2/S2SMI2A
    prefix = os.environ["S2_PREFIX"]
    s3_folder_today = now.strftime(f"{prefix}/%Y/%m/%d/")
    #since yesterdays data can be loaded upto today morning, we need to have two days in prefix
    today = datetime.now(timezone.utc)
    yesterday = today - timedelta(days=1)
    #s3_folder_yesterday = yesterday.strftime("Sentinel-2/S2MSI2A/%Y/%m/%d/")
    s3_folder_yesterday = yesterday.strftime(f"{prefix}/%Y/%m/%d/")

    #bucket_name and s3_folder can be sent from test
    #bucket_name = event.get('bucket_name', "sentinel-products-ca-mirror")
    bucket_name = event.get('bucket_name', os.environ["DEFAULT_BUCKET"])
    s3_folder_today = event.get('s3_folder_today', s3_folder_today)
    s3_folder_yesterday = event.get('s3_folder_yesterday', s3_folder_yesterday)

    prefixes = [
        s3_folder_today,
        s3_folder_yesterday
        ]
    #this way we will pick up August 4th data that got loaded on August 5th morning
    #--------------------------------------------------------------------------
    # Here we set the start time and end time for searching the AWS for zip
    #-----------------------------------------------------------------------------
    # start from "now minus buffer - 20 mins ideal, since lambda can run max 15 minutes" 
    start_time = datetime.now(timezone.utc)
    #print("Time is: ", datetime.now(timezone.utc))

    #last_check = start_time - timedelta(minutes=20)
    #INTERVAL = 20 * 60 # 20 minutes #to decide how many seconds to sleep after process complets
    #print("Last check is 20 minutes ago: ", last_check)
    
    #since it takes less than a second, we decided to run it every minute
    #million requests costs 0.20 - so not expensive
    #writing logs every minute is going to be expensive.
    #commented out all print statements
    #So write logs/prints only if any object was found.
    last_check = start_time - timedelta(minutes=1)
    INTERVAL = 1 * 60 # 20 minutes #to decide how many seconds to sleep after process complets
    #print("Last check is one minute ago: ", last_check)
    
    filtered_links = [] # to filter for MSIL2A for example, so we can use specific products and not all of them 
    try:
        objects_today_yesterday = []
        #print("--------- contents for the today --------------------")
        for prefix in prefixes:
            #print(f"Checking for {prefix}")
            response = s3.list_objects_v2(
                Bucket=bucket_name,
                Prefix=prefix,
                MaxKeys=1000) # in a day there is usually 600 - 800 images, we will process only the last 20 minutes ones)
            num_objects = len(response.get("Contents", []))
            #print("Number of Objects in ", prefix, ": ", num_objects)
            if "Contents" in response:
                objects_today_yesterday.extend(response.get("Contents", []))
                #print("IsTruncated, if more than 1000:", response.get("IsTruncated"))  # True if more objects exist beyond MaxKeys
                #print("--------- contents for the yesterday --------------------")
        #print(f"Total number of objects for today and  yesterday: {len(objects_today_yesterday)}")
        if len(objects_today_yesterday) > 0:
            recent_objects = [
                obj
                for obj in objects_today_yesterday
                if obj["LastModified"] >= last_check]
            
            # use this following line only for months old data used in test
            # recent_objects = objects_today_yesterday 

            if len(recent_objects) > 0:           
                print(f"Found {len(recent_objects)} recent objects")
            count = 0
            #print("Purpose: Find recently loaded safe zips and store to queue for each scene, to trigger COG file creation lambda")
            #print(f"Zip Files processed: Images loaded between {last_check} and {start_time}")
            #starting to process zip file to see if there is active fire
            numberOfFilesProcessed = 0
            #for obj in response["Contents"]: dont have to process all 1000
            for obj in recent_objects:
                cog_format = {} # to store all bands in a product in a list of lists, one by one, here, and a list in Jupyter lab.
                product_link = f"https://sentinel-products-ca-mirror.s3.ca-central-1.amazonaws.com/{obj['Key']}"
                #if obj["LastModified"] > last_check and "MSIL2A" in product_link:
                if "MSIL2A" in product_link:
                    count = count + 1
                    #print("Product Link:", product_link) 
                    sqs.send_message(
                        QueueUrl=QUEUE_URL,
                        MessageBody=product_link
                    )
        else:
            #print(f"Failed to retrieve features. {response.status_code}")
            # if the process takes eight minutes, it will sleep 12 minutes - for every 20 minute check
            elapsed = (datetime.now(timezone.utc) - start_time).total_seconds()
            #print(f"Time taken to complete the process {elapsed} seconds")
    except Exception:
        trc_back = traceback.format_exc()
        return {'event': event, 'Error': trc_back}
