# Sentinel-2 Leaf Area Index Product Generation

## 1. Purpose and scope

This document describes how the `AWSLambdaContainer` code in this repository
generates Sentinel-2 Leaf Area Index (LAI) products from scene inputs already
stored in S3. It covers the input contract, LAI processing, output layout, and
deployment requirements.

The upstream processes that discover Sentinel-2 products and prepare scene
COGs and metadata are outside this repository and are not documented here.
The product Lambda assumes those inputs are complete before it is invoked.

The handler currently calculates additional SL2P outputs in the same run;
their product-specific details are outside this document's scope.

## 2. LAI product flow

```text
Completed Sentinel-2 scene in S3
  - band COGs
  - scene metadata JSON
          |
          | S3 ObjectCreated event for a scene object
          v
AWSLambdaContainer / lambda_handler
          |
          | align inputs, mask invalid pixels, run SL2P for LAI
          v
LAI GeoTIFF in S3
```

The implementation is under
[`AWSLambdaContainer/awsLambdaBased`](./AWSLambdaContainer/awsLambdaBased/):

- `lambda_function.py` receives the S3 event, identifies the scene folder,
  validates the scene inputs, and starts processing.
- `vegIndices.py` loads metadata and COGs, runs scene processing, writes
  GeoTIFF outputs, and uploads them.
- `lai_dask_tools.py` opens and aligns the input COGs.
- `SL2P_V1.py`, `SL2P_NetsTools.py`, and `sl2p_nets/` provide the SL2P model
  implementation and network data.

## 3. Scene input requirements

Configure an S3 `ObjectCreated` notification to invoke the Lambda for one
designated object after the scene is complete. The event's object key is used
to determine the scene folder; it does not have to identify a particular band.
If every object creation invokes the function, the scene may be processed
repeatedly. Exclude the output prefix
`s2-ard-input/ProcessedProducts/LeafAreaIndex/` from the notification.

The scene folder must contain exactly one metadata JSON file and COGs for
Sentinel-2 bands `B03`, `B04`, `B05`, `B06`, `B07`, `B08`, `B11`, `B12`, and
`SCL`. Filenames must identify their corresponding band. The handler initially
checks for files ending in `B12_20m_cog.tif` and `SCL_20m_cog.tif`; if either is
absent, it skips the scene. It also skips the scene if no B08 COG is found. If
multiple B08 COGs match, discovery prefers a 10 m COG when available.

The metadata JSON must be an object containing:

```json
{
  "scene_id": "S2B_MSIL2A_20260924T155909_T18TVR",
  "cloud_percent": 12.5,
  "crs": "EPSG:32618",
  "sun_azimuth": 150.0,
  "sun_zenith": 35.0,
  "view_azimuth": 145.0,
  "view_zenith": 4.0
}
```

`scene_id` is optional. `crs` may be an EPSG code or another CRS definition
accepted by Rasterio. The `cogs` metadata mapping is optional; when present it
maps source band codes to S3 keys or filenames. Otherwise, COGs are discovered
by band code in their filenames under the scene folder. Each required band
must resolve to one COG.

The handler reads the first record in the S3 event and lists the scene folder
with one `list_objects_v2` request. It raises an error if that listing is
truncated, if the metadata JSON count is not exactly one, or if a required
metadata field or band cannot be resolved.

## 4. LAI processing

The Lambda builds the SL2P Sentinel-2 surface-reflectance model and requests
the LAI vegetation parameter. It uses `B05` as the target grid. Other bands
are aligned to that grid when their CRS, dimensions, or coordinates differ.
Continuous reflectance bands use average resampling during alignment; the SCL
classification band uses nearest-neighbor resampling.

Processing behavior:

- Scenes with `cloud_percent` greater than 60 are skipped.
- Reflectance is calculated as `raw * 0.0001 - 0.1`; non-positive raw values
  are masked.
- Only SCL classes 4, 5, and 7 are retained as clear pixels.
- The view and sun angles in the metadata are supplied to SL2P.
- Dask/xarray processing uses 1,024-row blocks. Pixels with any masked
  reflectance band are written as NoData.
- LAI estimates are clipped to the output range configured for LAI in
  `SL2P_V1.py`.

## 5. LAI output

The handler writes the local GeoTIFF under
`/tmp/Results/EODMS_S2_S3/PerScene` and uploads it to the hard-coded
`sentinel-2-ard` bucket:

```text
s3://sentinel-2-ard/s2-ard-input/ProcessedProducts/LeafAreaIndex/<grid>/<date>/<satellite>/LAI_<SAFE-name>.tif
```

The filename is derived from the metadata filename by replacing its leading
`metadata` with `LAI` and its `.json` extension with `.tif`. For example,
`metadata_<SAFE-name>.json` produces `LAI_<SAFE-name>.tif`.

The `<grid>`, `<date>`, and `<satellite>` output path components are taken from
the last three components of the input scene folder. The scene folder must
therefore end in `<grid>/<date>/<satellite>/`, though it may have additional
leading components.

## 6. Container and deployment

The container assets are under
[`AWSLambdaContainer/awsLambdaBased`](./AWSLambdaContainer/awsLambdaBased/):

- `Dockerfile.awsLambda` uses the AWS Lambda Python 3.12 base image and
  installs `requirements.txt`, but its application-code copy instructions are
  commented out. In its current form, it does not package the handler or SL2P
  assets.
- `Dockerfile.awsLambdaPyCopy` uses the local
  `localhost/vegcontainerbase:latest` image, copies the Python files and
  `sl2p_nets/` into `/var/task/`, and sets the Lambda handler command. The base
  image must provide the runtime dependencies and any required SL2P modules
  not copied from this directory.
- `requirements.txt` lists dependencies for the direct image recipe.
- `podmanRestart.sh` builds and starts a local container on port 9090.
- `push_vegIndices_to_ecr.sh` tags and pushes a local image to an ECR
  repository. Its account, repository, and image tags are hard-coded; verify
  them before use.

The deployed image must include the handler, its Python modules, the SL2P
implementation, the `sl2p_nets/` model data, and the required Python and
geospatial libraries. The Lambda execution role needs permission to list and
read the input scene objects and write the output objects in S3.

## 7. Operational checks

- Invoke processing only after all required scene COGs and metadata are
  present. An event for an incomplete scene can cause a skip or an error.
- Verify that the input scene folder ends in the expected
  `<grid>/<date>/<satellite>` layout and that the configured event uses the
  correct bucket.
- Exclude `s2-ard-input/ProcessedProducts/LeafAreaIndex/` from the S3 event
  notification to prevent recursive invocations.
- Check CloudWatch logs for skip messages and processing failures. The
  handler skips scenes missing B12, SCL, or B08; malformed metadata, ambiguous
  band matches, truncated scene listings, CRS mismatches, and raster
  processing failures raise errors.
- Repeated S3 notifications can repeat processing; there is no processed-scene
  ledger.
