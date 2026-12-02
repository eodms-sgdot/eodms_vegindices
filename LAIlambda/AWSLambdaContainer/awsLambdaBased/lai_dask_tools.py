import xarray as xr
import rioxarray as rxr
from pathlib import Path
import os

import requests
import math
import io
import zipfile
import json
from datetime import date, datetime

import rasterio
from rasterio.shutil import copy as rio_copy
from rasterio.enums import Resampling

#import matplotlib.pyplot as plt
import numpy as np

#For finding cloud level
import xml.etree.ElementTree as ET
import glob
import stat #for read only deletions



def make_ds_from_cogs(cog_paths, chunks=None):
    band_map = {
        "green": "B03",
        "red": "B04",
        "rededge1": "B05",
        "rededge2": "B06",
        "rededge3": "B07",
        "nir08": "B08",
        "swir16": "B11",
        "swir22": "B12",
        "scl": "SCL"
    }
    missing = [source_band for source_band in band_map.values() if source_band not in cog_paths]
    if missing:
        raise KeyError(f"Missing COG paths for bands: {', '.join(missing)}")

    template = rxr.open_rasterio(cog_paths["B05"], chunks=chunks).squeeze()
    bands = {}
    for output_band, source_band in band_map.items():
        band = rxr.open_rasterio(cog_paths[source_band], chunks=chunks).squeeze()
        if (
            band.rio.crs != template.rio.crs
            or band.sizes["x"] != template.sizes["x"]
            or band.sizes["y"] != template.sizes["y"]
            or not np.array_equal(band.x.values, template.x.values)
            or not np.array_equal(band.y.values, template.y.values)
        ):
            resampling = Resampling.nearest if output_band == "scl" else Resampling.average
            band = band.rio.reproject_match(template, resampling=resampling)
        bands[output_band] = band

    ds = xr.Dataset(bands)
    if chunks is not None:
        ds = ds.chunk(chunks)
    print(ds)
    return ds


def make_ds(foldername, bandfn_prefix, bandfn_suffix):
    folder = Path(foldername)
    band_map = {
        "green": "B03_20m",
        "red": "B04_20m",
        "rededge1": "B05_20m",
        "rededge2": "B06_20m",
        "rededge3": "B07_20m",
        "nir08": "B08_10m",
        "swir16": "B11_20m",
        "swir22": "B12_20m",
        "scl": "SCL_20m"
    }
    cog_paths = {
        source_band.removesuffix("_20m"): folder / f"{bandfn_prefix}{source_band}{bandfn_suffix}"
        for source_band in band_map.values()
    }
    return make_ds_from_cogs(cog_paths, chunks={"x": 1024, "y": 1024})
    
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
