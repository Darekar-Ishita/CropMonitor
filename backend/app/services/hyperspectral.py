from __future__ import annotations

import logging
from pathlib import Path
import re
from typing import Any
import uuid

import numpy as np
from PIL import Image
from pyproj import Transformer
import rasterio
from rasterio.mask import mask as rasterio_mask
from rasterio.warp import Resampling, calculate_default_transform, reproject, transform_bounds, transform_geom
from scipy import ndimage
from sklearn.cluster import KMeans
from sklearn.decomposition import PCA
from sklearn.ensemble import IsolationForest
from sklearn.preprocessing import StandardScaler

from app.core.config import RASTER_DIR
from app.services.image_composites import percentile_stretch
from app.services.stress_zones import extract_stress_zones
from app.services.vegetation_indices import (
    calculate_ndmi,
    calculate_ndre,
    calculate_ndvi,
    index_statistics,
    safe_divide,
)


logger = logging.getLogger("app.services.hyperspectral")


def parse_envi_header(hdr_path: Path) -> dict[str, Any]:
    """Parse wavelength and band name metadata from an ENVI .hdr sidecar file."""
    if not hdr_path.exists():
        return {}
    text = hdr_path.read_text(encoding="utf-8", errors="ignore")
    result: dict[str, Any] = {}

    wavelength_match = re.search(r"wavelength\s*=\s*\{([^}]*)\}", text, flags=re.IGNORECASE | re.DOTALL)
    if wavelength_match:
        values: list[float] = []
        for token in wavelength_match.group(1).replace("\n", ",").split(","):
            token = token.strip()
            if token:
                try:
                    values.append(float(token))
                except ValueError:
                    pass
        if values:
            units_match = re.search(r"wavelength units\s*=\s*([^\r\n]+)", text, flags=re.IGNORECASE)
            unit = units_match.group(1).strip().lower() if units_match else "nanometers"
            if "micrometer" in unit or unit == "um":
                values = [v * 1000.0 for v in values]
            result["wavelengths_nm"] = values

    names_match = re.search(r"band names\s*=\s*\{([^}]*)\}", text, flags=re.IGNORECASE | re.DOTALL)
    if names_match:
        names = [token.strip() for token in names_match.group(1).replace("\n", ",").split(",") if token.strip()]
        if names:
            result["band_names"] = names

    return result


def _parse_wavelength_from_text(text: str | None) -> float | None:
    if not text:
        return None
    match = re.search(r"(\d{3,4}(?:\.\d+)?)\s*nm", text, flags=re.IGNORECASE)
    if match:
        return float(match.group(1))
    return None


