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
