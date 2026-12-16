import numpy as np
from PIL import Image

from app.services.vegetation_indices import (
    calculate_ndvi,
    calculate_ndre,
    calculate_ndmi,
    calculate_savi,
    calculate_evi,
    write_index_preview,
)


def test_ndvi_ndre_ndmi_and_savi_formulas() -> None:
    nir = np.array([0.8, 0.0], dtype=np.float32)
    red = np.array([0.2, 0.0], dtype=np.float32)

    assert np.isclose(calculate_ndvi(nir, red)[0], 0.6)
    assert np.isnan(calculate_ndvi(nir, red)[1])
    assert np.isclose(calculate_savi(nir, red, 0.5)[0], 0.6)
    assert np.isclose(calculate_ndre(nir, red)[0], 0.6)
    assert np.isclose(calculate_ndmi(nir, red)[0], 0.6)


def test_evi_uses_blue_band_and_returns_finite_value() -> None:
    nir = np.array([0.8], dtype=np.float32)
    red = np.array([0.2], dtype=np.float32)
    blue = np.array([0.1], dtype=np.float32)

    result = calculate_evi(nir, red, blue)

    assert np.isfinite(result[0])


def test_ndvi_preview_is_written_as_rgba_png(tmp_path) -> None:
    preview_path = write_index_preview(
        "ndvi",
        np.array([[-1.0, 0.0, 1.0]], dtype=np.float32),
    )

    with Image.open(preview_path) as preview:
        assert preview.mode == "RGBA"
        assert preview.size == (3, 1)