def inspect_hyperspectral_raster(
    raster_path: str,
    spectral_bands_metadata: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Inspect GeoTIFF structure, CRS, transform, scales, nodata, and spectral band wavelengths."""
    path = Path(raster_path)
    envi_meta: dict[str, Any] = {}
    for candidate in (path.with_suffix(".hdr"), Path(f"{path}.hdr")):
        if candidate.exists():
            envi_meta = parse_envi_header(candidate)
            break

    with rasterio.open(path) as raster:
        count = raster.count
        scales = list(raster.scales) if raster.scales else [1.0] * count
        offsets = list(raster.offsets) if raster.offsets else [0.0] * count
        descriptions = list(raster.descriptions) if raster.descriptions else [None] * count
        tags_global = raster.tags()

        bands_info: list[dict[str, Any]] = []
        envi_wavelengths = envi_meta.get("wavelengths_nm", [])
        envi_names = envi_meta.get("band_names", [])

        for idx in range(count):
            band_tags = raster.tags(idx + 1)
            meta_entry = (
                spectral_bands_metadata[idx]
                if spectral_bands_metadata and idx < len(spectral_bands_metadata)
                else {}
            )
            name = (
                meta_entry.get("name")
                or (envi_names[idx] if idx < len(envi_names) else None)
                or descriptions[idx]
                or band_tags.get("name")
                or f"B{idx + 1:03d}"
            )
            wavelength = meta_entry.get("wavelength_nm")
            if wavelength is None and idx < len(envi_wavelengths):
                wavelength = envi_wavelengths[idx]
            if wavelength is None:
                raw_wl = band_tags.get("wavelength") or band_tags.get("center_wavelength")
                if raw_wl is not None:
                    try:
                        wavelength = float(raw_wl)
                    except ValueError:
                        wavelength = None
            if wavelength is None:
                wavelength = _parse_wavelength_from_text(descriptions[idx])

            scale = meta_entry.get("scale")
            if scale is None:
                scale = scales[idx] if scales[idx] not in (None, 0) else 1.0
            offset = meta_entry.get("offset")
            if offset is None:
                offset = offsets[idx] if offsets[idx] is not None else 0.0

            bands_info.append({
                "index": idx + 1,
                "name": str(name),
                "wavelength_nm": float(wavelength) if wavelength is not None else None,
                "scale": float(scale),
                "offset": float(offset),
                "nodata": meta_entry.get("nodata", raster.nodata),
            })

        wgs84_bounds = None
        if raster.crs is not None:
            left, bottom, right, top = transform_bounds(raster.crs, "EPSG:4326", *raster.bounds)
            wgs84_bounds = [[bottom, left], [top, right]]

        return {
            "path": str(path),
            "driver": raster.driver,
            "width": raster.width,
            "height": raster.height,
            "band_count": count,
            "dtype": raster.dtypes[0] if raster.dtypes else None,
            "crs": raster.crs.to_string() if raster.crs else None,
            "bounds": list(raster.bounds),
            "wgs84_bounds": wgs84_bounds,
            "resolution": list(raster.res),
            "nodata": raster.nodata,
            "tags": tags_global,
            "bands": bands_info,
        }


def _select_band_by_wavelength(
    bands_info: list[dict[str, Any]],
    target_nm: float,
    tolerance_nm: float = 20.0,
) -> dict[str, Any] | None:
    candidates = [
        band for band in bands_info
        if isinstance(band.get("wavelength_nm"), (int, float))
        and abs(float(band["wavelength_nm"]) - target_nm) <= tolerance_nm
    ]
    if not candidates:
        return None
    return min(candidates, key=lambda b: abs(float(b["wavelength_nm"]) - target_nm))


def _write_rgba_png(rgba: np.ndarray, output_path: Path) -> str:
    Image.fromarray(rgba, mode="RGBA").save(output_path)
    return str(output_path)


def _render_index_colormap(index_data: np.ndarray, lower: float, upper: float, output_path: Path) -> str:
    valid = np.isfinite(index_data)
    rgba = np.zeros((*index_data.shape, 4), dtype=np.uint8)
    if np.any(valid):
        span = max(upper - lower, 1e-6)
        norm = np.clip((index_data - lower) / span, 0.0, 1.0)
        # RdYlGn-inspired scientific ramp: low=crimson/amber, mid=gold, high=deep green
        r = np.where(norm < 0.5, 215, 215 - (norm - 0.5) * 2.0 * 165)
        g = np.where(norm < 0.5, 65 + norm * 2.0 * 145, 210 - (norm - 0.5) * 2.0 * 55)
        b = np.where(norm < 0.5, 55, 55 + (norm - 0.5) * 2.0 * 25)
        rgba[..., 0] = np.clip(np.nan_to_num(r, nan=0.0), 0, 255).astype(np.uint8)
        rgba[..., 1] = np.clip(np.nan_to_num(g, nan=0.0), 0, 255).astype(np.uint8)
        rgba[..., 2] = np.clip(np.nan_to_num(b, nan=0.0), 0, 255).astype(np.uint8)
        rgba[..., 3] = np.where(valid, 215, 0).astype(np.uint8)
    return _write_rgba_png(rgba, output_path)


def _render_anomaly_overlay(
    anomaly_mask: np.ndarray,
    valid_mask: np.ndarray,
    background_band: np.ndarray,
    output_path: Path,
) -> str:
    bg = percentile_stretch(background_band)
    rgba = np.zeros((*valid_mask.shape, 4), dtype=np.uint8)
    rgba[..., 0] = bg
    rgba[..., 1] = bg
    rgba[..., 2] = bg
    rgba[..., 3] = np.where(valid_mask, 175, 0).astype(np.uint8)
    flagged = valid_mask & (anomaly_mask == 1)
    rgba[flagged, 0] = 230
    rgba[flagged, 1] = 45
    rgba[flagged, 2] = 115
    rgba[flagged, 3] = 235
    return _write_rgba_png(rgba, output_path)


def _render_clusters_overlay(
    cluster_map: np.ndarray,
    valid_mask: np.ndarray,
    output_path: Path,
) -> str:
    palette = [
        (46, 125, 50),
        (124, 179, 66),
        (251, 192, 45),
        (230, 81, 0),
        (2, 136, 209),
        (142, 36, 170),
        (0, 137, 123),
        (109, 76, 65),
        (194, 24, 91),
        (69, 90, 100),
    ]
    rgba = np.zeros((*valid_mask.shape, 4), dtype=np.uint8)
    for cluster_idx in range(len(palette)):
        mask = valid_mask & (cluster_map == cluster_idx)
        if np.any(mask):
            r, g, b = palette[cluster_idx]
            rgba[mask, 0] = r
            rgba[mask, 1] = g
            rgba[mask, 2] = b
            rgba[mask, 3] = 205
    return _write_rgba_png(rgba, output_path)


def _relative_generated_url(path_str: str) -> str | None:
    try:
        rel = Path(path_str).resolve().relative_to(RASTER_DIR.resolve()).as_posix()
        return f"/generated/{rel}"
    except ValueError:
        return None


def analyze_hyperspectral_raster(
    raster_path: str,
    principal_components: int = 3,
    contamination: float = 0.05,
) -> dict[str, Any]:
    """Run baseline PCA + Isolation Forest hyperspectral analysis (backward-compatible)."""
    with rasterio.open(raster_path) as raster:
        if raster.count < 2:
            raise ValueError("Hyperspectral raster must contain at least two spectral bands")
        spectral = raster.read().astype(np.float32)
        valid_mask = raster.read_masks(1) != 0
        for band_index in range(raster.count):
            valid_mask &= raster.read_masks(band_index + 1) != 0

    pixels = spectral[:, valid_mask].T
    finite_mask = np.all(np.isfinite(pixels), axis=1)
    pixels = pixels[finite_mask]
    if pixels.shape[0] < max(principal_components + 1, 20):
        raise ValueError("Not enough valid hyperspectral pixels for analysis")

    normalized = StandardScaler().fit_transform(pixels)
    component_count = min(principal_components, normalized.shape[1], normalized.shape[0])
    pca = PCA(n_components=component_count, random_state=42)
    pca.fit_transform(normalized)
    anomaly_scores = -IsolationForest(
        n_estimators=100,
        contamination=contamination,
        random_state=42,
    ).fit(normalized).score_samples(normalized)

    threshold = np.percentile(anomaly_scores, 100 * (1 - contamination))
    return {
        "model_name": "PCA + Isolation Forest",
        "model_version": "hyperspectral-unsupervised-v1",
        "band_count": int(spectral.shape[0]),
        "valid_pixel_count": int(pixels.shape[0]),
        "principal_component_count": int(component_count),
        "explained_variance_ratio": [float(value) for value in pca.explained_variance_ratio_],
        "anomaly_pixel_count": int(np.sum(anomaly_scores > threshold)),
        "anomaly_percentage": float(np.mean(anomaly_scores > threshold) * 100),
        "limitations": [
            "Requires real, wavelength-described authorized hyperspectral imagery.",
            "PCA and anomaly patterns are not crop-disease classifications.",
            "Wavelength metadata and instrument calibration affect interpretation.",
        ],
    }


def process_hyperspectral_scene(
    raster_path: str,
    *,
    geometry: dict[str, Any] | None = None,
    spectral_bands_metadata: list[dict[str, Any]] | None = None,
    principal_components: int = 3,
    cluster_count: int = 4,
    contamination: float = 0.05,
) -> dict[str, Any]:
    """
    Full hyperspectral workflow:
    1. Inspect actual raster metadata & band wavelengths.
    2. Clip to farm boundary (if provided) and convert DN -> float32 reflectance.
    3. Compute wavelength-appropriate vegetation, chlorophyll, and water stress indices.
    4. Extract spectral reflectance signatures (overall, healthy canopy vs low-NDVI pixels).
    5. Run PCA, K-Means clustering, Isolation Forest anomaly detection, and stress-zone polygons.
    6. Write GeoTIFFs and Leaflet-ready RGBA PNG overlays under data/rasters/.
    """
    metadata = inspect_hyperspectral_raster(raster_path, spectral_bands_metadata)
    if metadata["band_count"] < 2:
        raise ValueError("Hyperspectral raster must contain at least two spectral bands")

    bands_info = metadata["bands"]
    with rasterio.open(raster_path) as raster:
        raster_crs = raster.crs
        if geometry is not None:
            if raster_crs is None:
                raise ValueError("Raster has no CRS; cannot clip to geographic farm boundary")
            try:
                clipped_geom = transform_geom("EPSG:4326", raster_crs, geometry)
                raw_cube, out_transform = rasterio_mask(
                    raster,
                    [clipped_geom],
                    crop=True,
                    all_touched=False,
                    filled=True,
                )
            except Exception as error:
                raise ValueError(
                    "Farm boundary does not overlap the selected hyperspectral raster extent"
                ) from error
        else:
            raw_cube = raster.read()
            out_transform = raster.transform

        raw_masks = np.stack([raster.read_masks(i + 1) for i in range(raster.count)], axis=0) if geometry is None else None
        nodata_val = raster.nodata

    cube = raw_cube.astype(np.float32)
    valid_mask = np.ones(cube.shape[1:], dtype=bool)
    for idx, band_meta in enumerate(bands_info):
        band_slice = cube[idx]
        band_nodata = band_meta.get("nodata", nodata_val)
        if band_nodata is not None and np.isfinite(band_nodata):
            invalid = band_slice == np.float32(band_nodata)
            band_slice[invalid] = np.nan
        if raw_masks is not None:
            band_slice[raw_masks[idx] == 0] = np.nan
        scale = float(band_meta.get("scale", 1.0))
        offset = float(band_meta.get("offset", 0.0))
        if scale != 1.0 or offset != 0.0:
            band_slice = band_slice * np.float32(scale) + np.float32(offset)
        cube[idx] = band_slice
        valid_mask &= np.isfinite(band_slice)

    # Smooth isolated single-pixel sensor spikes gently only for indicator classification (keep raw cube intact)
    valid_pixel_count = int(np.sum(valid_mask))
    if valid_pixel_count < max(principal_components + 1, cluster_count + 1, 20):
        raise ValueError("Not enough valid pixels inside the selected boundary for hyperspectral analysis")

    run_id = str(uuid.uuid4())
    run_dir = RASTER_DIR / run_id
    run_dir.mkdir(parents=True, exist_ok=True)

    # Map bands dynamically by center wavelength (nm)
    blue_band = _select_band_by_wavelength(bands_info, 480.0, tolerance_nm=25.0)
    green_band = _select_band_by_wavelength(bands_info, 555.0, tolerance_nm=25.0)
    red_band = _select_band_by_wavelength(bands_info, 665.0, tolerance_nm=25.0)
    red_edge_band = _select_band_by_wavelength(bands_info, 715.0, tolerance_nm=25.0)
    nir_band = _select_band_by_wavelength(bands_info, 855.0, tolerance_nm=35.0)
    pri_531 = _select_band_by_wavelength(bands_info, 531.0, tolerance_nm=12.0)
    pri_570 = _select_band_by_wavelength(bands_info, 570.0, tolerance_nm=15.0)
    swir_band = _select_band_by_wavelength(bands_info, 1610.0, tolerance_nm=80.0)
    wbi_900 = _select_band_by_wavelength(bands_info, 900.0, tolerance_nm=15.0)
    wbi_970 = _select_band_by_wavelength(bands_info, 970.0, tolerance_nm=15.0)

    def band_array(meta: dict[str, Any] | None) -> np.ndarray | None:
        if meta is None:
            return None
        return cube[int(meta["index"]) - 1]

    indices_output: dict[str, dict[str, Any]] = {}
    skipped_indices: list[dict[str, str]] = []
    overlays: dict[str, dict[str, Any]] = {}

    height, width = cube.shape[1], cube.shape[2]
    profile = {
        "driver": "GTiff",
        "height": height,
        "width": width,
        "count": 1,
        "dtype": "float32",
        "crs": raster_crs,
        "transform": out_transform,
        "nodata": np.nan,
    }

    wgs84_bounds = metadata["wgs84_bounds"]
    if raster_crs is not None:
        h_pixels, w_pixels = height, width
        left, top = out_transform @ (0, 0)
        right, bottom = out_transform @ (w_pixels, h_pixels)
        min_x, max_x = min(left, right), max(left, right)
        min_y, max_y = min(bottom, top), max(bottom, top)
        lon_min, lat_min, lon_max, lat_max = transform_bounds(raster_crs, "EPSG:4326", min_x, min_y, max_x, max_y)
        wgs84_bounds = [[lat_min, lon_min], [lat_max, lon_max]]

    ndvi_arr: np.ndarray | None = None
    nir_arr = band_array(nir_band)
    red_arr = band_array(red_band)
    green_arr = band_array(green_band)
    blue_arr = band_array(blue_band)
    re_arr = band_array(red_edge_band)

    def record_index(
        key: str,
        array: np.ndarray,
        formula: str,
        bands_used: list[dict[str, Any]],
        lower: float = -1.0,
        upper: float = 1.0,
        render_png: bool = True,
    ) -> None:
        tif_path = run_dir / f"{key}.tif"
        with rasterio.open(tif_path, "w", **profile) as dst:
            dst.write(array.astype(np.float32), 1)
        preview_url = None
        if render_png:
            png_path = run_dir / f"{key}-preview.png"
            _render_index_colormap(array, lower, upper, png_path)
            preview_url = _relative_generated_url(str(png_path))
            if preview_url:
                overlays[key] = {
                    "label": key.upper(),
                    "url": preview_url,
                    "bounds": wgs84_bounds,
                }
        indices_output[key] = {
            "statistics": index_statistics(array),
            "formula": formula,
            "bands_used": [
                {"name": b["name"], "wavelength_nm": b.get("wavelength_nm")}
                for b in bands_used
            ],
            "output_path": str(tif_path),
            "preview_url": preview_url,
        }

    if nir_arr is not None and red_arr is not None:
        ndvi_arr = calculate_ndvi(nir_arr, red_arr)
        record_index("ndvi", ndvi_arr, "(NIR - Red) / (NIR + Red)", [nir_band, red_band], -0.2, 0.9)
    else:
        skipped_indices.append({"index": "ndvi", "reason": "Requires NIR (~855 nm) and Red (~665 nm) wavelength metadata"})

    if nir_arr is not None and re_arr is not None:
        ndre_arr = calculate_ndre(nir_arr, re_arr)
        record_index("ndre", ndre_arr, "(NIR - RedEdge) / (NIR + RedEdge)", [nir_band, red_edge_band], -0.2, 0.8)
        ci_re = np.clip(safe_divide(nir_arr, re_arr) - 1.0, -1.0, 10.0)
        record_index("ci_red_edge", ci_re, "(NIR / RedEdge) - 1", [nir_band, red_edge_band], 0.0, 4.0, render_png=False)
    else:
        skipped_indices.append({"index": "ndre", "reason": "Requires NIR (~855 nm) and Red-Edge (~715 nm) bands"})

    if nir_arr is not None and green_arr is not None:
        gndvi_arr = np.clip(safe_divide(nir_arr - green_arr, nir_arr + green_arr), -1.0, 1.0)
        record_index("gndvi", gndvi_arr, "(NIR - Green) / (NIR + Green)", [nir_band, green_band], -0.2, 0.9, render_png=False)

    if green_arr is not None and nir_arr is not None:
        ndwi_arr = np.clip(safe_divide(green_arr - nir_arr, green_arr + nir_arr), -1.0, 1.0)
        record_index("ndwi", ndwi_arr, "(Green - NIR) / (Green + NIR)", [green_band, nir_band], -0.8, 0.5)

    p531 = band_array(pri_531)
    p570 = band_array(pri_570)
    if p531 is not None and p570 is not None:
        pri_arr = np.clip(safe_divide(p531 - p570, p531 + p570), -1.0, 1.0)
        record_index("pri", pri_arr, "(R531 - R570) / (R531 + R570)", [pri_531, pri_570], -0.2, 0.2)
    else:
        skipped_indices.append({"index": "pri", "reason": "Requires narrowband 531 nm and 570 nm reflectance bands"})

    swir_arr = band_array(swir_band)
    if nir_arr is not None and swir_arr is not None:
        ndmi_arr = calculate_ndmi(nir_arr, swir_arr)
        record_index("ndmi", ndmi_arr, "(NIR - SWIR) / (NIR + SWIR)", [nir_band, swir_band], -0.5, 0.7)
    else:
        skipped_indices.append({"index": "ndmi", "reason": "SWIR (~1610 nm) band not present in sensor spectrum"})

    w900 = band_array(wbi_900)
    w970 = band_array(wbi_970)
    if w900 is not None and w970 is not None:
        wbi_arr = np.clip(safe_divide(w900, w970), 0.5, 1.5)
        record_index("wbi", wbi_arr, "R900 / R970", [wbi_900, wbi_970], 0.85, 1.2, render_png=False)

    # Visual RGB & False-Color composites
    if red_arr is not None and green_arr is not None and blue_arr is not None:
        rgb_rgba = np.zeros((height, width, 4), dtype=np.uint8)
        rgb_rgba[..., 0] = percentile_stretch(red_arr)
        rgb_rgba[..., 1] = percentile_stretch(green_arr)
        rgb_rgba[..., 2] = percentile_stretch(blue_arr)
        rgb_rgba[..., 3] = np.where(valid_mask, 245, 0).astype(np.uint8)
        tc_path = run_dir / "true-color.png"
        _write_rgba_png(rgb_rgba, tc_path)
        tc_url = _relative_generated_url(str(tc_path))
        if tc_url:
            overlays["true_color"] = {"label": "True Color", "url": tc_url, "bounds": wgs84_bounds}

    if nir_arr is not None and red_arr is not None and green_arr is not None:
        cir_rgba = np.zeros((height, width, 4), dtype=np.uint8)
        cir_rgba[..., 0] = percentile_stretch(nir_arr)
        cir_rgba[..., 1] = percentile_stretch(red_arr)
        cir_rgba[..., 2] = percentile_stretch(green_arr)
        cir_rgba[..., 3] = np.where(valid_mask, 245, 0).astype(np.uint8)
        fc_path = run_dir / "false-color.png"
        _write_rgba_png(cir_rgba, fc_path)
        fc_url = _relative_generated_url(str(fc_path))
        if fc_url:
            overlays["false_color"] = {"label": "False Color (NIR-R-G)", "url": fc_url, "bounds": wgs84_bounds}

    # Unsupervised ML: PCA + K-Means + Isolation Forest across all spectral bands
    pixels = cube[:, valid_mask].T.astype(np.float32)
    scaler = StandardScaler()
    normalized = scaler.fit_transform(pixels)
    random_state = 42

    component_count = min(principal_components, normalized.shape[1], normalized.shape[0])
    pca = PCA(n_components=component_count, random_state=random_state)
    pca_scores = pca.fit_transform(normalized)

    effective_clusters = min(cluster_count, normalized.shape[0])
    kmeans = KMeans(n_clusters=effective_clusters, random_state=random_state, n_init=10)
    cluster_labels = kmeans.fit_predict(normalized)

    iso_forest = IsolationForest(n_estimators=100, contamination=contamination, random_state=random_state)
    anomaly_preds = iso_forest.fit_predict(normalized)
    anomaly_scores = -iso_forest.score_samples(normalized)
    anomaly_binary = (anomaly_preds == -1).astype(np.uint8)

    cluster_map = np.full((height, width), -1, dtype=np.int16)
    cluster_map[valid_mask] = cluster_labels
    anomaly_map = np.full((height, width), 0, dtype=np.uint8)
    anomaly_map[valid_mask] = anomaly_binary
    score_map = np.full((height, width), np.nan, dtype=np.float32)
    score_map[valid_mask] = anomaly_scores.astype(np.float32)

    cluster_tif = run_dir / "clusters.tif"
    anomaly_tif = run_dir / "anomalies.tif"
    with rasterio.open(cluster_tif, "w", **(profile | {"dtype": "int16", "nodata": -1})) as dst:
        dst.write(cluster_map, 1)
    with rasterio.open(anomaly_tif, "w", **(profile | {"dtype": "uint8", "nodata": 0})) as dst:
        dst.write(anomaly_map, 1)

    bg_band = nir_arr if nir_arr is not None else cube[0]
    anomaly_png = run_dir / "anomaly-preview.png"
    _render_anomaly_overlay(anomaly_map, valid_mask, bg_band, anomaly_png)
    anomaly_url = _relative_generated_url(str(anomaly_png))
    if anomaly_url:
        overlays["anomalies"] = {"label": "Spectral Anomalies", "url": anomaly_url, "bounds": wgs84_bounds}

    clusters_png = run_dir / "clusters-preview.png"
    _render_clusters_overlay(cluster_map, valid_mask, clusters_png)
    clusters_url = _relative_generated_url(str(clusters_png))
    if clusters_url:
        overlays["clusters"] = {"label": "Spectral Clusters", "url": clusters_url, "bounds": wgs84_bounds}

    # Spectral reflectance signature summary across bands
    healthy_mask = (ndvi_arr >= 0.5) & valid_mask if ndvi_arr is not None else None
    stressed_mask = (ndvi_arr < 0.4) & valid_mask if ndvi_arr is not None else None
    spectral_profile: list[dict[str, Any]] = []
    for idx, band_meta in enumerate(bands_info):
        band_vals = cube[idx][valid_mask]
        entry: dict[str, Any] = {
            "band": band_meta["name"],
            "wavelength_nm": band_meta.get("wavelength_nm"),
            "mean": float(np.mean(band_vals)),
            "median": float(np.median(band_vals)),
            "p25": float(np.percentile(band_vals, 25)),
            "p75": float(np.percentile(band_vals, 75)),
        }
        if healthy_mask is not None and np.any(healthy_mask):
            entry["healthy_canopy_mean"] = float(np.mean(cube[idx][healthy_mask]))
        if stressed_mask is not None and np.any(stressed_mask):
            entry["low_vigor_mean"] = float(np.mean(cube[idx][stressed_mask]))
        spectral_profile.append(entry)

    # Extract stress-zone GeoJSON polygons if NDVI is available and CRS can convert to metric or WGS84
    stress_zones: dict[str, Any] | None = None
    if ndvi_arr is not None and raster_crs is not None:
        try:
            smoothed_ndvi = ndimage.median_filter(
                np.nan_to_num(ndvi_arr, nan=0.0),
                size=3,
            )
            smoothed_ndvi[~np.isfinite(ndvi_arr)] = np.nan
            if raster_crs.is_projected:
                stress_zones = extract_stress_zones(
                    ndvi=smoothed_ndvi,
                    raster_transform=out_transform,
                    source_crs=raster_crs.to_string(),
                    low_threshold=0.4,
                    moderate_threshold=0.6,
                    minimum_area_m2=100.0,
                )
            else:
                # Reproject NDVI to local UTM for accurate metric area calculation
                lon_center = (wgs84_bounds[0][1] + wgs84_bounds[1][1]) / 2.0
                lat_center = (wgs84_bounds[0][0] + wgs84_bounds[1][0]) / 2.0
                utm_zone = int((lon_center + 180.0) // 6.0) + 1
                utm_epsg = f"EPSG:{32600 + utm_zone if lat_center >= 0 else 32700 + utm_zone}"
                dst_transform, dst_width, dst_height = calculate_default_transform(
                    raster_crs,
                    utm_epsg,
                    width,
                    height,
                    *rasterio.transform.array_bounds(height, width, out_transform),
                )
                utm_ndvi = np.full((dst_height, dst_width), np.nan, dtype=np.float32)
                reproject(
                    source=smoothed_ndvi,
                    destination=utm_ndvi,
                    src_transform=out_transform,
                    src_crs=raster_crs,
                    src_nodata=np.nan,
                    dst_transform=dst_transform,
                    dst_crs=utm_epsg,
                    dst_nodata=np.nan,
                    resampling=Resampling.bilinear,
                )
                stress_zones = extract_stress_zones(
                    ndvi=utm_ndvi,
                    raster_transform=dst_transform,
                    source_crs=utm_epsg,
                    low_threshold=0.4,
                    moderate_threshold=0.6,
                    minimum_area_m2=100.0,
                )
        except Exception as error:
            logger.warning("Stress zone extraction skipped: %s", error)

    # Scientifically cautious stress indicators (no fabricated diagnoses)
    indicators: list[dict[str, str]] = []
    ndvi_mean = indices_output.get("ndvi", {}).get("statistics", {}).get("mean")
    ndre_mean = indices_output.get("ndre", {}).get("statistics", {}).get("mean")
    ndwi_mean = indices_output.get("ndwi", {}).get("statistics", {}).get("mean")
    pri_mean = indices_output.get("pri", {}).get("statistics", {}).get("mean")
    anomaly_pct = float(np.mean(anomaly_binary) * 100.0)

    if ndvi_mean is not None and ndvi_mean < 0.4:
        indicators.append({
            "indicator": "Low canopy vigor (NDVI)",
            "severity": "elevated",
            "detail": f"Mean NDVI is {ndvi_mean:.3f} (< 0.40), indicating sparse cover or potential vegetation stress requiring field verification.",
        })
    if ndre_mean is not None and ndre_mean < 0.25:
        indicators.append({
            "indicator": "Low red-edge chlorophyll signal (NDRE)",
            "severity": "moderate",
            "detail": f"Mean NDRE is {ndre_mean:.3f} (< 0.25), consistent with lower foliar chlorophyll reflectance or early senescence; not a confirmed nutrient diagnosis.",
        })
    if ndwi_mean is not None and ndwi_mean < -0.35:
        indicators.append({
            "indicator": "Potential canopy moisture deficit indicator (NDWI)",
            "severity": "moderate",
            "detail": f"Mean NDWI is {ndwi_mean:.3f} (< -0.35), suggesting low surface/leaf water contrast; verify soil moisture and irrigation schedule on site.",
        })
    if pri_mean is not None and pri_mean < -0.05:
        indicators.append({
            "indicator": "Reduced photosynthetic light-use efficiency indicator (PRI)",
            "severity": "moderate",
            "detail": f"Mean PRI (531/570 nm) is {pri_mean:.3f}, which can reflect xanthophyll-cycle stress response or illumination geometry.",
        })
    if anomaly_pct >= 5.0:
        indicators.append({
            "indicator": "Elevated spatial spectral anomalies",
            "severity": "elevated",
            "detail": f"Isolation Forest flagged {anomaly_pct:.2f}% of pixels as spectral outliers relative to field baseline.",
        })
    if not indicators:
        indicators.append({
            "indicator": "Within typical spectral baseline",
            "severity": "low",
            "detail": "Computed spectral indices and anomaly rates did not trigger predefined stress indicator thresholds.",
        })

    cluster_counts = {
        str(cluster): int(np.sum(cluster_labels == cluster))
        for cluster in range(effective_clusters)
    }

    return {
        "run_id": run_id,
        "model_name": "Hyperspectral Spectral Indices + PCA + K-Means + Isolation Forest",
        "model_version": "hyperspectral-v2",
        "raster_metadata": {
            "width": width,
            "height": height,
            "band_count": metadata["band_count"],
            "crs": metadata["crs"],
            "resolution": metadata["resolution"],
            "wgs84_bounds": wgs84_bounds,
        },
        "valid_pixel_count": valid_pixel_count,
        "principal_component_count": int(component_count),
        "explained_variance_ratio": [float(v) for v in pca.explained_variance_ratio_],
        "cluster_count": effective_clusters,
        "cluster_counts": cluster_counts,
        "anomaly_pixel_count": int(np.sum(anomaly_binary)),
        "anomaly_percentage": anomaly_pct,
        "indices": indices_output,
        "skipped_indices": skipped_indices,
        "spectral_profile": spectral_profile,
        "overlays": overlays,
        "stress_zones": stress_zones,
        "indicators": indicators,
        "limitations": [
            "Spectral indices and unsupervised anomalies are potential stress indicators, not confirmed crop disease, pest, or nutrient deficiency diagnoses.",
            "Interpretation depends on crop type, growth stage, canopy closure, soil background, and atmospheric correction quality.",
            "Field scouting and agronomic sampling are required before applying inputs.",
        ],
    }


def compare_hyperspectral_rasters(
    earlier_ndvi_path: str,
    later_ndvi_path: str,
) -> dict[str, Any]:
    """Reproject and compare two processed NDVI (or index) GeoTIFFs over the same field."""
    with rasterio.open(earlier_ndvi_path) as earlier_ds, rasterio.open(later_ndvi_path) as later_ds:
        earlier_arr = earlier_ds.read(1).astype(np.float32)
        later_raw = later_ds.read(1).astype(np.float32)

        if (
            earlier_ds.crs == later_ds.crs
            and earlier_ds.transform == later_ds.transform
            and earlier_arr.shape == later_raw.shape
        ):
            later_aligned = later_raw
        else:
            later_aligned = np.full(earlier_arr.shape, np.nan, dtype=np.float32)
            reproject(
                source=later_raw,
                destination=later_aligned,
                src_transform=later_ds.transform,
                src_crs=later_ds.crs,
                src_nodata=np.nan,
                dst_transform=earlier_ds.transform,
                dst_crs=earlier_ds.crs,
                dst_nodata=np.nan,
                resampling=Resampling.bilinear,
            )

        diff = later_aligned - earlier_arr
        diff[~np.isfinite(diff)] = np.nan

        run_id = str(uuid.uuid4())
        run_dir = RASTER_DIR / run_id
        run_dir.mkdir(parents=True, exist_ok=True)
        diff_tif = run_dir / "hyperspectral_ndvi_difference.tif"
        diff_png = run_dir / "hyperspectral_ndvi_difference-preview.png"

        profile = earlier_ds.profile.copy()
        profile.update(driver="GTiff", count=1, dtype="float32", nodata=np.nan)
        with rasterio.open(diff_tif, "w", **profile) as dst:
            dst.write(diff, 1)

        _render_index_colormap(diff, -0.5, 0.5, diff_png)
        valid = diff[np.isfinite(diff)]
        wgs84_bounds = None
        if earlier_ds.crs is not None:
            lon_min, lat_min, lon_max, lat_max = transform_bounds(
                earlier_ds.crs,
                "EPSG:4326",
                *earlier_ds.bounds,
            )
            wgs84_bounds = [[lat_min, lon_min], [lat_max, lon_max]]

        return {
            "run_id": run_id,
            "output_path": str(diff_tif),
            "preview_url": _relative_generated_url(str(diff_png)),
            "bounds": wgs84_bounds,
            "statistics": index_statistics(diff),
            "percentage_pixels_increased": float(np.mean(valid > 0.05) * 100.0) if valid.size else None,
            "percentage_pixels_decreased": float(np.mean(valid < -0.05) * 100.0) if valid.size else None,
        }


def stack_single_band_rasters(
    band_entries: list[dict[str, Any]],
    output_path: Path,
) -> tuple[Path, list[dict[str, Any]]]:
    """
    Stack multiple single-band GeoTIFFs (e.g. Pixxel COG band files B005.tif..B129.tif)
    into a single aligned float32 hyperspectral cube GeoTIFF with band tags.
    """
    if len(band_entries) < 2:
        raise ValueError("At least two spectral band files are required to stack a hyperspectral cube")

    with rasterio.open(band_entries[0]["path"]) as ref:
        ref_crs = ref.crs
        ref_transform = ref.transform
        ref_width = ref.width
        ref_height = ref.height

    output_path.parent.mkdir(parents=True, exist_ok=True)
    profile = {
        "driver": "GTiff",
        "height": ref_height,
        "width": ref_width,
        "count": len(band_entries),
        "dtype": "float32",
        "crs": ref_crs,
        "transform": ref_transform,
        "nodata": np.nan,
    }
    normalized_meta: list[dict[str, Any]] = []
    with rasterio.open(output_path, "w", **profile) as dst:
        for idx, entry in enumerate(band_entries, start=1):
            with rasterio.open(entry["path"]) as src:
                arr = src.read(1).astype(np.float32)
                if src.nodata is not None:
                    arr[arr == np.float32(src.nodata)] = np.nan
                scale = float(entry.get("scale") if entry.get("scale") is not None else (src.scales[0] if src.scales else 1.0))
                offset = float(entry.get("offset") if entry.get("offset") is not None else (src.offsets[0] if src.offsets else 0.0))
                if scale != 1.0 or offset != 0.0:
                    arr = arr * np.float32(scale) + np.float32(offset)

                if src.crs == ref_crs and src.transform == ref_transform and src.width == ref_width and src.height == ref_height:
                    aligned = arr
                else:
                    aligned = np.full((ref_height, ref_width), np.nan, dtype=np.float32)
                    reproject(
                        source=arr,
                        destination=aligned,
                        src_transform=src.transform,
                        src_crs=src.crs,
                        src_nodata=np.nan,
                        dst_transform=ref_transform,
                        dst_crs=ref_crs,
                        dst_nodata=np.nan,
                        resampling=Resampling.bilinear,
                    )
                dst.write(aligned, idx)
                band_name = str(entry.get("name") or Path(entry["path"]).stem)
                dst.set_band_description(idx, band_name)
                wl = entry.get("wavelength_nm")
                if wl is not None:
                    dst.update_tags(idx, name=band_name, wavelength=str(wl))
                normalized_meta.append({
                    "name": band_name,
                    "wavelength_nm": wl,
                    "scale": 1.0,
                    "offset": 0.0,
                    "nodata": np.nan,
                })
    return output_path, normalized_meta
