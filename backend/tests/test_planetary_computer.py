from unittest.mock import patch

from fastapi.testclient import TestClient

from app.main import app
from app.providers.planetary_computer import PlanetaryComputerProvider


client = TestClient(app)


def test_planetary_computer_resolves_s2_landsat_and_hls_bands() -> None:
    provider = PlanetaryComputerProvider()

    assert provider.resolve_band_key("sentinel-2-l2a", {"B04": {}, "B08": {}}, "red") == "B04"
    assert provider.resolve_band_key("sentinel-2-l2a", {"B04": {}, "B08": {}}, "nir") == "B08"
    assert provider.resolve_band_key("landsat-c2-l2", {"red": {}, "nir08": {}}, "red") == "red"
    assert provider.resolve_band_key("landsat-c2-l2", {"red": {}, "nir08": {}}, "nir") == "nir08"
    assert provider.resolve_band_key("hls2-l30", {"B04": {}, "B05": {}}, "nir") == "B05"


def test_planetary_computer_search_rejects_invalid_dates() -> None:
    resp = client.post(
        "/api/providers/planetary-computer/search",
        json={
            "geometry": {"type": "Point", "coordinates": [78.0, 20.0]},
            "start_date": "2026-12-31",
            "end_date": "2026-12-01",
            "max_cloud_coverage": 20,
        },
    )
    assert resp.status_code == 422


def test_planetary_computer_search_handles_upstream_failure() -> None:
    with patch.object(PlanetaryComputerProvider, "search_scenes", side_effect=RuntimeError("stac offline")):
        resp = client.post(
            "/api/providers/planetary-computer/search",
            json={
                "geometry": {
                    "type": "Polygon",
                    "coordinates": [[[78.0, 20.0], [78.1, 20.0], [78.1, 20.1], [78.0, 20.1], [78.0, 20.0]]],
                },
                "start_date": "2026-10-01",
                "end_date": "2026-12-01",
                "max_cloud_coverage": 20,
                "collections": ["landsat-c2-l2"],
            },
        )
    assert resp.status_code == 502
    assert "Planetary Computer STAC is unavailable" in resp.json()["detail"]
