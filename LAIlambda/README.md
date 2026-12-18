# Sentinel-2 LAI Monthly Composites

This directory documents the two Lambda components that create monthly LAI
composites from the LAI GeoTIFFs produced by
[`AWSLambdaContainer`](./AWSLambdaContainer/). It covers queue population,
composite processing, and the S3 input/output layout.

## Workflow

```text
AWSLambdaContainer LAI GeoTIFFs in S3
          |
          | invoke lai_composite_queueCreator
          v
SQS messages: {"tile": "<tile>", "yymm": "YYYYMM"}
          |
          | SQS event invokes s2LAIcomposite
          v
Per-tile, per-month pixel-wise median LAI GeoTIFF in S3
```

The queue creator finds tile folders directly beneath its configured S3
prefix and sends one message for each folder that passes its tile-name check.
The composite Lambda handles each SQS record, selects the matching LAI files,
and writes one median composite for that tile and month.

## Queue creator

Source: [`lai_composite_queueCreator/lambda_function.py`](./lai_composite_queueCreator/lambda_function.py)

The Lambda paginates through `DEFAULT_BUCKET` using `INPUT_PREFIX` and the S3
delimiter `/`. It examines folders directly under that prefix. A folder name
is accepted when it is five characters long, starts with two digits, and ends
with three letters (for example, `07VDH`). For each accepted folder it sends
this JSON message to SQS:

```json
{
  "tile": "07VDH",
  "yymm": "202607"
}
```

Configure these environment variables:

| Variable | Purpose |
|---|---|
| `QUEUE_URL` | URL of the SQS queue that receives tile/month messages. |
| `INPUT_PREFIX` | S3 prefix whose immediate child folders are tile identifiers. |
| `DEFAULT_BUCKET` | Bucket containing the LAI products. |

The month is currently hard-coded as `202607` in `compositeTime`; it is not
read from the event or an environment variable. Update that value when
requesting a different month. Set `INPUT_PREFIX` to the product root and
ensure its immediate folders meet the five-character tile-name check.

The Lambda execution role needs permission to list objects in the input bucket
and send messages to the configured SQS queue.

## Composite worker

Sources:
[`s2LAIcomposite/lambda_function.py`](./s2LAIcomposite/lambda_function.py) and
[`s2LAIcomposite/makeMonthlyComposite.py`](./s2LAIcomposite/makeMonthlyComposite.py).

The handler expects an SQS event whose record bodies contain `tile` and
`yymm`, for example:

```json
{
  "Records": [
    {
      "body": "{\"tile\":\"07VDH\",\"yymm\":\"202607\"}"
    }
  ]
}
```

For each message, the worker searches the configured bucket beneath:

```text
s2-ard-input/ProcessedProducts/LeafAreaIndex/<tile>/
```

It selects GeoTIFF keys that:

- contain the requested `yymm` value (`YYYYMM`) in the key; and
- have a filename beginning with `LAI_`.

The worker expects the tile folder to be directly beneath the LAI product
prefix, as in `<tile>/<date>/<satellite>/LAI_<SAFE-name>.tif`. This matches the
output layout documented by
[`AWSLambdaContainer/TECHNICAL_DOCUMENTATION.md`](./AWSLambdaContainer/TECHNICAL_DOCUMENTATION.md)
when the first folder component is the accepted tile identifier.

For each selected LAI image, the worker reads rasters in 512-by-512 pixel
windows and calculates the pixel-wise median, ignoring masked and non-finite
values. All input rasters for a tile/month must have the same CRS, transform,
width, and height; a grid mismatch raises an error. Pixels with no valid
observations are written as `-9999`.

The output is a tiled, deflate-compressed, single-band Float32 GeoTIFF with
`-9999` as NoData:

```text
s3://sentinel-2-ard/s2-ard-input/ProcessedProducts/LeafAreaIndex/LAI_monthly_composites/<tile>/LAI_<tile>_<YYYYMM>_median.tif
```

The bucket and S3 prefixes are hard-coded in `makeMonthlyComposite.py`. The
worker's execution role needs permission to list and read the input rasters
and upload the composite to that bucket. Rasterio's `/vsis3/` access also
requires AWS credentials available to the Lambda runtime.

## Deployment and operational notes

- Configure the queue creator Lambda's environment variables and IAM role.
- Configure the SQS queue as an event source for the `s2LAIcomposite` Lambda.
  Set queue visibility timeout and Lambda timeout for the largest expected
  tile and number of monthly inputs.
- Include `boto3`, `rasterio`, and `numpy` in the worker runtime. Rasterio's
  GDAL build must support S3 access.
- Both the requested month in the queue creator and the worker's filename
  filter use `YYYYMM`; keep the format consistent.
- The worker currently uses `Window` in `makeMonthlyComposite.py`, but its
  `rasterio.windows.Window` import is commented out. As written, composite
  generation will fail with `NameError` when it starts iterating raster
  windows. Restore that import before deploying or running the worker.
- An empty monthly selection logs a message and returns without uploading an
  output. There is no processed-composite ledger, so repeated SQS messages can
  repeat the work and overwrite the same output key.
