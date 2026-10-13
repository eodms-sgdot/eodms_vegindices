import xarray as xr
import rioxarray as rxr
from pathlib import Path

# --------------------------------------------------------------
# Function to get bbox for a given lat long and a radius length
# --------------------------------------------------------------
def bbox_from_point(lat, lon, half_size_km=1):
    # Convert km to degrees
    d_lat = half_size_km / 111.0
    d_lon = half_size_km / (111.0 * math.cos(math.radians(lat)))
    
    min_lat = lat - d_lat
    max_lat = lat + d_lat
    min_lon = lon - d_lon
    max_lon = lon + d_lon

    return [min_lon, min_lat, max_lon, max_lat]
    
# ---------------------------------------------
# Function to get bbox for a given geojson file
# ---------------------------------------------
def get_bbox(geojson_path):
    """Extracts bounding box coordinates from an input vector data file"""
    gdf = gpd.read_file(geojson_path) # you can use a .shp file also here directly

    if gdf.crs.to_epsg() != 4326:
        gdf = gdf.to_crs(4326)
    bbox = tuple([float(b) for b in gdf.total_bounds])

    return bbox

# ---------------------------------------------
# Function to find cloud percentage and CRS
# ---------------------------------------------
def find_cloud_level(start_directory):
    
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
        
    #print (f"-------- CRS of this image is: {crs}")
    if cloud < 30:
        print("-------- ✅ Keep this scene")
    else:
        print("-------- ❌ Too cloudy")
    return crs,cloud
    
# ---------------------------------------------
# Function to download the s3 data locally to process and get cloud and crs from XML before July 20 2026 - after that STAC has it as attribute
# ---------------------------------------------
def process_product_link(product_link, firename):
    zip_url = product_link
    # Directory to extract files to
    extract_to = "./sentinel_2_data/2026_Fires/" + firename
    # Download and extract a sentinel 2 SAFE zip
    os.makedirs(extract_to, exist_ok=True)

    # Extract all files
    zip_name = os.path.splitext(os.path.basename(zip_url))[0]
    # Download and extract
    response = requests.get(zip_url)
    if response.status_code == 200:
        with zipfile.ZipFile(io.BytesIO(response.content)) as zip_ref:
            zip_ref.extractall(extract_to)
        start_directory = extract_to + "/" + zip_name + ".SAFE"
        print(f"-------- Files extracted to '{start_directory}' ")
        crs, cloud_level = find_cloud_level(start_directory)
        return start_directory, cloud_level, crs
    else:
        print(f"Failed to download ZIP file. Status code: {response.status_code}")
        return none
        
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
    return None

# ---------------------------------------------
# Function to find a band and make it into a COG file
# ---------------------------------------------
def find_band_jp2file_make_cog(directory_to_search, band_to_search, safeFileName, firename):
    band_file_dir, found_file = find_file_by_band_name(directory_to_search, band_to_search)
    band_filename = os.path.splitext(os.path.basename(found_file))[0]
    if found_file:
        print(f"File found: {found_file}")
        print(f"Base name of file: {band_filename}")
        print(f"Directory of file: {band_file_dir}")
    else:
        print("No matching file found.")
     # Input JP2 file path
    input_jp2 = band_file_dir + "/" + band_filename + ".jp2"
    
    with rasterio.open(input_jp2) as src:
        jp2_crs = src.crs
        cog_profile = src.profile.copy()

    #print(f"JP2 CRS is {jp2_crs}")

    # Output COG file path
    output_dir = os.path.join(".", "Result_Images", "Input_COG_Images", firename, safeFileName)
    
    # Create folders if they don't exist
    os.makedirs(output_dir, exist_ok=True)

    
    output_cog = os.path.join(
        output_dir,
        band_filename + "_cog.tif"
    )
    
    # Define COG profile
    cog_profile.update = {
        'driver': 'COG',
        'compress': 'deflate',
        'blocksize': 512,
        'overview_resampling': Resampling.nearest
    }

    # Convert JP2 to COG
    rio_copy(input_jp2, output_cog,  **cog_profile)

    print(f"Converted {input_jp2} to Cloud Optimized GeoTIFF: {output_cog}")
    return output_cog

# ---------------------------------------------
# Function to convert each band into a COG
# ---------------------------------------------
def get_bands_as_cogs(bands, inputDataDir, firename):
    img_data_path = find_img_data_dir(inputDataDir)
    safeFileName_withSAFE_Ext = os.path.basename(inputDataDir)
    safeFileName = os.path.splitext(safeFileName_withSAFE_Ext)[0]
    if img_data_path:
        print(f"'img_data' directory found at: {img_data_path}")
    else:
        print("No 'img_data' directory found.")
    
    results = {}
    
    for band in bands:
        if band == "B04":
            path = img_data_path + "/R20m"
        else:
            path = img_data_path
    
        results[band] = find_band_jp2file_make_cog(path, band, safeFileName, firename)
        
    return results

def make_ds(foldername, bandfn_prefix, bandfn_suffix):
    foldername = r"..\InputCOGImages\Ottawa\S2C_MSIL2A_20260926T155011_N0513_R054_T18TVR_20260926T202610"
    bandfn_prefix = "T18TVR_20260926T155011_"
    bandfn_suffix = "_cog.tif"
    BANDS = [
        "green", "red", "rededge1", "rededge2",
        "rededge3", "nir08", "swir16", "swir22"
    ]
    folder = Path(foldername)
    
    band_map = {
        "green": "B03_10m",
        "red": "B04_20m",
        "rededge1": "B05_20m",
        "rededge2": "B06_20m",
        "rededge3": "B07_20m",
        "nir08": "B08_10m",
        "swir16": "B11_20m",
        "swir22": "B12_20m",
        "scl": "SCL_20m"
    }
    
    ds = xr.Dataset(
        {
            band: rxr.open_rasterio(
                folder / f"{bandfn_prefix}{code}{bandfn_suffix}",
                chunks={"x": 1024, "y": 1024}
            ).squeeze()
            for band, code in band_map.items()
        }
    )
    print(ds)
    
    return ds
    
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