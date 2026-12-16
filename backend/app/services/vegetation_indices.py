from pathlib import Path
import uuid

import numpy as np
import rasterio
from PIL import Image

from app.core.config import RASTER_DIR


def safe_divide(numerator: np.ndarray, denominator: np.ndarray) -> np.ndarray:
    result = np.full(numerator.shape, np.nan, dtype=np.float32)
    valid = np.isfinite(numerator) & np.isfinite(denominator) & (np.abs(denominator) > np.float32(1e-2))
    result[valid] = numerator[valid] / denominator[valid]
    return result


def calculate_ndvi(nir: np.ndarray, red: np.ndarray) -> np.ndarray:
    return np.clip(safe_divide(nir - red, nir + red), -1.0, 1.0)


def calculate_ndre(nir_narrow: np.ndarray, red_edge: np.ndarray) -> np.ndarray:
    return np.clip(safe_divide(nir_narrow - red_edge, nir_narrow + red_edge), -1.0, 1.0)


def calculate_ndmi(nir: np.ndarray, swir: np.ndarray) -> np.ndarray:
    return np.clip(safe_divide(nir - swir, nir + swir), -1.0, 1.0)


def calculate_savi(nir: np.ndarray, red: np.ndarray, soil_factor: float = 0.5) -> np.ndarray:
    denominator = nir + red + soil_factor
    return safe_divide((nir - red) * (1.0 + soil_factor), denominator)


def calculate_evi(nir: np.ndarray, red: np.ndarray, blue: np.ndarray) -> np.ndarray:
    denominator = nir + 6.0 * red - 7.5 * blue + 1.0
    return 2.5 * safe_divide(nir - red, denominator)


def index_statistics(index_data: np.ndarray) -> dict:
    valid = index_data[np.isfinite(index_data)]
    if valid.size == 0:
        return {
            "valid_pixel_count": 0,
            "mean": None,
            "median": None,
            "minimum": None,
            "maximum": None,
            "standard_deviation": None,
            "percentile_25": None,
            "percentile_75": None,
        }
    return {
        "valid_pixel_count": int(valid.size),
        "mean": float(np.mean(valid)),
        "median": float(np.median(valid)),
        "minimum": float(np.min(valid)),
        "maximum": float(np.max(valid)),
        "standard_deviation": float(np.std(valid)),
        "percentile_25": float(np.percentile(valid, 25)),
        "percentile_75": float(np.percentile(valid, 75)),
    }


def write_index_raster(
    index_name: str,
    index_data: np.ndarray,
    reference_profile: dict,
) -> str:
    run_directory = RASTER_DIR / str(uuid.uuid4())
    run_directory.mkdir(parents=True, exist_ok=True)
    output_path = run_directory / f"{index_name}.tif"
    profile = {
        "driver": "GTiff",
        "height": reference_profile["height"],
        "width": reference_profile["width"],
        "count": 1,
        "dtype": "float32",
        "crs": reference_profile["crs"],
        "transform": reference_profile["transform"],
        "nodata": np.nan,
    }
    with rasterio.open(output_path, "w", **profile) as raster:
        raster.write(index_data.astype(np.float32), 1)
    return str(output_path)


def write_index_preview(
    index_name: str,
    index_data: np.ndarray,
) -> str:
    run_directory = RASTER_DIR / str(uuid.uuid4())
    run_directory.mkdir(parents=True, exist_ok=True)
    output_path = run_directory / f"{index_name}-preview.png"

    valid = index_data[np.isfinite(index_data)]
    if valid.size == 0:
        preview = np.zeros((*index_data.shape, 4), dtype=np.uint8)
    else:
        lower, upper = (-1.0, 1.0) if index_name in {"ndvi", "ndre", "ndmi"} else (valid.min(), valid.max())
        normalized = np.clip((index_data - lower) / (upper - lower), 0.0, 1.0)
        rgba = np.zeros((*index_data.shape, 4), dtype=np.uint8)
        rgba[..., 0] = (normalized * 210).astype(np.uint8)
        rgba[..., 1] = ((1.0 - normalized) * 90 + normalized * 170).astype(np.uint8)
        rgba[..., 2] = ((1.0 - normalized) * 90).astype(np.uint8)
        rgba[..., 3] = np.where(np.isfinite(index_data), 190, 0).astype(np.uint8)
        preview = rgba

    Image.fromarray(preview, mode="RGBA").save(output_path)
    return str(output_path)
