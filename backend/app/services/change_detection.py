from pathlib import Path
import uuid

import numpy as np
import rasterio

from app.core.config import RASTER_DIR
from app.services.vegetation_indices import calculate_ndvi, index_statistics


def calculate_ndvi_difference(
    earlier_ndvi: np.ndarray,
    later_ndvi: np.ndarray,
    profile: dict,
) -> dict:
    difference = later_ndvi - earlier_ndvi
    difference[~np.isfinite(difference)] = np.nan

    run_directory = RASTER_DIR / str(uuid.uuid4())
    run_directory.mkdir(parents=True, exist_ok=True)
    output_path = run_directory / "ndvi_difference.tif"
    with rasterio.open(output_path, "w", **{
        "driver": "GTiff",
        "height": profile["height"],
        "width": profile["width"],
        "count": 1,
        "dtype": "float32",
        "crs": profile["crs"],
        "transform": profile["transform"],
        "nodata": np.nan,
    }) as raster:
        raster.write(difference.astype(np.float32), 1)

    return {
        "output_path": str(output_path),
        "statistics": index_statistics(difference),
        "percentage_pixels_increased": float(
            np.mean(difference[np.isfinite(difference)] > 0.05) * 100
        ) if np.isfinite(difference).any() else None,
        "percentage_pixels_decreased": float(
            np.mean(difference[np.isfinite(difference)] < -0.05) * 100
        ) if np.isfinite(difference).any() else None,
    }
