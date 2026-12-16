from collections import deque
from typing import Iterable

import numpy as np
from affine import Affine
from rasterio.features import shapes
from shapely.geometry import shape
from shapely.ops import transform as shapely_transform
from pyproj import Transformer


def connected_components(mask: np.ndarray) -> np.ndarray:
    height, width = mask.shape
    labels = np.zeros((height, width), dtype=np.int32)
    label = 0
    for row in range(height):
        for column in range(width):
            if not mask[row, column] or labels[row, column] != 0:
                continue
            label += 1
            labels[row, column] = label
            queue = deque([(row, column)])
            while queue:
                current_row, current_column = queue.popleft()
                for neighbor_row in range(max(0, current_row - 1), min(height, current_row + 2)):
                    for neighbor_column in range(max(0, current_column - 1), min(width, current_column + 2)):
                        if (
                            mask[neighbor_row, neighbor_column]
                            and labels[neighbor_row, neighbor_column] == 0
                        ):
                            labels[neighbor_row, neighbor_column] = label
                            queue.append((neighbor_row, neighbor_column))
    return labels


def extract_stress_zones(
    ndvi: np.ndarray,
    raster_transform: Affine,
    source_crs: str,
    low_threshold: float = 0.4,
    moderate_threshold: float = 0.6,
    minimum_area_m2: float = 100.0,
) -> dict:
    classes = np.full(ndvi.shape, -1, dtype=np.int8)
    classes[np.isfinite(ndvi) & (ndvi < low_threshold)] = 2
    classes[np.isfinite(ndvi) & (ndvi >= low_threshold) & (ndvi < moderate_threshold)] = 1

    to_4326 = Transformer.from_crs(source_crs, "EPSG:4326", always_xy=True).transform
    features: list[dict] = []
    area_by_severity = {"high": 0.0, "moderate": 0.0}

    for severity_class, severity_name in ((2, "high"), (1, "moderate")):
        mask = classes == severity_class
        labels = connected_components(mask)
        for label in range(1, int(labels.max()) + 1):
            class_mask = labels == label
            polygons: list = []
            for geometry, value in shapes(class_mask.astype(np.uint8), mask=class_mask, transform=raster_transform):
                if int(value) == 1:
                    polygons.append(shape(geometry))
            if not polygons:
                continue

            pixel_values = ndvi[class_mask]
            raster_geometry = polygons[0]
            area_m2 = raster_geometry.area
            if area_m2 < minimum_area_m2:
                continue
            geographic_geometry = shapely_transform(to_4326, raster_geometry)
            area_by_severity[severity_name] += area_m2
            features.append({
                "type": "Feature",
                "geometry": geographic_geometry.__geo_interface__,
                "properties": {
                    "severity": severity_name,
                    "area_m2": float(area_m2),
                    "area_hectares": float(area_m2 / 10000),
                    "ndvi_mean": float(np.mean(pixel_values[np.isfinite(pixel_values)])),
                    "ndvi_min": float(np.min(pixel_values[np.isfinite(pixel_values)])),
                    "ndvi_max": float(np.max(pixel_values[np.isfinite(pixel_values)])),
                    "interpretation": "Possible lower vegetation condition; field verification required",
                },
            })

    return {
        "type": "FeatureCollection",
        "features": features,
        "area_by_severity_hectares": {
            severity: area / 10000 for severity, area in area_by_severity.items()
        },
        "thresholds": {
            "low_ndvi": low_threshold,
            "moderate_ndvi": moderate_threshold,
            "minimum_area_m2": minimum_area_m2,
        },
        "limitations": [
            "Thresholds are configurable indicators, not crop disease diagnoses.",
            "Compare growth stage, season, crop type, and field observations.",
        ],
    }
