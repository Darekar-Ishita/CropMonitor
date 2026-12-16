import json

from fastapi.testclient import TestClient
import numpy as np
import rasterio
from rasterio.transform import from_origin

from app.main import app
from app.services.hyperspectral import (
    analyze_hyperspectral_raster,
    compare_hyperspectral_rasters,
    parse_envi_header,
    process_hyperspectral_scene,
)


client = TestClient(app)


def _write_vnir_cube(path, *, scale: float = 1.0, offset: float = 0.0, nir_boost: float = 0.0) -> None:
    wavelengths = [480.0, 531.0, 555.0, 570.0, 665.0, 715.0, 855.0]
    height, width = 32, 32
    rng = np.random.default_rng(42)

    # Create spatial gradient from stressed (low NIR, higher Red) to healthy (high NIR, low Red)
    cube = np.zeros((len(wavelengths), height, width), dtype=np.float32)
    base_values = [0.05, 0.08, 0.11, 0.10, 0.09, 0.22, 0.42 + nir_boost]
    for b_idx, base in enumerate(base_values):
        band = np.full((height, width), base, dtype=np.float32) + rng.normal(0.0, 0.01, (height, width)).astype(np.float32)
        if b_idx == 6:  # NIR lower in top-left quadrant to simulate low-vigor patch
            band[:12, :12] = 0.14
        if b_idx == 4:  # Red slightly higher in top-left quadrant
            band[:12, :12] = 0.15
        cube[b_idx] = band

    raw = (cube / scale).astype(np.float32) if scale != 1.0 else cube
    profile = {
        "driver": "GTiff",
        "height": height,
        "width": width,
        "count": len(wavelengths),
        "dtype": "float32",
        "crs": "EPSG:32644",
        "transform": from_origin(300000.0, 1900000.0, 5.0, 5.0),
    }
    with rasterio.open(path, "w", **profile) as dst:
        dst.write(raw)
        if scale != 1.0 or offset != 0.0:
            dst.scales = tuple([scale] * len(wavelengths))
            dst.offsets = tuple([offset] * len(wavelengths))
        for idx, wl in enumerate(wavelengths, start=1):
            dst.set_band_description(idx, f"B{idx:03d}")
            dst.update_tags(idx, name=f"B{idx:03d}", wavelength=str(wl))


def test_hyperspectral_pca_anomaly_analysis(tmp_path) -> None:
    raster_path = tmp_path / "hyperspectral.tif"
    profile = {
        "driver": "GTiff",
        "height": 20,
        "width": 20,
        "count": 5,
        "dtype": "float32",
        "crs": "EPSG:4326",
        "transform": from_origin(78.0, 20.0, 0.001, 0.001),
    }
    rng = np.random.default_rng(42)
    data = rng.normal(0.5, 0.05, (5, 20, 20)).astype(np.float32)
    with rasterio.open(raster_path, "w", **profile) as raster:
        raster.write(data)

    result = analyze_hyperspectral_raster(
        str(raster_path),
        principal_components=3,
        contamination=0.1,
    )

    assert result["band_count"] == 5
    assert result["valid_pixel_count"] == 400
    assert result["principal_component_count"] == 3
    assert len(result["explained_variance_ratio"]) == 3


def test_parse_envi_header_extracts_wavelengths(tmp_path) -> None:
    hdr = tmp_path / "cube.hdr"
    hdr.write_text(
        "ENVI\nwavelength units = Nanometers\n"
        "band names = { B001, B002, B003 }\n"
        "wavelength = { 480.5, 665.0, 855.2 }\n",
        encoding="utf-8",
    )
    parsed = parse_envi_header(hdr)
    assert parsed["band_names"] == ["B001", "B002", "B003"]
    assert parsed["wavelengths_nm"] == [480.5, 665.0, 855.2]


def test_process_hyperspectral_scene_computes_indices_overlays_and_comparison(tmp_path) -> None:
    tif1 = tmp_path / "firefly_t1.tif"
    tif2 = tmp_path / "firefly_t2.tif"
    _write_vnir_cube(tif1, scale=0.00002, nir_boost=0.0)
    _write_vnir_cube(tif2, scale=0.00002, nir_boost=0.12)

    res1 = process_hyperspectral_scene(str(tif1), principal_components=3, cluster_count=4, contamination=0.05)
    assert res1["raster_metadata"]["band_count"] == 7
    assert "ndvi" in res1["indices"]
    assert "ndre" in res1["indices"]
    assert "ndwi" in res1["indices"]
    assert "pri" in res1["indices"]
    assert any(item["index"] == "ndmi" for item in res1["skipped_indices"])
    assert len(res1["spectral_profile"]) == 7
    assert "true_color" in res1["overlays"]
    assert "ndvi" in res1["overlays"]
    assert "anomalies" in res1["overlays"]
    assert res1["stress_zones"] is not None

    res2 = process_hyperspectral_scene(str(tif2), principal_components=3, cluster_count=4, contamination=0.05)
    comp = compare_hyperspectral_rasters(
        res1["indices"]["ndvi"]["output_path"],
        res2["indices"]["ndvi"]["output_path"],
    )
    assert comp["statistics"]["mean"] is not None
    assert comp["statistics"]["mean"] > 0.0


def test_hyperspectral_process_endpoint_handles_upload_and_bad_geometry(tmp_path) -> None:
    tif = tmp_path / "upload_cube.tif"
    _write_vnir_cube(tif, scale=1.0)

    with open(tif, "rb") as handle:
        resp = client.post(
            "/api/hyperspectral/process",
            files={"file": ("upload_cube.tif", handle, "image/tiff")},
            data={
                "principal_components": "3",
                "cluster_count": "3",
                "contamination": "0.05",
            },
        )
    assert resp.status_code == 200
    body = resp.json()
    assert body["raster_metadata"]["band_count"] == 7
    assert "ndvi" in body["indices"]

    # Non-overlapping farm geometry should return 422 cleanly
    non_overlapping_poly = json.dumps({
        "type": "Polygon",
        "coordinates": [[[0.0, 0.0], [0.1, 0.0], [0.1, 0.1], [0.0, 0.1], [0.0, 0.0]]],
    })
    with open(tif, "rb") as handle:
        resp_bad = client.post(
            "/api/hyperspectral/process",
            files={"file": ("upload_cube.tif", handle, "image/tiff")},
            data={"geometry_json": non_overlapping_poly},
        )
    assert resp_bad.status_code == 422
    assert "overlap" in resp_bad.json()["detail"].lower()
