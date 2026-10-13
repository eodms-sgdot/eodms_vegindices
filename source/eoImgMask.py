import os
import dask
import numpy as np
import xarray as xr
import dask.array as da

import eoImage as eoIM


CLEAR_MASK = 1
WATER_MASK = 2
SNOW_MASK  = 3
SATU_MASK  = 4   #Radiometric satuation



#############################################################################################################
# Description: This function extracts a type of mask from the specific bands in a given image. The masks were
#              created by the image provider.
#
# SCL Class Table
# value     Description
#   1       Saturated or defective
#   2       Dark area pixels
#   3       Cloud Shadow
#   4       Vegetation
#   5       Bare soils
#   6       Water
#   7       Clouds low probability
#   8       Clouds medium probability
#   9       Clouds high probability
#   10      Cirrus
#   11      Snow/Ice
#
# Revision history:  2026-Feb-13  Lixin Sun  Initial creation
#  
#############################################################################################################
def Img_VenderMask(Image, SsrData, MaskType):
  '''This function extracts a specified mask from the intrinsic QA band of a given Landsat image.

     Args:
       Image(xarray Dataset): a given ecified sensor;
       SsrData(Dictionary): a dictionary containing some info on a sensor  (LS 5/7/8/9 and S2);       
       MaskType(int): the mask type code (CLEAR_MASK, WATER_MASK, SNOW_MASK and SATU_MASK).'''         
 
  ssr_code  = SsrData['SSR_CODE']
  #data_unit = SsrData['DATA_UNIT']
  mask_type = int(MaskType)  
  
  if ssr_code > eoIM.MAX_LS_CODE and ssr_code < eoIM.MAX_S2_CODE:  # For Sentinel-2 image
    # For Sentinel-2 from AWS, only 'SCL' is available
    scl = Image['scl'].astype('uint8')
  
    if mask_type == CLEAR_MASK:      
      return ((scl >= 4) & (scl <= 6)) | (scl == 11)  #| (scl == 2)
    
    elif mask_type == WATER_MASK:
      return (scl == 6)
    
    elif mask_type == SNOW_MASK:
      return (scl == 11)
    
    elif mask_type == SATU_MASK:
      return (scl == 1)
    
    else:
      return xr.zeros_like(scl, dtype='uint8')
    
  else:
    raise ValueError("Img_VenderMask currently supports Sentinel-2 only.")





#############################################################################################################
# Description: This function creates a value-invalid pixel mask (1 => invalid value pixels) for an image.
# 
# Revision history:  2026-Feb-13  Lixin Sun  Initial creation
#
#############################################################################################################
def Img_ValueMask(Image, SsrData, MaxRef):
  '''Creates a value-invalid pixel mask (1 => value_invalid pixel) for an image.

     Args:
       Image(xrDS): a given xarray dataset object;
       SsrData(Dictionary): A Dictionary with metadata for a sensor and data unit;
       MaxRef(int): a maximum surfcae reflectance value (1 or 100).'''
  
  #===========================================================================================================
  # Extract optical bands 
  #===========================================================================================================
  band_names = SsrData['SIX_BANDS']
  used_img   = Image[[b for b in band_names if b in Image]]

  #===========================================================================================================
  # Create valid value mask
  #===========================================================================================================
  max_val = 1.05 * MaxRef
  min_val = -0.005 * MaxRef
  
  mask = ((used_img < min_val) | (used_img > max_val) | used_img.isnull())

  # Collapse across bands → single mask
  mask = mask.to_array().any(dim="variable")

  return mask.astype("uint8")




#############################################################################################################
# Description: This function creates a water pixel mask (1 => water) for an image.
#
# Revision history:  2026-Feb-13  Lixin Sun  Initial creation
# 
#############################################################################################################
def Img_WaterMask(Image, SsrData):
  '''Creates a snow/ice pixel mask (1 => snow/ice) for an image.

     Args:
       Image(ee.Image): a given ee.Image object;
       SsrData(Dictionary): A Dictionary containing metadata associated with a sensor and data unit.'''

  #grn = Image['green']
  red = Image['red']
  sw1 = Image['swir16']

  #ndsi = (grn - sw1)/(grn + sw1)  
  water_mask = sw1 < red
  
  intrin_mask = Img_VenderMask(Image, SsrData, WATER_MASK)

  return water_mask | intrin_mask



#############################################################################################################
# Description: This function creates a snow pixel mask (1 => snow) for an image.
#
# Revision history:  2026-Feb-13  Lixin Sun  Initial creation
# 
#############################################################################################################
def Img_SnowMask(Image, SsrData, MaxRef):
  '''Creates a snow/ice pixel mask (1 => snow/ice) for an image.

     Args:
       Image(xrDS): a given xrDS image object;
       SsrData(Dictionary): A Dictionary containing metadata associated with a sensor and data unit;
       MaxRef(float): The maximum surface reflectance value.'''

  grn = Image['green']
  red = Image['red']
  sw1 = Image['swir16']

  #ndsi = (grn - sw1)/(grn + sw1)  
  grn_thresh = 0.1 * MaxRef
  snow_mask = (sw1 < red) & (grn > grn_thresh) 
  
  intrin_mask = Img_VenderMask(Image, SsrData, SNOW_MASK)

  return snow_mask | intrin_mask





