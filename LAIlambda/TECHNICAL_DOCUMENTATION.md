# Sentinel-2 LAI Lambda Pipeline

## 1. Purpose and scope

This document describes the three-stage Sentinel-2 processing pipeline in
`LAILambda`:

1. **s2-watch** finds recently mirrored Sentinel-2 Level-2A products and sends
   their archive URLs to an SQS queue.
2. **s2-create-cogs** consumes those URLs, downloads and extracts each SAFE
   archive, and writes band COGs plus scene metadata to S3.
3. **AWSLambdaContainer** reads the scene COGs and metadata, runs SL2P, and
   uploads LAI, FAPAR, FCOVER, and ALBEDO rasters.

The folder contains Lambda source, container assets, and helper scripts. It
does not contain infrastructure-as-code for the schedules, queue, event
subscriptions, IAM roles, or Lambda configuration. Those AWS resources must
be provisioned and connected separately.

## 2. Architecture and data flow

```text
Mirrored SAFE archives in S3
          |
          | scheduled invocation; scans recent keys
          v
       s2-watch
          |
          | SQS message body: archive URL
          v
       SQS queue
          |
          | SQS event; one message body per record
          v
    s2-create-cogs
          |
          | downloads SAFE, reads metadata XML, converts JP2 to COG
          v
Input COGs and metadata in S3
          |
          | S3 ObjectCreated event for a scene object
          v
AWSLambdaContainer / lambda_handler
          |
          | SL2P processing
          v
LAI, FAPAR, FCOVER, ALBEDO GeoTIFFs in S3
```

### Source files by stage

| Stage | Entry point | Supporting files |
|---|---|---|
| Mirror watcher | [`s2-watch/lambda_function.py`](./s2-watch/lambda_function.py) | Uses the AWS SDK (`boto3`) and SQS/S3 APIs. |
| COG creation | [`s2-create-cogs/lambda_function.py`](./s2-create-cogs/lambda_function.py) | [`s2-create-cogs/eodms_s2_cogsMaker.py`](./s2-create-cogs/eodms_s2_cogsMaker.py) downloads archives, extracts metadata, creates COGs, and uploads outputs. |
| Vegetation-index processing | [`AWSLambdaContainer/awsLambdaBased/lambda_function.py`](./AWSLambdaContainer/awsLambdaBased/lambda_function.py) | [`vegIndices.py`](./AWSLambdaContainer/awsLambdaBased/vegIndices.py), [`lai_dask_tools.py`](./AWSLambdaContainer/awsLambdaBased/lai_dask_tools.py), [`SL2P_V1.py`](./AWSLambdaContainer/awsLambdaBased/SL2P_V1.py), and [`SL2P_NetsTools.py`](./AWSLambdaContainer/awsLambdaBased/SL2P_NetsTools.py). |

## 3. Stage 1 — s2-watch

### Invocation and selection

The watcher is intended to run periodically. On invocation it:

1. Reads `S2_PREFIX` and constructs UTC date prefixes for today and yesterday.
   Checking both days accommodates products that arrive after midnight.
2. Reads the source bucket from `DEFAULT_BUCKET`, unless test-event fields
   override it.
3. Lists up to 1,000 objects under each date prefix.
4. Keeps objects whose S3 `LastModified` timestamp is within the preceding
   minute.
5. Filters keys whose constructed archive URL contains `MSIL2A`.
6. Sends each matching URL as the body of an SQS message.

### Configuration

| Environment variable | Purpose |
|---|---|
| `QUEUE_URL` | Destination SQS queue URL. Read when the module initializes. |
| `S2_PREFIX` | Root prefix for the dated mirror paths. |
| `DEFAULT_BUCKET` | S3 bucket to scan. |

The handler also accepts `bucket_name`, `s3_folder_today`, and
`s3_folder_yesterday` fields in the invocation event, which can be useful for
testing a specific prefix.

### Operational behavior and limits

- The scan uses `MaxKeys=1000` and does not paginate. Objects beyond the first
  page are not examined during that invocation.
- The one-minute `LastModified` window assumes a schedule frequent enough to
  avoid gaps. There is no persistent checkpoint or deduplication store.
- The message URL uses the fixed host
  `sentinel-products-ca-mirror.s3.ca-central-1.amazonaws.com`, even when the
  scanned bucket is overridden. The bucket and URL host must therefore refer to
  the same source.
- The exception handler returns an object containing an `Error` field instead
  of re-raising. Lambda can treat that invocation as successful, so automatic
  retry behavior may not occur for these caught failures.

## 4. Stage 2 — s2-create-cogs

### Queue event handling

The Lambda expects an SQS event containing `Records`. For each record, it reads
`record["body"]` as the archive URL and calls
`make_cog_from_safeZip(...)`. It processes records sequentially. If processing
raises an exception, it prints the traceback and re-raises so the invocation
fails and the SQS/Lambda retry policy can apply.

