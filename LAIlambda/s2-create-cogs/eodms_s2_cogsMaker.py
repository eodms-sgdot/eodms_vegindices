from pathlib import Path
import os

import requests
import math
import io
from io import StringIO
import zipfile
import json
from datetime import date, datetime

import rasterio
from rasterio.shutil import copy as rio_copy
from rasterio.enums import Resampling #can be used to convert B08 from 10m to 20m

#import matplotlib.pyplot as plt
import numpy as np

#For finding cloud level
import xml.etree.ElementTree as ET
import glob
import shutil # to delete if cloud level is more than 30%
import stat #for read only deletions
import csv # for cloud level records
import boto3
s3 = boto3.client("s3")
Input_BUCKET=os.environ["Input_BUCKET"] #sentinel-2-ard
Input_PREFIX=os.environ["Input_PREFIX"] #s2-ard-input/Input_COG_Images

def start_a_new_cloud_meta_csv_record(metadataCSVFileName):
    s3_key = metadataCSVFileName
    csv_buffer = StringIO() #RAM buffer
    writer = csv.writer(csv_buffer)
    writer.writerow([
    'safeFileName', 'cloud_percent', 'crs', 'sza', 'vza', 'saa', 'vaa', 'scale', 'offset'
    ])

    s3.put_object(
        Bucket=Input_BUCKET,
        Key=s3_key,
        Body=csv_buffer.getvalue(),
        ContentType='text/csv'
        )
    print(f"CSV created in s3://{Input_BUCKET}/{s3_key}")   

def write_to_csv(filename, data):
    key = filename

    # Read existing CSV
    obj = s3.get_object(Bucket=Input_BUCKET, Key=key)
    existing_csv = obj['Body'].read().decode('utf-8')

    # Load into buffer
    buffer = StringIO(existing_csv)

    # Move cursor to end
    buffer.seek(0, 2)

    writer = csv.writer(buffer)

    writer.writerow(data)
    # Upload updated CSV
    s3.put_object(
    Bucket=Input_BUCKET,
    Key=key,
    Body=buffer.getvalue(),
    ContentType='text/csv'
    )

def make_cog_from_safeZip(product_link, bands):
    safeFileName = None
    try:
        safe_path, cloud_percent, crs, sza, saa, vza, vaa, scale, offset = process_product_link(product_link)
        print(f"{safe_path}: {cloud_percent}% cloud, {crs}, sza{sza}, vza{vza}, saa{saa}, vaa{vaa}")
        safeFileName_withSAFE_Ext = os.path.basename(safe_path)
        safeFileName = os.path.splitext(safeFileName_withSAFE_Ext)[0]

        grid_str = safeFileName[39:44] 
        metadataCSVFileName = f"{Input_PREFIX}/{grid_str}/{grid_str}_cloud_percent_and_metadata.csv"
        print(f"CSV File is located at: {metadataCSVFileName}")
        try:
            s3.head_object(Bucket=Input_BUCKET, Key=metadataCSVFileName)
        except s3.exceptions.ClientError as error:
            if error.response["Error"]["Code"] == "404":
                start_a_new_cloud_meta_csv_record(metadataCSVFileName)
            else:
                raise

        table_data = [safeFileName, cloud_percent, crs, sza, vza, saa, vaa, scale, offset]
        write_to_csv(metadataCSVFileName, table_data)
        metadata = {
        "product_name": safeFileName,
        "cloud_percent": cloud_percent,
        "crs": crs,
        "sun_azimuth": saa,
        "sun_zenith": sza,
        "view_azimuth": vaa,
        "view_zenith": vza
        }
        upload_as_json(safeFileName, metadata)
        get_bands_as_cogs(bands, safe_path, scale, offset)
    finally:
        temp_input_dir = "/tmp/input_images"
        if os.path.isdir(temp_input_dir):
            shutil.rmtree(temp_input_dir, onerror=remove_readonly)
        if safeFileName:
            metadata_file = f"/tmp/{safeFileName}.json"
            if os.path.exists(metadata_file):
                os.remove(metadata_file)

# ---------------------------------------------
# Function to upload metadata as json to s3
# ---------------------------------------------
def upload_as_json(safeFileName, metadata):
    # Save locally
    json_file = f"/tmp/{safeFileName}.json"

    with open(json_file, "w") as f:
        json.dump(metadata, f, indent=2)

    date_str = safeFileName[11:19] # 20260804
    sat_str=safeFileName[0:3]
    year = date_str[:4]
    month = date_str[4:6]
    day = date_str[6:8]
    grid_str = safeFileName[39:44] 
    # Upload to S3
    #s3.upload_file(
    #    json_file,
    #    "sentinel-2-ard",
    #    f"s2-ard-input/Input_COG_Images/{grid_str}/{date_str}/{sat_str}/metadata_{safeFileName}.json"
    #)
    s3.upload_file(
        json_file,
        Input_BUCKET,
        f"{Input_PREFIX}/{grid_str}/{date_str}/{sat_str}/metadata_{safeFileName}.json"
    )

    print(f"Uploaded metadata/{safeFileName}.json")
