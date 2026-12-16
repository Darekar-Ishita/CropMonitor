import numpy as np

from app.services.image_composites import percentile_stretch


def test_percentile_stretch_outputs_uint8_visual_values() -> None:
    source = np.array([[0.1, 0.2, np.nan], [0.3, 0.4, 0.5]], dtype=np.float32)

    stretched = percentile_stretch(source)

    assert stretched.dtype == np.uint8
    assert stretched.shape == source.shape
    assert stretched.min() >= 0
    assert stretched.max() <= 255
