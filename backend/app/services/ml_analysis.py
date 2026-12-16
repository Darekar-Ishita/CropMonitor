from pathlib import Path
import uuid

import numpy as np
import rasterio
from sklearn.cluster import KMeans
from sklearn.ensemble import IsolationForest
from sklearn.preprocessing import StandardScaler

from app.core.config import RASTER_DIR


MODEL_VERSION = "unsupervised-v1"


def run_unsupervised_analysis(
    band_paths: dict[str, str],
    cluster_count: int = 4,
    contamination: float = 0.05,
) -> dict:
    arrays: dict[str, np.ndarray] = {}
    profile = None
    for band_name, path in band_paths.items():
        with rasterio.open(path) as band_raster:
            array = band_raster.read(1).astype(np.float32)
            valid_mask = band_raster.read_masks(1) != 0
            array[~valid_mask] = np.nan
            arrays[band_name] = array
            if profile is None:
                profile = {
                    "height": band_raster.height,
                    "width": band_raster.width,
                    "crs": band_raster.crs,
                    "transform": band_raster.transform,
                }

    first = next(iter(arrays.values()))
    valid_mask = np.ones(first.shape, dtype=bool)
    for array in arrays.values():
        valid_mask &= np.isfinite(array)
        valid_mask &= array > -0.05

    features = np.column_stack([
        arrays[name][valid_mask] for name in sorted(arrays)
    ]).astype(np.float32)
    if features.shape[0] < max(cluster_count + 1, 10):
        raise ValueError("Not enough valid pixels for reproducible ML analysis")

    scaler = StandardScaler()
    scaled_features = scaler.fit_transform(features)
    random_state = 42

    kmeans = KMeans(
        n_clusters=min(cluster_count, features.shape[0]),
        random_state=random_state,
        n_init=10,
    )
    cluster_labels = kmeans.fit_predict(scaled_features)
    anomaly_model = IsolationForest(
        n_estimators=100,
        contamination=contamination,
        random_state=random_state,
    )
    anomaly_labels = anomaly_model.fit_predict(scaled_features)
    anomaly_scores = -anomaly_model.score_samples(scaled_features)

    cluster_output = np.full(first.shape, -1, dtype=np.int16)
    cluster_output[valid_mask] = cluster_labels
    anomaly_output = np.full(first.shape, 0, dtype=np.uint8)
    anomaly_output[valid_mask] = (anomaly_labels == -1).astype(np.uint8)
    score_output = np.full(first.shape, np.nan, dtype=np.float32)
    score_output[valid_mask] = anomaly_scores.astype(np.float32)

    run_directory = RASTER_DIR / str(uuid.uuid4())
    run_directory.mkdir(parents=True, exist_ok=True)
    cluster_path = run_directory / "clusters.tif"
    anomaly_path = run_directory / "anomalies.tif"
    score_path = run_directory / "anomaly_scores.tif"

    output_profile = {
        "driver": "GTiff",
        "height": profile["height"],
        "width": profile["width"],
        "count": 1,
        "dtype": "int16",
        "crs": profile["crs"],
        "transform": profile["transform"],
        "nodata": -1,
    }
    with rasterio.open(cluster_path, "w", **output_profile) as raster:
        raster.write(cluster_output, 1)
    anomaly_profile = output_profile | {"dtype": "uint8", "nodata": 0}
    with rasterio.open(anomaly_path, "w", **anomaly_profile) as raster:
        raster.write(anomaly_output, 1)
    score_profile = output_profile | {"dtype": "float32", "nodata": np.nan}
    with rasterio.open(score_path, "w", **score_profile) as raster:
        raster.write(score_output, 1)

    cluster_counts = {
        str(cluster): int(np.sum(cluster_labels == cluster))
        for cluster in range(min(cluster_count, features.shape[0]))
    }
    return {
        "model_name": "K-Means + Isolation Forest",
        "model_version": MODEL_VERSION,
        "feature_names": sorted(arrays),
        "valid_pixel_count": int(features.shape[0]),
        "anomaly_pixel_count": int(np.sum(anomaly_labels == -1)),
        "anomaly_percentage": float(np.mean(anomaly_labels == -1) * 100),
        "cluster_counts": cluster_counts,
        "cluster_raster": str(cluster_path),
        "anomaly_raster": str(anomaly_path),
        "anomaly_score_raster": str(score_path),
        "random_state": random_state,
        "limitations": [
            "Unsupervised patterns require field validation.",
            "Anomalies are spectral outliers, not crop disease diagnoses.",
            "Adjacent pixels are spatially correlated and may create repeated patterns.",
        ],
    }