#############################################################################################################
# Description: This function creates a valid pixel mask (mask out cloud, shadow, invalid value and saturated
#              pixels)for an image.
#
# Note:        The given image could be acquired either by a Sentinel-2 or a Landsat sensor.
#
# Revision history:  2020-Dec-20  Lixin Sun  Initial creation.
#                    2022-Jun-24  Lixin Sun  Modified according to the changes of the called functions.
#                    2022_Jul-26  Lixin Sun  Replaced "Img_VenderMask" for CLEAR_MASK with "Img_ClearMask", 
#                                            which includes customized cloud and shadow detections.
#############################################################################################################
def Img_ValidMask(Image, SsrData, MaxRef):
  '''Creates a valid pixel mask (mask out cloud, shadow, invalid value and saturated pixels) for an image.

     Args:
       Image(ee.Image): a given ee.Image object;
       SsrData(Dictionary): A Dictionary containing metadata associated with a sensor and data unit;
       MaxRef(int): a maximum reflectance value (1 or 100).'''

  clear_mask = 1 - Img_VenderMask(Image, SsrData, CLEAR_MASK)
  satur_mask = Img_VenderMask(Image, SsrData, SATU_MASK)
  value_mask = Img_ValueMask (Image, SsrData, MaxRef)

  return clear_mask | satur_mask   #| value_mask




def get_water_map(xrDS):
  """
    Args:
      xrDS(xarray.Dataset): A given xarray dataset object;

    Returns:
      A 2D array where 1, 2 and 3 represent water, non-vegetated and vegetated pixels, respectively.
  """
  #==========================================================================================================
  # Create a land-cover map that includes 3-classes (water, non-vegetated land and vegetated land)
  #==========================================================================================================
  blu = xrDS['blue']
  grn = xrDS['green']
  red = xrDS['red']
  nir = xrDS['nir08']
  sw1 = xrDS['swir16']
  sw2 = xrDS['swir22']
  scl = xrDS['scl']

  mRed = red.clip(min=2.0)
  mGrn = grn.clip(min=2.0)
  mNir = nir.clip(min=2.0)

  #==========================================================================================================
  # Mark out potential land observations 
  # (Most land pixels are darker in blue, have positive NDVI values, and relative high SR in SWIR bands)
  #========================================================================================================== 
  mNDVI      = (nir - mRed)/(nir + mRed)           # Modified Normalized Difference Vegetation Index (mNDVI) for vegetation detection
  NDNVI      = (sw1 - mNir)/(sw1 + mNir)           # Normalized Difference Non-Vegetation Index (NDNVI) for non-vegetated land detection
  SW2BR      = sw2/blu                             # ShortWave Infrared 2 to Blue Ratio (SW2BR)
  minSW      = np.minimum(sw1, sw2)  
  maxSW      = np.maximum(sw1, sw2)

  nVeg_land  = (mNDVI > 0.05) & ((NDNVI > 0.05) | (SW2BR > 1.0) | (sw2 > 10.0))  # non-vegetated pixels
  other_land = (blu   < 10.0) & (((mNDVI > 0.1) & (SW2BR > 1.0)) | (mNDVI > 0.3))  # other land pixels, including vegetated and shadowed pixels 

  land_cond  = (minSW > 3.0) & (nVeg_land | other_land)  # Mark out potential land observations

  #==========================================================================================================
  # Mark out (potential) water observations
  # Although snow/ice pixels can be easily detected (bright in visible bands and very dark in shortwave 
  # infrared), they cannot be reliably classified as water because of their temporal dynamics. So must be 
  # considerred with the number of land observations.
  #========================================================================================================== 
  NDWI         = (mGrn - nir) / (mGrn + nir)
  mNDWI        = (mGrn - sw1) / (mGrn + sw1)
  NSW1_ceiling = lambda nT, sT: ((nir <= nT) & (sw1 <= sT))

  invalid_pix = (grn <= 0.01) & NSW1_ceiling(0.01, 0.01)
  has_nan     = grn.isnull() | nir.isnull() | sw1.isnull()
  NDWI        = xr.where(invalid_pix | has_nan, -1.0, NDWI)
  mNDWI       = xr.where(invalid_pix | has_nan, -1.0, mNDWI)

  water_basic = (NDWI > 0.05)
  water       = (grn < 20.0)  & NSW1_ceiling(6.0, 5.0)
  snow_ice    = (grn >= 20.0) & (mNDWI >= 0.5) & NSW1_ceiling(200.0, 5.0)
  
  water_cond  = water_basic & (mNDWI > 0.1) & (water | snow_ice)
  pure_water  = water_basic & (sw1 <= 2.0) & ((nir <= 3.0) | ((mNDWI > 0.2) & (nir <= 6.0))) \
                | ((maxSW < 3.0) & ((scl == 6) | (scl == 7)))

  #==========================================================================================================
  # Obtain the maximum land/water marks and median blue-band reflectance across all time steps
  #========================================================================================================== 
  all_stats = xr.Dataset({
    'land_count'  : land_cond.sum (dim='time', skipna=True),  
    'wate_count'  : water_cond.sum(dim='time', skipna=True),
    'pWate_count' : pure_water.sum(dim='time', skipna=True),
  })  

  LandCount  = all_stats['land_count']
  WateCount  = all_stats['wate_count']
  pWateCount = all_stats['pWate_count']

  #==========================================================================================================
  # Create a 2-class land-cover map (1=water, 10=non-vegetated)
  #==========================================================================================================
  is_water = (pWateCount > 1) | (WateCount > LandCount)

  #Create an array with the same shape as pWateCount and values fiiled with eoIM.LC_nVeg
  LC_map   = xr.full_like(pWateCount, eoIM.LC_nVeg,   dtype='uint8')   
  LC_map   = xr.where(is_water,       eoIM.LC_water,  LC_map)

  return LC_map.astype('uint8')





