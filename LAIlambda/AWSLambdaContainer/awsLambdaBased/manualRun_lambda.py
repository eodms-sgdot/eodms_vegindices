from pathlib import Path
#from awsLambdaBased import save_activeFire_as_polygonsTools as firePolygonsTools
#import manualRun_forPolysTools as firePolygonsTools
import boto3
from urllib.parse import urlparse
from pathlib import PurePosixPath
import SL2P_NetsTools as NT
import SL2P_V1
import vegIndices as veg

count = 0
#if files are in s3 bucket
s3 = boto3.client("s3")

bucket = "sentinel-2-ard"
prefix = "s2-ard-input/Input_COG_Images/07VDJ/"

NETWORK_DIR = "./sl2p_nets"
PRODUCTS = ["LAI", "FAPAR", "FCOVER", "ALBEDO"]
BANDS = ["green", "red", "rededge1", "rededge2", "rededge3", "nir08", "swir16", "swir22"]
SSR = {"NAME": "S2_SR", "LEAF_BANDS": BANDS}
paginator = s3.get_paginator("list_objects_v2")

folder_files = {}

for page in paginator.paginate(Bucket=bucket, Prefix=prefix):
    for obj in page.get("Contents", []):
        key = obj["Key"]

        folder = str(PurePosixPath(key).parent)

        if folder not in folder_files:
            folder_files[folder] = {
                "b12": None,
                "scl": None
            }

        if key.endswith("B12_20m_cog.tif"):
            folder_files[folder]["b12"] = key

        elif key.endswith("SCL_20m_cog.tif"):
            folder_files[folder]["scl"] = key
        elif key.endswith(".json"):
            folder_files[folder]["meta"] = key

count = 0
for folder, files in folder_files.items():
    count = count + 1
    b12_key = files["b12"]
    scl_key = files["scl"]
    metadata_key = files["meta"]
    print(f"Folder: {folder}")
    if not b12_key or not scl_key:
        print(f"Skipping {folder} - missing B12 or SCL")
        continue

    b12_cog_file = PurePosixPath(
        urlparse(f"s3://{bucket}/{b12_key}").path
    )

    scl_cog_file = PurePosixPath(
        urlparse(f"s3://{bucket}/{scl_key}").path
    )
    
    meta_json_file = PurePosixPath(
        urlparse(f"s3://{bucket}/{metadata_key}").path
    )
    safeFileName = b12_cog_file.parent.name

    print(f"Processing folder {count}: {safeFileName}")
    print(f"B12: {b12_cog_file}")
    print(f"SCL: {scl_cog_file}")
    print(f"Metadata: {meta_json_file}")
    #remember folder extends the prefix with the date
    metadata = veg.load_metadata(s3, bucket, folder, metadata_key)
    cog_paths = veg.discover_cogs(s3, metadata, bucket, folder)
    #for Nov testing purposes
    if cog_paths is None:
        print(f"Skipping {folder} - missing B08")
        continue
    ds_options = SL2P_V1.make_DS_options(str(NETWORK_DIR), SSR)
    nets, _ = NT.makeModels(ds_options)
    vps = {product: SL2P_V1.make_VP_options(product) for product in PRODUCTS}
    veg.process_scene(metadata, cog_paths, nets, vps, folder, safeFileName)
    print("----------------------------------------------------------------------------")