The requested bands are `B03`, `B04`, `B05`, `B06`, `B07`, `B08`, `B8A`,
`B11`, `B12`, and `SCL`. The final vegetation-index stage uses all of these
except `B8A`.

### Archive and metadata processing

The COG maker:

1. Downloads the archive URL with `requests`.
2. Extracts the archive beneath `/tmp/input_images/sentinel_2_safe`.
3. Finds the `.SAFE` directory and reads Sentinel-2 XML metadata, including
   cloud percentage, CRS, sun/view angles, and reflectance quantification
   values.
4. Writes a JSON file with `product_name`, `cloud_percent`, `crs`,
   `sun_azimuth`, `sun_zenith`, `view_azimuth`, and `view_zenith`.
5. Locates the requested JP2 band files under `IMG_DATA` and converts them to
   deflate-compressed Cloud Optimized GeoTIFFs with overviews.
6. Removes its temporary input extraction and local metadata JSON in a
   `finally` block.

`B08` is read from the SAFE `R10m` directory; the other requested bands,
including `SCL`, are read from `R20m`.

The XML-derived scale and offset are returned by the metadata parser but are
not applied during the COG conversion. The final processing stage applies its
own reflectance scale and offset, as described below.

### S3 layout and configuration

The metadata JSON is uploaded using environment variables:

- `Input_BUCKET`
- `Input_PREFIX`

Its key is constructed as:

```text
<Input_PREFIX>/<grid>/<date>/<satellite>/metadata_<SAFE-name>.json
```

The COG uploads currently use a separate, hard-coded destination:

```text
s3://sentinel-2-ard/s2-ard-input/Input_COG_Images/<grid>/<date>/<satellite>/
```

Each COG key uses the source band filename with `_cog.tif` appended. The
`Input_BUCKET` and `Input_PREFIX` settings do not control the COG uploads.
Metadata and COGs must end up in the same scene folder for the final Lambda to
find them.

The grid, date, and satellite path components are extracted from fixed
positions in the SAFE product name. This assumes the archive names retain the
expected Sentinel-2 naming format.

### Operational behavior and limits

- The code downloads the entire archive into Lambda memory before extracting
  it and uses `/tmp` for extracted files and generated COGs. Configure timeout,
  memory, and ephemeral storage for the largest expected archive and scene.
- The cloud percentage is recorded but is not used to skip COG creation. A
  message is considered complete only after all requested outputs have been
  uploaded successfully.
- There is no explicit idempotency check before uploading metadata or COGs.
  SQS retries can therefore repeat work and overwrite objects at the same keys.

## 5. Stage 3 — AWSLambdaContainer

### Invocation and scene discovery

The container handler expects an S3 event with at least one record. It takes
the bucket and URL-decoded object key from the first record and treats the
object's parent key as the scene folder.

It lists objects under that folder and:

- Skips the scene if it cannot find both a `B12_20m_cog.tif` and an
  `SCL_20m_cog.tif`.
- Requires exactly one JSON metadata object.
- Loads required scene fields and resolves the band COGs by filename.
- Skips the scene if B08 cannot be found.
- Raises on ambiguous or missing required COGs and on a truncated one-page
  scene listing.

The handler uses one `list_objects_v2` response and does not paginate. A scene
folder must fit within that response.

### Metadata and required bands

The metadata JSON must contain:

```text
cloud_percent, crs, sun_azimuth, sun_zenith, view_azimuth, view_zenith
```

COGs must be discoverable for `B03`, `B04`, `B05`, `B06`, `B07`, `B08`, `B11`,
`B12`, and `SCL`. The `cogs` mapping in metadata is optional; when absent or
incomplete, files are searched by band code in their filenames. The COG maker
currently writes no such mapping, so filename discovery is the normal path.

### Raster processing

The Lambda builds the SL2P Sentinel-2 surface-reflectance model and estimates
four products: **LAI**, **FAPAR**, **FCOVER**, and **ALBEDO**.

Processing behavior in `vegIndices.py` and `lai_dask_tools.py`:

- B05 is the target grid. Other bands are reprojected to it when the CRS,
  dimensions, or coordinate arrays differ.
- Continuous reflectance bands use average resampling during alignment; SCL
  uses nearest-neighbor resampling.
- Reflectance is calculated as `raw * 0.0001 - 0.1`; non-positive raw values
  are masked.
- Scenes with `cloud_percent > 60` are skipped.
- Only SCL classes 4, 5, and 7 are treated as clear.
- Processing uses Dask/xarray chunks and calculates output in 1,024-row
  blocks. Pixels with any masked reflectance band are written as NoData.
- Estimates are clipped to each SL2P product's configured output range.

### Current output-key construction