#############################################################################################################
# Description: This function returns a 4-class land cover map with 1=water, 2-vegetated, 3=yellow 
#              non-vegetated and 4 = vegetated, respectively. This classification relys on water and land 
#              flagging and temporal reduction of the flags.
#  
# Revision history:  2026-July-27  Lixin Sun  Initial creation
#
#############################################################################################################
def get_3class_LC_map(xrDS, water_freq_map=None):
  """
    Args:
      xrDS(xarray.Dataset): A given xarray dataset object;
      water_freq_map(xarray.DataArray): A seasonal water map;

    Returns:
      A 2D array where 1, 2 and 3 represent water, non-vegetated and vegetated pixels, respectively.
  """
  #==========================================================================================================
  # Create a land-cover map that includes 3-classes (water, non-vegetated land and vegetated land)
  #==========================================================================================================
  blu = xrDS['blue']
  grn = xrDS['green']
  red = xrDS['red']
  nir = xrDS['nir08']
  sw1 = xrDS['swir16']
  sw2 = xrDS['swir22']
  scl = xrDS['scl']

  mRed = red.clip(min=2.0)
  mGrn = grn.clip(min=2.0)
  mNir = nir.clip(min=2.0)

  #==========================================================================================================
  # Mark out potential land observations 
  # (Most land pixels are darker in blue, have positive NDVI values, and relative high SR in SWIR bands)
  #========================================================================================================== 
  mNDVI      = (nir - mRed)/(nir + mRed)           # Modified Normalized Difference Vegetation Index (mNDVI) for vegetation detection
  NDNVI      = (sw1 - mNir)/(sw1 + mNir)           # Normalized Difference Non-Vegetation Index (NDNVI) for non-vegetated land detection
  SW2BR      = sw2/blu                             # ShortWave Infrared 2 to Blue Ratio (SW2BR)
  minSW      = np.minimum(sw1, sw2)  
  maxSW      = np.maximum(sw1, sw2)
  maxBR      = np.maximum(blu, red)

  model_blu     = sw2 * 0.25
  in_DDV_range  = (blu > (model_blu - 1.0)) & (blu < (model_blu + 3.0))
  sw1_top       = sw1 > (nir+1.0)
  nVeg_brown    = red > (grn+1.0)
  # Note that the following clear-veg rule should not be adjusted eventhough it could classify some 
  # non-vegetated pixels as vegetated ones, but it is helpful to exclude hazy observations from composite 
  clear_Veg  = (mNDVI > 0.30) & (blu < 10.0) & (grn > maxBR) & (in_DDV_range | (scl == 4))

  nVeg_land  = (mNDVI > 0.05) & ((NDNVI > 0.05) | (SW2BR > 1.0) | (sw2 > 10.0))  # non-vegetated pixels
  other_land = (blu   < 10.0) & (((mNDVI > 0.1) & (SW2BR > 1.0)) | (mNDVI > 0.3))  # other land pixels, including vegetated and shadowed pixels 

  land_cond  = (minSW > 3.0) & (nVeg_land | other_land)  # Mark out potential land observations

  #==========================================================================================================
  # Mark out (potential) water observations
  # Although snow/ice pixels can be easily detected (bright in visible bands and very dark in shortwave 
  # infrared), they cannot be reliably classified as water because of their temporal dynamics. So must be 
  # considerred with the number of land observations.
  #========================================================================================================== 
  NDWI         = (mGrn - nir) / (mGrn + nir)
  mNDWI        = (mGrn - sw1) / (mGrn + sw1)
  NSW1_ceiling = lambda nT, sT: ((nir <= nT) & (sw1 <= sT))

  invalid_pix = (grn <= 0.01) & NSW1_ceiling(0.01, 0.01)
  has_nan     = grn.isnull() | nir.isnull() | sw1.isnull()
  NDWI        = xr.where(invalid_pix | has_nan, -1.0, NDWI)
  mNDWI       = xr.where(invalid_pix | has_nan, -1.0, mNDWI)

  water_basic = ((NDWI > 0.01) | (mNDWI > 0.05)) 
  water       = (grn < 20.0)  & NSW1_ceiling(6.0, 5.0)
  snow_ice    = (grn >= 20.0) & (mNDWI >= 0.5) & NSW1_ceiling(200.0, 5.0)
  
  water_cond  = water_basic # & (water | snow_ice)
  pure_water  = water_basic & ((nir <= 3.0) | (maxSW <= 3.0)) # | ((mNDWI > 0.2) & (nir <= 6.0)))

  #==========================================================================================================
  # Obtain the maximum land/water marks and median blue-band reflectance across all time steps
  #========================================================================================================== 
  all_stats = xr.Dataset({
    'sw1Top_count': sw1_top.sum(dim='time', skipna=True),
    'brown_count' : nVeg_brown.sum(dim='time', skipna=True),
    'land_count'  : land_cond.sum (dim='time', skipna=True),  
    'WB_count'    : water_basic.sum(dim='time', skipna=True),
    'wate_count'  : water_cond.sum(dim='time', skipna=True),
    'pWate_count' : pure_water.sum(dim='time', skipna=True),
    'cVeg_count'  : clear_Veg.sum (dim='time', skipna=True),
  })  

  Sw1TopCount = all_stats['sw1Top_count']
  BrownCount = all_stats['brown_count']
  LandCount  = all_stats['land_count']
  WBCount    = all_stats['WB_count']
  WateCount  = all_stats['wate_count']
  pWateCount = all_stats['pWate_count']
  cVegCount  = all_stats['cVeg_count']

  #==========================================================================================================
  # Create a 3-class land-cover map (1=water, 2=non-vegetated, 3=vegetated)
  #==========================================================================================================
  if water_freq_map is not None:
    is_water = ((((pWateCount >= 1) | (WateCount >= 1)) & (water_freq_map > 1)) | (water_freq_map >= 75))

  else:
    is_water = (pWateCount > 1) | (WateCount > LandCount)

  is_veg       = ~is_water & (cVegCount >= 1)

  is_nonVeg    = ~is_water & ~is_veg
  is_SW1Top    = is_nonVeg & (Sw1TopCount >= 1)
  is_SW1Top_B  = is_SW1Top & (BrownCount >= 1)
  is_nSW1Top_B = is_nonVeg & ~is_SW1Top & (BrownCount >= 1)

  LC_map = xr.full_like(pWateCount, eoIM.LC_nVeg,   dtype='uint8')   #Create an array with the same shape as pWateCount and values fiiled with eoIM.LC_land
  LC_map = xr.where(is_water,       eoIM.LC_water,         LC_map)
  LC_map = xr.where(is_veg,         eoIM.LC_veg,           LC_map)

  LC_map = xr.where(is_SW1Top,      eoIM.LC_nVeg_ST_nB,    LC_map)   # non-veg and at least one observation is SWIR1 > NIR
  LC_map = xr.where(is_SW1Top_B,    eoIM.LC_nVeg_ST_B,     LC_map)   # non-veg and SWIR1 > NIR, and follow DDV relationship
  LC_map = xr.where(is_nSW1Top_B,   eoIM.LC_nVeg_nST_B,    LC_map)

  return LC_map.astype('uint8')




