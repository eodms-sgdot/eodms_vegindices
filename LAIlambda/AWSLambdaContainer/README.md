# AWS Lambda container for Sentinel-2 vegetation indices

This folder contains a Lambda handler and the scene-processing code used to
produce Sentinel-2 vegetation-index rasters from COGs stored in S3.

For the complete three-stage `LAILambda` pipeline, see
[`../TECHNICAL_DOCUMENTATION.md`](../TECHNICAL_DOCUMENTATION.md).

## Contents

The implementation is in [`awsLambdaBased`](./awsLambdaBased/):

- `lambda_function.py` — Lambda entry point. It reads the S3 object event,
  identifies the scene folder, validates its contents, and starts processing.
- `vegIndices.py` — loads scene metadata, discovers band COGs, runs scene
  processing, writes GeoTIFFs, and uploads the results.
- `lai_dask_tools.py` — opens the COGs as an aligned xarray dataset.
- `manualRun_lambda.py` — standalone script for processing the configured S3
  prefix without a Lambda event.
- `Dockerfile.awsLambda` — recipe based on the AWS Lambda Python 3.12 base
  image.
- `Dockerfile.awsLambdaPyCopy` — recipe based on the prebuilt local image
  `localhost/vegcontainerbase:latest`.

## Scene input in S3

Configure an S3 `ObjectCreated` notification for one designated object per
completed scene. The event's object key is used to determine the folder; the
object itself does not have to be a particular band. If every object creation
in a scene is configured to invoke the function, the whole scene will be
processed repeatedly. Exclude the `ProcessedProducts/LeafAreaIndex/` output
prefix from the notification.

The handler expects the scene folder to be complete when it is invoked. Each
scene folder is expected to contain:

- Exactly one metadata JSON file, named `metadata_<SAFE-name>.json` (or
  `metadata.json`).
- COGs for Sentinel-2 bands `B03`, `B04`, `B05`, `B06`, `B07`, `B08`, `B11`,
  `B12`, and `SCL`. Their filenames must identify the corresponding band.
- `B12_20m_cog.tif` and `SCL_20m_cog.tif` files, which the handler uses as
  initial checks before processing.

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
accepted by Rasterio. COGs are discovered from filenames under the scene
folder; each required band must resolve to one COG. B08 discovery prefers a
10 m COG when multiple B08 matches exist.

## Processing and outputs

The function runs SL2P for four products: LAI, FAPAR, FCOVER, and ALBEDO.
Scenes with cloud cover above 60% are skipped. The SCL mask retains classes
4, 5, and 7. Bands are aligned to the B05 grid before processing.

The COG maker currently places a scene under
`s2-ard-input/Input_COG_Images/<grid>/<date>/<satellite>/`. The product handler
uses the last three components of that scene path to preserve the grid, date,
and satellite. Its current destination is:

```text
s3://sentinel-2-ard/s2-ard-input/ProcessedProducts/LeafAreaIndex/<grid>/<date>/<satellite>/
```

Each file uses the metadata filename, replacing the leading `metadata` with
`LAI`, `FAPAR`, `FCOVER`, or `ALBEDO` and `.json` with `.tif`. For example,
`metadata_<SAFE-name>.json` produces `<PRODUCT>_<SAFE-name>.tif`.
If the desired output subfolder is
`<grid>/<date>/<satellite>/LAI_results/`, update the existing
`ProcessedProducts/LeafAreaIndex` destination prefix accordingly. The output
bucket is currently hard-coded as `sentinel-2-ard` in `vegIndices.py`.

The handler skips a scene if B12 or SCL is absent, or if the B08 COG cannot be
found. It raises an error if the scene listing spans multiple S3 listing pages,
if the metadata JSON count is not exactly one, or if a required band cannot be
resolved uniquely.

## Container image notes

These Dockerfiles currently rely on files and assets outside this folder:

- `Dockerfile.awsLambda` expects `requirements.txt` in the Docker build
  context, but its copies of the handler and related Python modules are
  commented out. It also does not add the SL2P modules or model data.
- `Dockerfile.awsLambdaPyCopy` expects the local
  `localhost/vegcontainerbase:latest` image to provide its runtime
  dependencies and any SL2P modules not copied from this directory. It copies
  the Python files and the `sl2p_nets/` model data into `/var/task/`.

The handler imports `SL2P_NetsTools` and `SL2P_V1`, and processing expects the
SL2P network files in `sl2p_nets`. Ensure the SL2P modules and required
Python/geospatial dependencies are present in the final image (for the
`awsLambdaPyCopy` recipe, they must be provided by the base image). The Lambda
execution role also needs permission to list and read the input objects and
write the output objects in S3.

## Manual run

`awsLambdaBased/manualRun_lambda.py` is a script rather than a Lambda handler.
Before running it, configure the `bucket` and `prefix` values near the top of
the file, and provide AWS credentials with the S3 permissions described above.
It scans that prefix for scene folders and runs the same processing pipeline.