# ---------------------------------------------
# Function to find cloud percentage and CRS
# ---------------------------------------------
def find_metadata_values(start_directory):
    xml_file = None
    for root, dirs, files in os.walk(start_directory):
        for file in files:
            if file in ("MTD_MSIL2A.xml", "MTD_MSIL1C.xml"):
                xml_file = os.path.join(root, file)
                break
        if xml_file: #you get inspire.xml in this not useful - check above logic
            break
    #"MTD_MSIL2A.xml"
    #--- 1. Find product XML (cloud info) ---
    print(f"-------- Extracting cloud level info from {xml_file}")
    tree = ET.parse(xml_file)
    root = tree.getroot()
    cloud = float(root.find(".//Cloud_Coverage_Assessment").text)
    scale = float(root.find(".//BOA_QUANTIFICATION_VALUE").text)
    offset = float(root.find(".//BOA_ADD_OFFSET").text)
    # MTD_TL.xml
     #--- 2. Find product XML (CRS info) ---
    tile_xml = glob.glob(os.path.join(start_directory, "**", "MTD_TL.xml"), recursive=True)

    crs = None
    if tile_xml:
        tree = ET.parse(tile_xml[0])
        root = tree.getroot()
        #crs = root.find(".//HORIZONTAL_CS_CODE").text
        
        # handle namespace
        ns = {'n1': root.tag.split('}')[0].strip('{')}

        node = root.find(".//n1:HORIZONTAL_CS_CODE", ns)
        if node is None:  # fallback if namespace not required
            node = root.find(".//HORIZONTAL_CS_CODE")

        if node is not None:
            crs = node.text   # e.g. "EPSG:32632"
            
        sza_node = root.find(".//n1:Mean_Sun_Angle/n1:ZENITH_ANGLE", ns)
        if sza_node is None:  # fallback if namespace not required
            sza_node = root.find(".//Mean_Sun_Angle/ZENITH_ANGLE")

        if sza_node is not None:
            sza = float(sza_node.text.strip())   # e.g. "17.5"
        
        sun_elevation = 90 - sza
        
        saa_node = root.find(".//n1:Mean_Sun_Angle/n1:AZIMUTH_ANGLE", ns)
        if saa_node is None:  # fallback if namespace not required
            saa_node = root.find(".//Mean_Sun_Angle/AZIMUTH_ANGLE")

        if saa_node is not None:
            saa = float(saa_node.text.strip())   # e.g. "17.5"
            
        vza_list = []
        vaa_list = []

        for angle in root.findall(".//Mean_Viewing_Incidence_Angle"):
            zenith = angle.find("ZENITH_ANGLE")
            azimuth = angle.find("AZIMUTH_ANGLE")

            if zenith is not None:
                vza_list.append(float(zenith.text))

            if azimuth is not None:
                vaa_list.append(float(azimuth.text))

        vza = sum(vza_list) / len(vza_list)
        vaa = sum(vaa_list) / len(vaa_list)
        
    #print (f"-------- CRS of this image is: {crs}")
    if cloud < 30:
        print("-------- ✅ Keep this scene")
    else:
        print("-------- ❌ Too cloudy")
    return crs,cloud, sza, saa, vza, vaa, scale, offset

# ---------------------------------------------
# Function to download the s3 data locally to process and get cloud and crs from XML before July 20 2026 - after that STAC has it as attribute
# ---------------------------------------------
def process_product_link(product_link):
    print(f"Entered process product link {product_link}")
    zip_url = product_link
    # Extract all files

    # Directory to extract files to
    extract_to = "/tmp/input_images/sentinel_2_safe"
    os.makedirs(extract_to, exist_ok=True)
    print(f"Going to extract to {extract_to}")
    response = requests.get(zip_url)
    extract_to_path = Path("/tmp/input_images/sentinel_2_safe")
    if response.status_code == 200:
        with zipfile.ZipFile(io.BytesIO(response.content)) as zip_ref:
            zip_ref.extractall(extract_to)
        print("Successfully extracted the zip file")
    else:
        print(f"Failed to receive zip from {zip_url}")
    # zip_name = os.path.splitext(os.path.basename(zip_url))[0]
    # start_directory = extract_to + "/" + zip_name + ".SAFE"
    safe_dirs = list(extract_to_path.rglob("*.SAFE"))
    if not safe_dirs:
        raise FileNotFoundError(f"The downloaded archive contains no .SAFE directory: {product_link}")
    safe_path = str(safe_dirs[0])
    print(f"-------- Files extracted to '{safe_path}' ")
    crs, cloud_level, sza, saa, vza, vaa, scale, offset = find_metadata_values(safe_path)
    return safe_path, cloud_level, crs, sza, saa, vza, vaa, scale, offset        