###################################################################################################
# Description: This function applies conditional temporal masking to observations based on the 
#              number of negative veg_hot values per pixel timeline.
#
# Revision history:  2026-May-19  Lixin Sun  Initial creation
#
###################################################################################################
def get_clear_mask(veg_hot):
  """    
    Args:
      xrDS (xr.Dataset): The input temporal image stack.
      veg_hot (xr.DataArray): The masked veg_hot array with shape (time, y, x).
        
    Returns:
      xr.Dataset: A clear-sky pixel mask.
  """
  #================================================================================================
  # Single pass — compute all needed stats together
  #================================================================================================
  valid_count = veg_hot.notnull().sum(dim='time')
  neg_count   = (veg_hot <= 0).sum(dim='time')
  no_neg_hot  = (valid_count > 0) & (neg_count == 0)   
  min_veg_hot = veg_hot.min(dim='time', skipna=True) 

  # Rule 1: If no negative values exist, keep only the lowest value (rank == 1)
  keep_rule1 = no_neg_hot & (veg_hot < (min_veg_hot + 0.1))

  # Keep all observations with negative HOT values  
  keep_rule2 = (neg_count > 0) & (veg_hot <= 0)

  #================================================================================================
  # Return cloud mask 
  #================================================================================================
  return keep_rule1 | keep_rule2





