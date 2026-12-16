import numpy as np
import rasterio
from rasterio.transform import from_origin

from app.services.raster_processing import read_clipped_reflectance


def test_clipped_reflectance_applies_nodata_scale_and_offset(tmp_path) -> None:
    source_path = tmp_path / "red.tif"
    profile = {
        "driver": "GTiff",
        "height": 3,
        "width": 3,
        "count": 1,
        "dtype": "uint16",
        "crs": "EPSG:4326",
        "transform": from_origin(78.0, 20.0, 0.01, 0.01),
        "nodata": 0,
    }
    source = np.array([[1000, 2000, 3000], [1000, 0, 3000], [1000, 2000, 3000]], dtype=np.uint16)
    with rasterio.open(source_path, "w", **profile) as raster:
        raster.write(source, 1)

    geometry = {
        "type": "Polygon",
        "coordinates": [[[78.005, 19.995], [78.025, 19.995], [78.025, 20.015], [78.005, 20.015], [78.005, 19.995]]],
    }
    data, output_profile = read_clipped_reflectance(str(source_path), geometry, scale=0.0001, offset=-0.1)

    assert output_profile["dtype"] == "float32"
    assert np.isclose(np.nanmin(data), 0.1)
    assert np.isnan(data).any()