Output GeoTIFFs are first written under the container's local
`/tmp/Results/EODMS_S2_S3/PerScene` directory. They are then uploaded to the
hard-coded `sentinel-2-ard` bucket under
`s2-ard-input/ProcessedProducts/LeafAreaIndex/`.

The code takes the **last three components** of the input scene folder and
uses them as `{grid_str}/{date_str}/{satellite_str}` in the output key. The
COG maker creates scene folders in the form:

```text
.../<grid>/<date>/<satellite>/
```

With that layout, the output key and filename are:

```text
s3://sentinel-2-ard/s2-ard-input/ProcessedProducts/LeafAreaIndex/<grid>/<date>/<satellite>/<PRODUCT>_<SAFE-name>.tif
```

The output filename is derived from `metadata_<SAFE-name>.json` by replacing
`metadata` with the product type and `.json` with `.tif`.

The path parser validates that the scene prefix has at least three components
and uses its last three components, so the grid, date, and satellite are
preserved even if the prefix has additional leading folders. The current
destination uses `ProcessedProducts/LeafAreaIndex`; if the required output
location is instead `<grid>/<date>/<satellite>/LAI_results/`, change that
destination prefix accordingly.

The S3 event must be configured so the handler runs after all scene inputs are
present. If every COG creation triggers the Lambda, early invocations may skip
the scene before B12/SCL or the metadata JSON has arrived. Exclude the
`ProcessedProducts/LeafAreaIndex/` output prefix from the trigger to avoid
recursive invocations.

## 6. Container and deployment assets

The container assets are under
[`AWSLambdaContainer/awsLambdaBased`](./AWSLambdaContainer/awsLambdaBased/):

- `Dockerfile.awsLambdaPyCopy` uses the local base image
  `localhost/vegcontainerbase:latest`, copies the Python files and
  `sl2p_nets/` into `/var/task/`, and sets the Lambda handler command.
  Dependencies and any required runtime libraries must be present in the base
  image.
- `Dockerfile.awsLambda` starts from the AWS Lambda Python 3.12 base image and
  installs `requirements.txt`, but the handler/module copy instructions are
  commented out. In its current form it does not package the application code
  or SL2P model assets.
- `requirements.txt` lists Python geospatial, array, and AWS libraries for the
  direct image recipe.
- `podmanRestart.sh` builds and starts a local container on port 9090.
- `push_vegIndices_to_ecr.sh` tags and pushes a local image to the configured
  ECR repository in `ca-central-1`. The account, repository, and image tags in
  this script are hard-coded and should be checked before use.
- `manualRun_lambda.py` is a standalone S3-prefix processing script, not a
  Lambda handler. It contains a configured bucket and prefix that should be
  reviewed before use.
- `SampleResults/ReadMe.txt` is a note about manual-run verification results.

## 7. AWS integration and permissions

The following integrations are required; their configuration is not defined
in this folder:

1. A periodic trigger invokes `s2-watch`.
2. The SQS queue invokes `s2-create-cogs`.
3. An S3 object-created notification invokes the container Lambda for
   completed scene input objects, while excluding generated outputs.

At minimum, the execution roles need permissions corresponding to the
operations performed by each stage:

| Stage | AWS access used |
|---|---|
| s2-watch | List source objects in S3; send messages to the configured SQS queue. |
| s2-create-cogs | Upload metadata to `Input_BUCKET`; upload COGs to the hard-coded COG bucket. |
| AWSLambdaContainer | List and read scene objects/metadata/COGs; upload product rasters to `sentinel-2-ard`. |

The queue's visibility timeout should exceed the COG Lambda's maximum
processing duration. Configure a dead-letter/retry policy and appropriate
Lambda timeout, memory, and temporary storage for the expected workload.

## 8. Failure handling and operational checks

- **Watcher:** caught exceptions are returned as data rather than raised.
  Check CloudWatch logs and consider whether the configured schedule and
  retries provide the desired recovery behavior.
- **COG Lambda:** exceptions are re-raised. Inspect the SQS redrive policy and
  dead-letter queue for repeated failures.
- **Product Lambda:** missing B12/SCL or B08 causes a normal skip; metadata
  count, missing fields, ambiguous band matches, CRS mismatches, and raster
  processing failures raise errors.
- **Partial scene readiness:** invoke product generation only after all COGs
  and metadata are present.
- **S3 path consistency:** verify that `Input_BUCKET`/`Input_PREFIX`, the
  hard-coded COG destination, the final Lambda's trigger bucket, and the
  final-product output path agree.
- **Duplicate processing:** the pipeline has no shared processed-scene ledger.
  Duplicate schedule windows, queue retries, or multiple S3 notifications can
  repeat processing.

## 9. Related documentation

The container-specific README is
[`AWSLambdaContainer/README.md`](./AWSLambdaContainer/README.md). It documents
the handler's S3 inputs and the container assets in more detail.