###################################################################################################
# Description: This function computes the maximum absolute difference between sorted adjacent 
#              valid NIR observations per pixel, and returns the two NIR values that create that 
#              maximum gap. Fully lazy — no Dask materialisation until .compute() is called by 
#              the caller.
#
# Revision history:  2026-May-19  Lixin Sun  Initial creation
#
###################################################################################################
def max_adjacent_gaps(xrDS):
  """
    Args:
      xrDS(xr.Dataset): Stack of temporal images with 'nir08' and 'date' variables.

    Returns:
      xr.Dataset with three variables, all shape (y, x):
        'max_diff'  — maximum gap between sorted adjacent valid NIR values;
        'nir_lower' — the lower  NIR value of the maximum gap pair;
        'nir_upper' — the upper NIR value of the maximum gap pair.
  """
  def _compute_block(block):
    nir   = block["nir08"].values          # (time, y, x) — safe inside map_blocks
    valid = block["date"].values > 0       # (time, y, x)

    #==============================================================================================
    # Replace invalid with NaN and sort along time axis — NaNs sort to the end
    #==============================================================================================
    nir_masked = np.where(valid, nir, np.nan)
    nir_sorted = np.sort(nir_masked, axis=0)

    #==============================================================================================
    # Diff between adjacent sorted values
    #==============================================================================================
    nir_diff = np.diff(nir_sorted, axis=0)               # (time-1, y, x)

    #==============================================================================================
    # Initialize outputs
    #==============================================================================================
    ny, nx = nir.shape[1:]

    max_diff  = np.full((ny, nx), np.nan, dtype=np.float32)
    nir_lower = np.full((ny, nx), np.nan, dtype=np.float32)
    nir_upper = np.full((ny, nx), np.nan, dtype=np.float32)

    #==============================================================================================
    # Identify pixels with enough valid observations
    #==============================================================================================
    valid_count = valid.sum(axis=0)
    sufficient  = valid_count >= 2

    has_valid_diff = ~np.all(np.isnan(nir_diff), axis=0)    
    process_mask   = sufficient & has_valid_diff
    
    #==============================================================================================
    # Process only pixels with sufficient observations
    #==============================================================================================
    if np.any(process_mask):
      # Find index positions safely using 0.0 as fill to keep shapes uniform
      clean_diff = np.where(np.isnan(nir_diff), -np.inf, nir_diff)
      max_idx    = np.argmax(clean_diff, axis=0) # (y, x)

      # Reshape max_idx to 3D (1, y, x) so it can index along the time axis
      idx_3d_lower = max_idx[np.newaxis, :, :]
      idx_3d_upper = (max_idx + 1)[np.newaxis, :, :]

      # Extract 2D slices across the entire chunk structure robustly
      lower_grid = np.take_along_axis(nir_sorted, idx_3d_lower, axis=0)[0]
      upper_grid = np.take_along_axis(nir_sorted, idx_3d_upper, axis=0)[0]

      # Apply our valid mask to filter out uncomputable pixels
      nir_lower = np.where(process_mask, lower_grid, np.nan)
      nir_upper = np.where(process_mask, upper_grid, np.nan)
      max_diff  = np.where(process_mask, np.maximum(upper_grid - lower_grid, 0.0), np.nan)

    #==============================================================================================
    # Extract 2D coordinate space explicitly from this isolated block
    # Using block.coords directly keeps the graph localized to the worker
    #==============================================================================================    
    output_coords = block.coords.to_dataset().isel(time=0, drop=True).coords

    return xr.Dataset({
        'max_diff':  xr.DataArray(max_diff.astype(np.float32),  dims=['y', 'x'], coords=output_coords),
        'nir_lower': xr.DataArray(nir_lower.astype(np.float32), dims=['y', 'x'], coords=output_coords),
        'nir_upper': xr.DataArray(nir_upper.astype(np.float32), dims=['y', 'x'], coords=output_coords),
    })
  
  #==========================================================================================================
  # Creating an isolated template from a shallow copy avoids graph pollution and fill it with 'NaN'
  #==========================================================================================================
  spatial_base  = xrDS['nir08'].isel(time=0, drop=True)
  output_coords = spatial_base.coords
    
  dask_placeholder = da.full(
      shape      = spatial_base.shape,
      fill_value = np.nan,
      chunks     = spatial_base.chunks,
      dtype      = np.float32
  )

  template = xr.Dataset(
      data_vars={
          'max_diff' : xr.DataArray(dask_placeholder, dims=['y', 'x'], coords=output_coords),
          'nir_lower': xr.DataArray(dask_placeholder, dims=['y', 'x'], coords=output_coords),
          'nir_upper': xr.DataArray(dask_placeholder, dims=['y', 'x'], coords=output_coords),
      }
  )

  # Isolate variables strictly within the gap detector boundary to avoid circular tracking loops
  gaps_input = xrDS[['nir08', 'date']]
  return gaps_input.map_blocks(_compute_block, template=template)








