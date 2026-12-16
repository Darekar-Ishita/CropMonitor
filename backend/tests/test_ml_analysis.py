import numpy as np
import rasterio
from rasterio.transform import from_origin

from app.services.ml_analysis import run_unsupervised_analysis


def test_unsupervised_analysis_is_reproducible_and_produces_rasters(tmp_path) -> None:
    band_paths = {}
    for name, offset in {"blue": 0.1, "green": 0.2, "red": 0.3, "nir": 0.8}.items():
        path = tmp_path / f"{name}.tif"
        profile = {
            "driver": "GTiff",
            "height": 20,
            "width": 20,
            "count": 1,
            "dtype": "float32",
            "crs": "EPSG:4326",
            "transform": from_origin(78.0, 20.0, 0.001, 0.001),
            "nodata": np.nan,
        }
        data = np.full((20, 20), offset, dtype=np.float32)
        data += np.random.default_rng(42).normal(0, 0.01, data.shape).astype(np.float32)
        with rasterio.open(path, "w", **profile) as raster:
            raster.write(data, 1)
        band_paths[name] = str(path)

    first = run_unsupervised_analysis(band_paths, cluster_count=3, contamination=0.1)
    second = run_unsupervised_analysis(band_paths, cluster_count=3, contamination=0.1)

    assert first["model_version"] == "unsupervised-v1"
    assert first["valid_pixel_count"] == 400
    assert first["cluster_counts"] == second["cluster_counts"]
    assert first["anomaly_pixel_count"] == second["anomaly_pixel_count"]
