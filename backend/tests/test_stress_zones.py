import numpy as np
from affine import Affine

from app.services.stress_zones import extract_stress_zones


def test_stress_zones_separate_high_and_moderate_ndvi() -> None:
    ndvi = np.array([
        [0.2, 0.2, 0.5],
        [0.2, 0.5, 0.8],
    ], dtype=np.float32)

    result = extract_stress_zones(
        ndvi,
        Affine.translation(78.0, 20.0) * Affine.scale(0.0001, -0.0001),
        "EPSG:4326",
        low_threshold=0.4,
        moderate_threshold=0.6,
        minimum_area_m2=0.0,
    )

    assert result["type"] == "FeatureCollection"
    severities = {feature["properties"]["severity"] for feature in result["features"]}
    assert "high" in severities
    assert "moderate" in severities
    assert "field verification" in result["limitations"][0] or "field verification required" in result["features"][0]["properties"]["interpretation"]