#############################################################################################################
# Description: This function applys default masking to the images stored in a given XArray dataset.
#
# Revision history:  2024-May-28  Lixin Sun  Initial creation
#
# SCL Class Table
# value     Description
#   1       Saturated or defective
#   2       Dark area pixels
#   3       Cloud Shadow
#   4       Vegetation
#   5       Bare soils
#   6       Water
#   7       Clouds low probability
#   8       Clouds medium probability
#   9       Clouds high probability
#   10      Cirrus
#   11      Snow/Ice
#############################################################################################################
def default_masking(xrDS, SsrData, MaskType = 'DEFAULT'):
  ''' 
    Args:        
      xrDS(xrDataset): A given xarray dataset object to which default mask will be applied  
      SsrData(Dictionary): A Dictionary containing metadata associated with a sensor and data unit.
      MaskType(str): The type of mask to apply.

    return:
      masked_xrDS(xrDataset): The masked xarray dataset.
  '''
  #================================================================================================
  # Conduct initial masking using available data layers, such as 'SCL' for Sentinel-2 data and
  # 'Fmask' for HLS data
  #================================================================================================
  ssr_code  = SsrData['SSR_CODE']
  mask_type = MaskType.upper()

  if ssr_code > eoIM.MAX_LS_CODE and ssr_code < eoIM.MAX_S2_CODE:  # For Sentinel-2 data from AWS STAC catalog
    blu       = xrDS['blue']    
    nir       = xrDS['nir08']
    scl       = xrDS['scl']
    model_blu = xrDS['swir22']*0.25
    
    if any(kw in mask_type for kw in ('SCL', 'DEFAULT')):
      # The pixels with SCL = 0 must be masked out
      DDV_matched = (blu > model_blu-1.0) & (blu < model_blu+3.0) & (nir > 10.0)
      masked_xrDS = xrDS.where(((scl > 3) & (scl <= 7)) | (scl == 2) | (scl == 11), xrDS.where(DDV_matched, drop=False)) 
      #masked_xrDS = xrDS.where((scl > 0) & (scl != 3), drop=False) 

    else:
      print('\n################################################################################################')
      print('#NO masking will be applied to the given Sentinel-2 image')
      print('################################################################################################')
      masked_xrDS = xrDS.where(scl > 1, drop=False) 

  elif ssr_code in [eoIM.HLSS30_sensor, eoIM.HLSL30_sensor, eoIM.HLS_sensor]:
    mask = xrDS['Fmask'].astype(np.uint8) & 0b00001110     #Seems there is no need to mask out aerosols
    masked_xrDS = xrDS.where(mask == 0, drop=False)
  
  else:    
    masked_xrDS = xrDS.where(xrDS['blue'].notnull())  # forces dataset-wide chunk alignment via .where()

  return masked_xrDS






#############################################################################################################
# Description: This function returns a cloud masking map generated using OmniCloudMask (OCM) algorithm.
#
# Revision history:  2026-July-20  Lixin Sun  Initial creation
#
#############################################################################################################
# def get_OCM_map(xrDS, **kwargs) -> xr.DataArray:
#   """
#     Args:
#       xrDS(xr.Dataset): An xarray dataset containing all necessary bands, with dimensions (time, y, x).                        

#     Returns:
#       An xarray.DataArray of cloud probabilities with dimensions (time, y, x).
#   """
#   # Select required bands for cloud masking from xrDS and convert to a 3D array with 
#   # a new "band" dimension
#   used_np_array = xrDS[['red', 'green', 'nir08']].to_array(dim="band")  # dims: (band, y, x)

#   # Make sure it's real, in-memory, float32 numpy (not dask, not int16)
#   scene = used_np_array.astype("float32").values  # shape (3, H, W)

#   # Run the model
#   mask = predict_from_array(scene, **kwargs)  # -> (1, H, W) or (4, H, W) if export_confidence

#   # Wrap result back into xarray so you keep coords/CRS alignment
#   mask_da = xr.DataArray(
#       mask[0],  # drop the leading channel dim for class predictions
#       dims  =("y", "x"),
#       coords={"y": xrDS.y, "x": xrDS.x},
#       name  ="cloud_mask",
#   )

#   if "spatial_ref" in xrDS.coords:
#     mask_da = mask_da.assign_coords(spatial_ref=xrDS.spatial_ref)
    
#   return mask_da





