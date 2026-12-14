from pathlib import PurePosixPath
from urllib.parse import unquote_plus

import boto3
import SL2P_NetsTools as NT
import SL2P_V1
import vegIndices as veg

def lambda_handler(event, context):
    s3 = boto3.client("s3")

    record = event["Records"][0]
    bucket = record["s3"]["bucket"]["name"]
    key = unquote_plus(record["s3"]["object"]["key"])
    folder = str(PurePosixPath(key).parent)
    print(f"Processing folder: s3://{bucket}/{folder}")

    NETWORK_DIR = "./sl2p_nets"
    PRODUCTS = ["LAI", "FAPAR", "FCOVER", "ALBEDO"]
    BANDS = ["green", "red", "rededge1", "rededge2", "rededge3", "nir08", "swir16", "swir22"]
    SSR = {"NAME": "S2_SR", "LEAF_BANDS": BANDS}

    response = s3.list_objects_v2(Bucket=bucket, Prefix=f"{folder}/", Delimiter="/")
    if response.get("IsTruncated"):
        raise ValueError(f"Scene listing exceeds one page: {folder}")
    files = [obj["Key"] for obj in response.get("Contents", [])]
    b12_key = next((f for f in files if f.endswith("B12_20m_cog.tif")), None)
    scl_key = next((f for f in files if f.endswith("SCL_20m_cog.tif")), None)
    if not b12_key or not scl_key:
        print(f"Skipping {folder} - missing B12 or SCL")
        return

    metadata_keys = [f for f in files if f.endswith(".json")]
    if len(metadata_keys) != 1:
        raise ValueError(f"Expected one metadata JSON in {folder}, found {len(metadata_keys)}.")
    metadata = veg.load_metadata(s3, bucket, folder, metadata_keys[0])
    cog_paths = veg.discover_cogs(s3, metadata, bucket, folder)
    if cog_paths is None:
        print(f"Skipping {folder} - missing B08")
        return
    ds_options = SL2P_V1.make_DS_options(str(NETWORK_DIR), SSR)
    nets, _ = NT.makeModels(ds_options)
    vps = {product: SL2P_V1.make_VP_options(product) for product in PRODUCTS}
    veg.process_scene(metadata, cog_paths, nets, vps, folder, metadata_keys[0])

