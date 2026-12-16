import hashlib
import json
from pathlib import Path
from typing import Any
import uuid

import numpy as np
from PIL import Image, ImageDraw
import rasterio
from rasterio.windows import from_bounds
from rasterio.warp import transform_bounds, transform_geom

from app.core.config import RASTER_DIR
from app.services.raster_processing import read_clipped_reflectance


def percentile_stretch(image: np.ndarray, lower_percentile: float = 2.0, upper_percentile: float = 98.0) -> np.ndarray:
    valid = image[np.isfinite(image)]
    if valid.size == 0:
        return np.zeros(image.shape, dtype=np.uint8)
    lower, upper = np.percentile(valid, [lower_percentile, upper_percentile])
    if upper <= lower:
        stretched = np.zeros(image.shape, dtype=np.float32)
    else:
        stretched = (image - lower) / (upper - lower)
    stretched = np.nan_to_num(stretched, nan=0.0, posinf=1.0, neginf=0.0)
    stretched = np.clip(stretched * 255.0, 0, 255)
    return stretched.astype(np.uint8)


def create_visual_composite(
    band_files: dict[str, str],
    band_scales: dict[str, tuple[float, float]],
    geometry: dict,
    mode: str,
) -> dict:
    selection = (
        ("red", "green", "blue")
        if mode == "true-color"
        else ("nir", "red", "green")
    )
    arrays: list[np.ndarray] = []
    profile = None
    for band_name in selection:
        scale, offset = band_scales[band_name]
        data, profile = read_clipped_reflectance(
            band_files[band_name],
            geometry,
            scale,
            offset,
        )
        arrays.append(percentile_stretch(data))

    run_directory = RASTER_DIR / str(uuid.uuid4())
    run_directory.mkdir(parents=True, exist_ok=True)
    rgb = np.dstack(arrays)
    output_path = run_directory / f"{mode}.png"
    Image.fromarray(rgb, mode="RGB").save(output_path)

    return {
        "mode": mode,
        "bands": list(selection),
        "width": profile["width"] if profile else rgb.shape[1],
        "height": profile["height"] if profile else rgb.shape[0],
        "crs": profile["crs"].to_string() if profile and profile["crs"] else None,
        "output_path": str(output_path),
        "visual_only": True,
    }


def _geom_ring_bounds(coords: list[Any]) -> tuple[float, float, float, float]:
    xs: list[float] = []
    ys: list[float] = []
    for pt in coords:
        if isinstance(pt[0], (int, float)):
            xs.append(float(pt[0]))
            ys.append(float(pt[1]))
        else:
            x0, y0, x1, y1 = _geom_ring_bounds(pt)
            xs.extend([x0, x1])
            ys.extend([y0, y1])
    return min(xs), min(ys), max(xs), max(ys)