#############################################################################################################
# Description: This function computes cloud probabilities for a given xarray.Dataset using the s2cloudless
#              algorithm. It is optimized for datasets where bands are variables and time is unchunked,
#              allowing for efficient processing of small spatial chunks with proper padding.
#              Expected chunking: ds = ds.chunk({"time": -1, "y": 256, "x": 256})
#
# Revision history:  2026-May-29  Lixin Sun  Initial creation
#
#############################################################################################################
def get_s2cloudless_masks(xrDS, unit = 2, ValueRange=100, threshold=0.4):
  """
    Args:
      xrDS(xr.Dataset): An xarray dataset containing the necessary bands as variables, with dimensions (time, y, x).
                         Expected bands: coastal, blue, red, rededge1, nir, nir08, swir16, swir22, and optionally water_vapour or nir09.
      unit(int): The unit of the input data.
      ValueRange(float): The range of values in xrDS.
      threshold(float): The cloud probability threshold for s2cloudless.

    Returns:
      An xarray.DataArray of cloud probabilities with dimensions (time, y, x).
  """
  #==========================================================================================================
  # Pull variables directly from the given xarray Dataset if they exist, otherwise raise an error. Meahwhile, 
  # apply rescaling if the values are in a 0-100 range instead of 0-1.
  #==========================================================================================================
  required_bands = ["coastal", "blue", "red", "rededge1", "nir", "nir08", "nir09", "swir16", "swir22"]
  required_bands = required_bands + ['cirrus'] if unit == 1 else required_bands

  missing = [b for b in required_bands if b not in xrDS]
  if missing:
    raise ValueError(f"Missing bands in given xarray dataset: {missing}")      
  
  rescalor    = 0.01 if ValueRange > 99.0 else 1.0
  band_arrays = {b: xrDS[b]*rescalor for b in required_bands}
  
  #==========================================================================================================
  # Create a dummy band of zeros (or any constant) to fill the gap.    
  #==========================================================================================================
  if unit == 2:
    b10_fake = xr.full_like(xrDS["coastal"], 0.001, dtype=np.float32)
  
    # Match strict s2cloudless sequential ordering
    ordered_list = [
        band_arrays["coastal"], band_arrays["blue"], band_arrays["red"], 
        band_arrays["rededge1"], band_arrays["nir"], band_arrays["nir08"], 
        band_arrays["nir09"], b10_fake, band_arrays["swir16"], band_arrays["swir22"]
    ]
  
  else: 
    # Match strict s2cloudless sequential ordering
    ordered_list = [
        band_arrays["coastal"],  band_arrays["blue"],   band_arrays["red"], 
        band_arrays["rededge1"], band_arrays["nir"],    band_arrays["nir08"], 
        band_arrays["nir09"],    band_arrays["cirrus"], band_arrays["swir16"], band_arrays["swir22"]
    ]

  #========================================================================================================== 
  # Stack into a temporary DataArray for alignment
  #==========================================================================================================
  stacked = xr.concat(ordered_list, dim="model_bands")
  stacked = stacked.transpose("time", "y", "x", "model_bands")
  
  #==========================================================================================================
  # Extract the underlying Dask array
  #==========================================================================================================
  dask_stacked = stacked.data
  
  #==========================================================================================================
  # Define the internal execution loop for the raw Dask chunks
  #==========================================================================================================  
  def _predict_raw_chunk(chunk):
    # chunk shape: (t, y, x, b)
    detector = S2PixelCloudDetector(threshold=threshold, average_over=4, dilation_size=2)

    # API expects (N, y, x, bands) — time axis IS the batch axis
    probs = detector.get_cloud_probability_maps(chunk)  # shape: (t, y, x)

    return probs.astype(np.float32)
  
  #==========================================================================================================
  # Use dask.array.map_overlap directly since we are handling a combined matrix
  # Depth tracks: (time=0, y=4, x=4, model_bands=0)
  #==========================================================================================================
  predicted_dask = da.map_overlap(
      _predict_raw_chunk,
      dask_stacked,
      depth    = (0, 4, 4, 0),
      boundary = "reflect",
      drop_axis= -1,        # Drops the 'model_bands' axis in output
      dtype    = np.float32
  )
  
  #==========================================================================================================
  # Reconstruct back into a clean xarray.DataArray mapping to original coordinates
  #==========================================================================================================
  cloud_probs = xr.DataArray(
      predicted_dask,
      coords={"time": xrDS.time, "y": xrDS.y, "x": xrDS.x},
      dims  =["time", "y", "x"],
      name  ="cloud_probability"
  )
  
  return cloud_probs




