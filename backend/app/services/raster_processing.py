from pathlib import Path
from typing import Iterable
import uuid

import numpy as np
import rasterio
from rasterio.mask import mask
from rasterio.warp import transform_geom, calculate_default_transform, reproject, Resampling

from app.core.config import RASTER_DIR


def geometry_in_raster_crs(geometry: dict, raster_crs: rasterio.crs.CRS) -> dict:
    return transform_geom("EPSG:4326", raster_crs, geometry)


def read_clipped_reflectance(
    url: str,
    geometry: dict,
    scale: float = 1.0,
    offset: float = 0.0,
) -> tuple[np.ndarray, dict]:
    with rasterio.open(url) as raster:
        raster_geometry = geometry_in_raster_crs(geometry, raster.crs)
        data, transform = mask(
            raster,
            [raster_geometry],
            crop=True,
            all_touched=False,
            filled=True,
        )
        nodata = raster.nodata
        band = data.astype(np.float32)
        if nodata is not None:
            band[band == nodata] = np.nan
        band = band * np.float32(scale) + np.float32(offset)

        profile = raster.profile.copy()
        profile.update(
            driver="GTiff",
            height=band.shape[1],
            width=band.shape[2],
            transform=transform,
            count=1,
            dtype="float32",
            nodata=np.nan,
        )
        return band[0], profile


def align_and_write_bands(
    bands: Iterable[tuple[str, str, float, float]],
    geometry: dict,
) -> dict:
    RASTER_DIR.mkdir(parents=True, exist_ok=True)
    run_id = str(uuid.uuid4())
    run_directory = RASTER_DIR / run_id
    run_directory.mkdir(parents=True, exist_ok=True)

    loaded: list[tuple[str, np.ndarray, dict]] = []
    for band_name, url, scale, offset in bands:
        data, profile = read_clipped_reflectance(url, geometry, scale, offset)
        loaded.append((band_name, data, profile))
    if not loaded:
        raise ValueError("At least one band is required")

    reference_profile = loaded[0][2]
    reference_transform = reference_profile["transform"]
    reference_crs = reference_profile["crs"]
    reference_width = reference_profile["width"]
    reference_height = reference_profile["height"]
    aligned_outputs: dict[str, str] = {}

    for band_name, data, profile in loaded:
        aligned = np.full(
            (reference_height, reference_width),
            np.nan,
            dtype=np.float32,
        )
        reproject(
            source=data,
            destination=aligned,
            src_transform=profile["transform"],
            src_crs=profile["crs"],
            src_nodata=np.nan,
            dst_transform=reference_transform,
            dst_crs=reference_crs,
            dst_nodata=np.nan,
            resampling=Resampling.bilinear,
        )

        output_profile = {
            "driver": "GTiff",
            "height": reference_height,
            "width": reference_width,
            "count": 1,
            "dtype": "float32",
            "crs": reference_crs,
            "transform": reference_transform,
            "nodata": np.nan,
        }
        output_path = run_directory / f"{band_name}.tif"
        with rasterio.open(output_path, "w", **output_profile) as output:
            output.write(aligned, 1)
        aligned_outputs[band_name] = str(output_path)

    return {
        "run_id": run_id,
        "directory": str(run_directory),
        "crs": reference_crs.to_string(),
        "width": reference_width,
        "height": reference_height,
        "transform": list(reference_transform),
        "bands": aligned_outputs,
    }
