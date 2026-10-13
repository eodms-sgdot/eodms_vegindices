import os
import glob
import datetime
import rasterio
import rioxarray

import numpy as np
import xarray as xr
import dask.array as da


S2A_sensor     = 21
S2B_sensor     = 22
S2C_sensor     = 23
MAX_S2_CODE    = 40

S1B_sensor     = 41
S1B_sensor     = 42
MAX_S1_CODE    = 50

TOA_ref        = 1
sur_ref        = 2

DPB_band       = 0
BLU_band       = 1
GRN_band       = 2
RED_band       = 3
NIR_band       = 4
SW1_band       = 5
SW2_band       = 6
RED1_band      = 7
RED1_band      = 8
RED1_band      = 9
WV_band        = 10


pix_QA          = 'QC'
pix_score       = 'score'
pix_CP          = 'cloud_prob'
score_target    = 'score_target'
pix_date        = 'date'
pix_sensor      = 'sensor' 
neg_blu_score   = 'neg_blu_score'
Texture_name    = 'texture'
mosaic_ssr_code = 'ssr_code'
PARAM_NDVI      = 'ndvi'

LC_map         = 'LC_map'
LC_water       = 1
LC_veg         = 2

LC_nVeg_ST_B   = 3    # non-vegetated targets with SWIR1 > NIR and DDV feature
LC_nVeg_ST_nB  = 4    # non-vegetated targets with SWIR1 > NIR and no DDV feature
LC_nVeg_nST_B  = 5    # non-vegetated targets with SWIR1 < NIR and DDV feature
LC_nVeg_nST_nB = 10   # non-vegetated targets with SWIR1 < NIR and no DDV feature
LC_nVeg        = 10





# The integer code for the band types to be attached to images
EXTRA_NONE  = 0
EXTRA_ANGLE = 1
EXTRA_NDVI  = 2
EXTRA_CODE  = 3     # sensor code

DATA_TYPE   = ['S2_SR', 'LS8_SR', 'LS9_SR', 'LS7_SR', 'LS5_SR', 'S2_TOA', 'LS8_TOA', 'LS9_TOA', 'LS7_TOA', 'LS5_TOA']
STD_6_BANDS = ['blue', 'green', 'red', 'nir08', 'swir16', 'swir22']
MONTH_NAMES = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec']

SSR_META_DICT = {
  'S2_SR': { 'NAME': 'S2_SR',
             'SSR_CODE': S2B_sensor,
             'DATA_UNIT': sur_ref,
             'GAIN': 0.0001,
             'OFFSET': 0,                          
             'ALL_BANDS': ['blue', 'green', 'red', 'rededge1', 'rededge2', 'rededge3', 'nir08', 'swir16', 'swir22'],             
             'SIX_BANDS': ['blue', 'green', 'red', 'nir08', 'swir16', 'swir22'],
             'NoA_BANDS': ['red', 'rededge1', 'rededge2', 'rededge3', 'nir08', 'swir16', 'swir22'],
             'LEAF_BANDS':['green', 'red', 'rededge1', 'rededge2', 'rededge3', 'nir08', 'swir16', 'swir22'],
             'GEE_NAME': 'COPERNICUS/S2_SR_HARMONIZED',
             'CLOUD': 'CLOUDY_PIXEL_PERCENTAGE',
             'SZA': 'view:sun_elevation',
             'SAA': 'view:sun_azimuth', 
             'VZA': 'view:sun_elevation',            
             'VAA': 'view:sun_azimuth',
             'BLU': 'blue',
             'GRN': 'green',
             'RED': 'red',
             'NIR': 'nir08',
             'SW1': 'swir16',
             'SW2': 'swir22'},
}


#############################################################################################################
# Description: This function saves each time slice of specified bands in a xarray Dataset to separate 
#              GeoTIFF files.
#
#############################################################################################################
def save_temporal_images(ready_IC, out_dir, band_names=["pix_score"], x_dim='x', y_dim='y', crs=None):
  """
  Args:
    ready_IC (xr.Dataset):  Input dataset containing the bands to save;
    out_dir (str):          Output directory path;
    band_names (list):      List of band/variable names to save;
    x_dim (str):            Name of the x spatial dimension (default: 'x');
    y_dim (str):            Name of the y spatial dimension (default: 'y');
    crs (str or CRS):       CRS to write if missing (e.g. 'EPSG:4326'). If None, reads from dataset.

  """
  os.makedirs(out_dir, exist_ok=True)

  # ── Select and compute specified bands at once ────────────────────────────
  subset = ready_IC[band_names].compute()

  # ── Resolve CRS ───────────────────────────────────────────────────────────
  if crs is None:
    crs = (ready_IC.rio.crs
           or ready_IC.attrs.get('crs')
           or ready_IC.attrs.get('spatial_ref'))
    if crs is None:
      raise ValueError("CRS not found on dataset — pass it explicitly via the crs= argument.")

  # ── Write one GeoTIFF per band per time step ──────────────────────────────
  for band in band_names:
    band_da = subset[band]
    band_da = (band_da
               .rio.set_spatial_dims(x_dim=x_dim, y_dim=y_dim)
               .rio.write_crs(crs))

    for i, t in enumerate(band_da.coords['time'].values):
      slice_da = (band_da.sel(time=t) *100).astype(np.int16)
      ts_str   = str(t)[:10]   # e.g. "2023-06-15"
      out_path = os.path.join(out_dir, f"{band}_{ts_str}_{i:03d}.tif")

      slice_da.rio.to_raster(
        out_path,
        driver    = "GTiff",
        dtype     = "int16",
        compress  = "deflate",
        tiled     = True,
        blockxsize= 256,
        blockysize= 256,
      )
      print(f"Saved: {out_path}")
