import boto3
import rasterio
import numpy as np
import tempfile
import os
#from rasterio.windows import Window
#from rasterio.vrt import WarpedVRT
#from rasterio.enums import Resampling
#from rasterio.crs import CRS
#import subprocess

BUCKET = "sentinel-2-ard"
INPUT_PREFIX = "s2-ard-input/ProcessedProducts/LeafAreaIndex/"
OUTPUT_PREFIX = "s2-ard-input/ProcessedProducts/LeafAreaIndex/LAI_monthly_composites/"

BLOCK_SIZE = 512
s3 = boto3.client("s3")

def find_all_tiles():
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
                tiles.append(tile)

    return sorted(tiles)

def find_lai_files(tile, yymm):
    """Find all November LAI GeoTIFFs for one tile."""
    MONTH = yymm
    prefix = f"{INPUT_PREFIX}{tile}/"
    print(f"Searching in {BUCKET}/ {prefix}")
    paginator = s3.get_paginator("list_objects_v2")
    lai_files = []

    for page in paginator.paginate(
        Bucket=BUCKET,
        Prefix=prefix
    ):
        for obj in page.get("Contents", []):
            key = obj["Key"]

            if (
                MONTH in key
                and key.lower().endswith(".tif")
                and os.path.basename(key).startswith("LAI_")
            ):
                lai_files.append(key)

    return sorted(lai_files)

def create_monthly_composite(tile, yymm):
    files = find_lai_files(tile, yymm)
    MONTH = yymm
    if not files:
        print(f"No LAI files found for {tile}")
        return

    print(f"{tile}: Found {len(files)} LAI images")

    datasets = []

    try:
        for key in files:
            path = f"/vsis3/{BUCKET}/{key}"
            datasets.append(rasterio.open(path))

        reference = datasets[0]

        # Ensure all rasters share the same grid.
        for ds in datasets[1:]:
            if (
                ds.crs != reference.crs
                or ds.transform != reference.transform
                or ds.width != reference.width
                or ds.height != reference.height
            ):
                raise ValueError(
                    f"Raster grid mismatch: {ds.name}"
                )

        profile = reference.profile.copy()

        profile.update(
            driver="GTiff",
            dtype="float32",
            count=1,
            nodata=-9999,
            compress="deflate",
            tiled=True,
            blockxsize=512,
            blockysize=512
        )

        with tempfile.TemporaryDirectory() as tmp:

            output_file = os.path.join(
                tmp,
                f"LAI_{tile}_{MONTH}_median.tif"
            )

            with rasterio.open(
                output_file, "w", **profile
            ) as dst:

                for row in range(0, reference.height, BLOCK_SIZE):
                    for col in range(0, reference.width, BLOCK_SIZE):

                        window = Window(
                            col,
                            row,
                            min(BLOCK_SIZE, reference.width - col),
                            min(BLOCK_SIZE, reference.height - row)
                        )

                        stack = []

                        for ds in datasets:

                            data = ds.read(
                                1,
                                window=window,
                                masked=True
                            )

                            stack.append(
                                data.astype("float32").filled(np.nan)
                            )

                        stack = np.stack(stack)

                        # Ignore NoData and non-finite values.
                        with np.errstate(
                            all="ignore"
                        ):
                            median = np.nanmedian(stack, axis=0)

                        median = np.where(
                            np.isfinite(median),
                            median,
                            -9999
                        ).astype("float32")

                        dst.write(
                            median,
                            1,
                            window=window
                        )

            output_key = (
                f"{OUTPUT_PREFIX}{tile}/"
                f"LAI_{tile}_{MONTH}_median.tif"
            )

            s3.upload_file(
                output_file,
                BUCKET,
                output_key
            )

            print(f"Saved: s3://{BUCKET}/{output_key}")
    finally:
        for ds in datasets:
            ds.close()