def create_farm_cropped_preview(
    *,
    provider_name: str,
    scene_id: str,
    geometry: dict[str, Any],
    visual_href: str | None = None,
    rgb_bands: dict[str, tuple[str, float, float]] | None = None,
) -> dict[str, Any]:
    """
    Create and cache a farm-cropped true-color satellite preview PNG for a scene.
    Reads only the tight COG window covering the farm boundary (+ small local context),
    highlights the selected farm polygon, and returns the preview URL + WGS84 bounds.
    """
    preview_dir = RASTER_DIR / "previews"
    preview_dir.mkdir(parents=True, exist_ok=True)

    digest = hashlib.sha256(
        f"{provider_name}|{scene_id}|{json.dumps(geometry, sort_keys=True)}".encode("utf-8")
    ).hexdigest()[:24]
    out_png = preview_dir / f"{digest}.png"
    out_meta = preview_dir / f"{digest}.json"
    preview_url = f"/generated/previews/{digest}.png"

    if out_png.exists() and out_meta.exists():
        meta = json.loads(out_meta.read_text(encoding="utf-8"))
        return {"preview_url": preview_url, "bounds": meta["bounds"], "cached": True}

    def compute_window_and_polygon(src: rasterio.DatasetReader) -> tuple[rasterio.windows.Window, list[list[tuple[float, float]]], list[list[float]]]:
        geom_in_crs = transform_geom("EPSG:4326", src.crs, geometry)
        min_x, min_y, max_x, max_y = _geom_ring_bounds(geom_in_crs["coordinates"])
        span_x = max_x - min_x
        span_y = max_y - min_y
        pad = max(120.0, max(span_x, span_y) * 0.8) if (src.crs and src.crs.is_projected) else max(0.0012, max(span_x, span_y) * 0.8)
        win_left = max(src.bounds.left, min_x - pad)
        win_bottom = max(src.bounds.bottom, min_y - pad)
        win_right = min(src.bounds.right, max_x + pad)
        win_top = min(src.bounds.top, max_y + pad)
        if win_right <= win_left or win_top <= win_bottom:
            raise ValueError("Farm boundary does not overlap this satellite scene")

        window = from_bounds(win_left, win_bottom, win_right, win_top, src.transform).round_offsets().round_lengths()
        if window.width < 1 or window.height < 1:
            raise ValueError("Farm boundary falls outside this satellite scene window")
        win_transform = src.window_transform(window)
        lon_min, lat_min, lon_max, lat_max = transform_bounds(
            src.crs,
            "EPSG:4326",
            *rasterio.windows.bounds(window, src.transform),
        )
        wgs84_bounds = [[lat_min, lon_min], [lat_max, lon_max]]

        rings_raw = geom_in_crs["coordinates"]
        if geom_in_crs["type"] == "MultiPolygon":
            rings_raw = [poly[0] for poly in rings_raw]
        inv = ~win_transform
        pixel_rings: list[list[tuple[float, float]]] = []
        for ring in rings_raw[:1] if geom_in_crs["type"] == "Polygon" else rings_raw:
            pts = []
            for x, y in ring:
                col, row = inv @ (float(x), float(y))
                pts.append((col, row))
            pixel_rings.append(pts)
        return window, pixel_rings, wgs84_bounds

    if visual_href:
        with rasterio.open(visual_href) as src:
            window, pixel_rings, wgs84_bounds = compute_window_and_polygon(src)
            band_indices = [1, 2, 3] if src.count >= 3 else [1, 1, 1]
            arr = src.read(band_indices, window=window)
            if arr.dtype != np.uint8:
                rgb = np.dstack([percentile_stretch(arr[i].astype(np.float32)) for i in range(3)])
            else:
                rgb = np.transpose(arr, (1, 2, 0))
    elif rgb_bands and all(k in rgb_bands for k in ("red", "green", "blue")):
        red_href, red_scale, red_offset = rgb_bands["red"]
        with rasterio.open(red_href) as ref:
            window, pixel_rings, wgs84_bounds = compute_window_and_polygon(ref)
            ref_crs = ref.crs
            ref_bounds = rasterio.windows.bounds(window, ref.transform)

        channels: list[np.ndarray] = []
        for band_name in ("red", "green", "blue"):
            href, scale, offset = rgb_bands[band_name]
            with rasterio.open(href) as band_src:
                if band_src.crs == ref_crs:
                    b_win = from_bounds(*ref_bounds, band_src.transform).round_offsets().round_lengths()
                    data = band_src.read(1, window=b_win).astype(np.float32)
                else:
                    left, bottom, right, top = transform_bounds(ref_crs, band_src.crs, *ref_bounds)
                    b_win = from_bounds(left, bottom, right, top, band_src.transform).round_offsets().round_lengths()
                    data = band_src.read(1, window=b_win).astype(np.float32)
                if band_src.nodata is not None:
                    data[data == band_src.nodata] = np.nan
                data = data * np.float32(scale) + np.float32(offset)
                channels.append(percentile_stretch(data))
        min_h = min(c.shape[0] for c in channels)
        min_w = min(c.shape[1] for c in channels)
        rgb = np.dstack([c[:min_h, :min_w] for c in channels])
    else:
        raise ValueError("Scene has neither a visual TCI asset nor red/green/blue bands")

    src_h, src_w = rgb.shape[:2]
    target_long = 420
    scale_factor = max(1.0, target_long / max(src_w, src_h, 1))
    dst_w = max(1, int(round(src_w * scale_factor)))
    dst_h = max(1, int(round(src_h * scale_factor)))

    base_img = Image.fromarray(rgb, mode="RGB").resize((dst_w, dst_h), Image.Resampling.BILINEAR).convert("RGBA")

    # Slightly dim outside the farm boundary so the selected farm stands out clearly
    mask_img = Image.new("L", (dst_w, dst_h), 0)
    mask_draw = ImageDraw.Draw(mask_img)
    scaled_rings = [
        [(px * (dst_w / max(src_w, 1)), py * (dst_h / max(src_h, 1))) for px, py in ring]
        for ring in pixel_rings
    ]
    for ring in scaled_rings:
        if len(ring) >= 3:
            mask_draw.polygon(ring, fill=255)

    dim_overlay = Image.new("RGBA", (dst_w, dst_h), (8, 22, 14, 95))
    inverse_mask = Image.eval(mask_img, lambda v: 255 - v)
    base_img.paste(dim_overlay, (0, 0), inverse_mask)

    draw = ImageDraw.Draw(base_img)
    for ring in scaled_rings:
        if len(ring) >= 2:
            draw.line(ring + ([ring[0]] if ring[0] != ring[-1] else []), fill=(74, 222, 128, 255), width=3)

    base_img.convert("RGB").save(out_png)
    out_meta.write_text(json.dumps({"bounds": wgs84_bounds}), encoding="utf-8")
    return {"preview_url": preview_url, "bounds": wgs84_bounds, "cached": False}
