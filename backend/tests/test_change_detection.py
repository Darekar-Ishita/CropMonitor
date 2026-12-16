import numpy as np
import rasterio
from rasterio.transform import from_origin

from app.services.change_detection import calculate_ndvi_difference


def test_ndvi_difference_statistics_and_raster(tmp_path) -> None:
    earlier = np.array([[0.2, 0.4], [0.6, 0.8]], dtype=np.float32)
    later = np.array([[0.4, 0.2], [0.8, 0.9]], dtype=np.float32)
    profile = {
        "height": 2,
        "width": 2,
        "crs": rasterio.crs.CRS.from_epsg(4326),
        "transform": from_origin(78.0, 20.0, 0.001, 0.001),
    }

    result = calculate_ndvi_difference(earlier, later, profile)

    assert result["statistics"]["valid_pixel_count"] == 4
    assert abs(result["statistics"]["mean"] - 0.075) < 0.001
    assert result["percentage_pixels_increased"] is not None