# ---------------------------------------------
# Function to remove files that are read only
# ---------------------------------------------
def remove_readonly(func, path, exc_info):
    os.chmod(path, stat.S_IWRITE)
    func(path)
# download functions stop until there
    
# now process function starts
# ---------------------------------------------
# Function to find image directory location in .SAFE extracted folder
# ---------------------------------------------
def find_img_data_dir(start_path):
    for root, dirs, files in os.walk(start_path):
        if "IMG_DATA" in dirs:
            return os.path.join(root, "IMG_DATA")
    return None

# ---------------------------------------------
# Function to find band location, because some are at 10m, some at 20m, some at 60m
# ---------------------------------------------    
def find_file_by_band_name(search_dir, band_to_search):
    for root, dirs, files in os.walk(search_dir):
        for file in files:
            if band_to_search in file:
                #return os.path.join(root, file)
                return root, file
    return None, None

# ---------------------------------------------
# Function to find a band and make it into a COG file
# ---------------------------------------------
def find_band_jp2file_make_cog(directory_to_search, band_to_search, safeFileName, scale, offset):
    band_file_dir, found_file = find_file_by_band_name(directory_to_search, band_to_search)
    if not found_file:
        raise FileNotFoundError(f"Could not find {band_to_search} JP2 under {directory_to_search}")
    band_filename = os.path.splitext(os.path.basename(found_file))[0]
    input_jp2 = os.path.join(band_file_dir, found_file)

    # without using scale and offset - first method
    with rasterio.open(input_jp2) as src:
        jp2_crs = src.crs
        cog_profile = src.profile.copy()

    #print(f"JP2 CRS is {jp2_crs}")

    # Output COG file path
    output_dir = os.path.join("/tmp", "input_images", "Input_COG_Images", safeFileName)
    
    # Create folders if they don't exist
    os.makedirs(output_dir, exist_ok=True)

    
    output_cog = os.path.join(
        output_dir,
        band_filename + "_cog.tif"
    )
    
    # Define COG profile
    cog_profile.update({
        'driver': 'COG',
        'compress': 'deflate',
        'blocksize': 512,
        'overview_resampling': Resampling.nearest
    })

    # Convert JP2 to COG
    rio_copy(input_jp2, 
        output_cog,  
        #**cog_profile
        # to avoid warnings - crs, ht etc will go directly from jp2
        driver="COG",
        COMPRESS="DEFLATE",
        OVERVIEWS="AUTO")
    print(f"Converted JP2 to Cloud Optimized GeoTIFF: {output_cog}")
    sat_str = safeFileName[0:3]
    date_str = safeFileName[11:19] # 20260804
    year = date_str[:4]
    month = date_str[4:6]
    day = date_str[6:8]
    grid_str = safeFileName[39:44] 
    s3.upload_file(
        output_cog,
        "sentinel-2-ard",
        f"s2-ard-input/Input_COG_Images/{grid_str}/{date_str}/{sat_str}/{band_filename}_cog.tif"
        )
    return output_cog

# ---------------------------------------------
# Function to convert each band into a COG
# ---------------------------------------------
def get_bands_as_cogs(bands, inputDataDir, scale, offset):
    img_data_path = find_img_data_dir(inputDataDir)
    safeFileName_withSAFE_Ext = os.path.basename(inputDataDir)
    safeFileName = os.path.splitext(safeFileName_withSAFE_Ext)[0]
    if not img_data_path:
        raise FileNotFoundError(f"Could not find IMG_DATA under {inputDataDir}")
    print(f"'img_data' directory found at: {img_data_path}")
    results = {}
    
    for band in bands:
        resolution = "R10m" if band == "B08" else "R20m"
        band_dir = os.path.join(img_data_path, resolution)
        if not os.path.isdir(band_dir):
            raise FileNotFoundError(f"Could not find {resolution} band directory: {band_dir}")
        results[band] = find_band_jp2file_make_cog(band_dir, band, safeFileName, scale, offset)
        
    return results

    
def find_scale_offset(foldername, bandfn_prefix, bandfn_suffix):
    red_file = (
        Path(foldername)
        / f"{bandfn_prefix}B04_20m{bandfn_suffix}"
    )

    da = rxr.open_rasterio(red_file).squeeze()

    print(da.attrs)
    print(da.dtype)
    print(da.min().compute())
    print(da.max().compute())