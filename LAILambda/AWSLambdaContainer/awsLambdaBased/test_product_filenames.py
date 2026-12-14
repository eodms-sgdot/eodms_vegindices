import importlib.util
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import MagicMock, patch


MODULE_DIR = Path(__file__).resolve().parent


def load_module(name, filename, dependencies):
    spec = importlib.util.spec_from_file_location(name, MODULE_DIR / filename)
    module = importlib.util.module_from_spec(spec)
    with patch.dict(sys.modules, dependencies), patch.object(sys, "path", sys.path.copy()):
        spec.loader.exec_module(module)
    return module


class ProductFilenameTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        names = (
            "boto3", "numpy", "rioxarray", "rasterio", "rasterio.crs",
            "rasterio.session", "xarray", "SL2P_NetsTools", "SL2P_V1",
            "lai_dask_tools",
        )
        cls.veg = load_module(
            "vegIndices_test", "vegIndices.py", {name: MagicMock() for name in names}
        )

    def test_product_names_preserve_full_metadata_basename(self):
        key = "input/metadata_S2A_MSIL2A_20261203T183741_T13VCC.SAFE.json"
        for product in ("LAI", "FAPAR", "FCOVER", "ALBEDO"):
            with self.subTest(product=product):
                self.assertEqual(
                    self.veg.product_filename(key, product),
                    f"{product}_S2A_MSIL2A_20261203T183741_T13VCC.SAFE.tif",
                )

    def test_bare_metadata_and_case_insensitive_extension(self):
        self.assertEqual(self.veg.product_filename("folder/metadata.JSON", "LAI"), "LAI.tif")

    def test_invalid_metadata_name_fails(self):
        for name in ("scene.json", "metadata_scene.txt", "metadataExtra.json"):
            with self.subTest(name=name), self.assertRaises(ValueError):
                self.veg.product_filename(name, "LAI")

    def test_processing_writes_and_uploads_metadata_based_names(self):
        veg = self.veg
        dataset = MagicMock()
        dataset["rededge1"].rio.crs = "source_crs"
        raw = dataset[veg.BANDS].to_dataarray.return_value.transpose.return_value
        raw.__gt__.return_value = MagicMock()
        reflectance = (raw.astype.return_value * veg.REFLECTANCE_SCALE + veg.REFLECTANCE_OFFSET).where.return_value
        reflectance.sizes = {"y": 0, "x": 1}
        output = veg.xr.DataArray.return_value.rio.write_crs.return_value
        s3 = MagicMock()
        with tempfile.TemporaryDirectory() as output_dir:
            with patch.object(veg, "OUTPUT_DIR", Path(output_dir)), \
                 patch.object(veg, "s3", s3), \
                 patch.object(veg, "get_scene_crs", return_value="crs"), \
                 patch.object(veg.CRS, "from_user_input", return_value="crs"), \
                 patch.object(veg.lai_dask_tools, "make_ds_from_cogs", return_value=dataset):
                veg.process_scene(
                    {"cloud_percent": 0, "view_zenith": 0, "sun_zenith": 0,
                     "sun_azimuth": 0, "view_azimuth": 0},
                    {}, None, {}, "input/grid/date/satellite",
                    "input/grid/date/satellite/metadata_scene.json",
                )

            self.assertEqual(
                [call.args[0].name for call in output.rio.to_raster.call_args_list],
                [f"{product}_scene.tif" for product in veg.PRODUCTS],
            )
            self.assertEqual(
                [call.args[2].rsplit("/", 1)[-1] for call in s3.upload_file.call_args_list],
                [f"{product}_scene.tif" for product in veg.PRODUCTS],
            )

    def test_lambda_passes_metadata_key_to_processing(self):
        key = "input/grid/date/satellite/metadata_scene.json"
        s3 = MagicMock()
        s3.list_objects_v2.return_value = {"Contents": [
            {"Key": key},
            {"Key": "input/grid/date/satellite/scene_B12_20m_cog.tif"},
            {"Key": "input/grid/date/satellite/scene_SCL_20m_cog.tif"},
        ]}
        boto3 = MagicMock()
        boto3.client.return_value = s3
        veg = MagicMock()
        nets_tools = MagicMock()
        nets_tools.makeModels.return_value = ("nets", None)
        handler = load_module("lambda_test", "lambda_function.py", {
            "boto3": boto3, "vegIndices": veg,
            "SL2P_NetsTools": nets_tools, "SL2P_V1": MagicMock(),
        })
        event = {"Records": [{"s3": {
            "bucket": {"name": "bucket"},
            "object": {"key": "input/grid/date/satellite/event"},
        }}]}

        handler.lambda_handler(event, None)

        self.assertEqual(veg.process_scene.call_args.args[-1], key)


if __name__ == "__main__":
    unittest.main()