#############################################################################################################
# Description: This function applies various pixel masks, including default masks, artifact mask, additional 
#              haze/cloud mask, and shadow mask.
#
# Revision history:  2026-May-24  Lixin Sun  Initial creation
#
#############################################################################################################
def apply_pixel_masks(xrDS, AllParams):
  """
    Args:        
      xrDS(xrDataset): A given xarray dataset object to which default mask will be applied  
      AllParams(Dictionary): A Dictionary containing all parameters for the mosaic processing.

    return:
      masked_xrDS(xrDataset): The masked xarray dataset object.
  """  
  #==========================================================================================================
  # Apply default masks, which could be S2cloudless, 'SCL' for Sentinel-2 data and 'Fmask' for HLS data
  #==========================================================================================================  
  SsrData   = AllParams['SsrData']
  Unit      = AllParams['unit']
  Sensor    = str(AllParams['sensor']).lower()
  mask_type = str(AllParams['mask_type']).upper()

  if any(kw in mask_type for kw in ('CS+', 'PLUS')) and 's2' in Sensor:  
    # For applying CloudScore Plus mask to Sentinel-2 data
    cloud_thresh = 0.4
    S2CLmasks    = get_s2cloudless_masks(xrDS, unit=Unit, ValueRange=100, threshold=cloud_thresh)    

    masked_xrDS  = xrDS.where(S2CLmasks < cloud_thresh, drop=False)
    #masked_xrDS  = default_masking(masked_xrDS, SsrData)
    eoIM.save_temporal_images(masked_xrDS, 'C:\\Work_Data\\s2cloudless\\June_03', ['nir08', eoIM.pix_date])

  else: 
    # Apply 'DEFAULT' or 'no_mask' or 'SCL' for Sentinel-2 data or 'Fmask' for HLS data    
    masked_xrDS = default_masking(xrDS, SsrData, mask_type)

  #================================================================================================
  # Mask out any pixel where blue, green, red, nir, swir1, or swir2 is negative or zero
  #================================================================================================  
  key_bands   = masked_xrDS[['blue', 'green', 'red', 'nir08', 'swir16', 'swir22']].to_array(dim='band')
  valid_range = ((key_bands > 0.01) & (key_bands <= 105.0)).all(dim='band')

  return masked_xrDS.where(valid_range, drop=False)






#############################################################################################################
# Description: This function applies pixel masks based on land-cover types. Any spectrum does match its 
#              land-cover type will be masked out.
#
# Revision history:  2026-Sep-02  Lixin Sun  Initial creation
#
#############################################################################################################
def apply_LC_masks(xrDS, LC_map):
  """
    Args:        
      xrDS(xrDataset): A given xarray dataset object to which default mask will be applied  
      LC_map(xrArray): A given 3-class land-cover map with water=1, non-vegetated=2 and vegetated=3; 

    return:
      masked_xrDS(xrDataset): The masked xarray dataset object.
  """  
  #==========================================================================================================
  # Create a land-cover map that includes 3-classes (water, non-vegetated land and vegetated land)
  #==========================================================================================================
  blu = xrDS['blue']
  grn = xrDS['green']
  red = xrDS['red']
  nir = xrDS['nir08']
  sw1 = xrDS['swir16']
  sw2 = xrDS['swir22']

  mRed = red.clip(min=2.0)
  mGrn = grn.clip(min=2.0)
  mNir = nir.clip(min=2.0)
  
  #==========================================================================================================
  # Mask out unqualified water observations
  #==========================================================================================================   
  NDWI         = (mGrn - nir) / (mGrn + nir)
  mNDWI        = (mGrn - sw1) / (mGrn + sw1)
  NSW_ceiling  = lambda nT, sw1T, sw2T: ((nir <= nT) & (sw1 <= sw1T) & (sw2 <= sw2T))

  water       = (grn < 20.0)  & NSW_ceiling(6.0, 5.0, 5.0)
  snow_ice    = (grn >= 20.0) & (mNDWI >= 0.5) & NSW_ceiling(200.0, 5.0, 5.0)
  water_cond  = (NDWI > 0.05) & (mNDWI > 0.1) & (water | snow_ice)

  #==========================================================================================================
  # Mask out unqualified vegetated observations 
  #========================================================================================================== 
  mNDVI     = (nir - mRed)/(nir + mRed)           # Modified Normalized Difference Vegetation Index (mNDVI) for vegetation detection  
  SW2BR     = sw2/blu                             # ShortWave Infrared 2 to Blue Ratio (SW2BR)
  model_blu = sw2 * 0.25  
  DDV_match = (blu > (model_blu - 1.0)) & (blu < (model_blu + 3.0))

  veg_cond  = (blu < 10.0) & (mNDVI > 0.3) & (nir > sw2) & ((grn > red) | DDV_match | (SW2BR > 1.05))

  #==========================================================================================================
  # Mask out unqualified non-vegetated observations 
  #==========================================================================================================
  #NDNVI      = (sw1 - mNir)/(sw1 + mNir)           # Normalized Difference Non-Vegetation Index (NDNVI) for non-vegetated land detection
  #minSW      = np.minimum(sw1, sw2)  
  max_BG     = np.maximum(blu, grn)

  dark_nVeg = (blu <= 20.0) & (red > max_BG) #& (minSW > max_BG)
  brgt_nVeg = (blu > 20.0)

  qualifies = ((LC_map == eoIM.LC_water) & water_cond) \
            | ((LC_map == eoIM.LC_veg)   & veg_cond)   \
            | (LC_map == eoIM.LC_nveg)

  return xrDS.where(qualifies, drop=False)
