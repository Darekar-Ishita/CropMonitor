from types import SimpleNamespace
from unittest.mock import patch

from fastapi.testclient import TestClient

from app.main import app
from app.providers.earth_search import EarthSearchProvider


client = TestClient(app)


def test_provider_status_lists_optional_integrations() -> None:
    with patch.object(EarthSearchProvider, "check_availability", return_value=True):
        response = client.get("/api/providers")

    assert response.status_code == 200
    providers = response.json()["providers"]
    provider_ids = [item["id"] for item in providers]
    assert provider_ids[0] == "earth-search"
    assert "sentinel-hub" in provider_ids
    assert "planetary-computer" in provider_ids
    assert "pixxel" not in provider_ids


def test_search_endpoint_returns_provider_error_for_unavailable_service() -> None:
    with patch.object(EarthSearchProvider, "search_scenes", side_effect=RuntimeError("network unavailable")):
        response = client.post(
            "/api/providers/earth-search/search",
            json={
                "geometry": {
                    "type": "Polygon",
                    "coordinates": [[[78.0, 20.0], [78.1, 20.0], [78.1, 20.1], [78.0, 20.1], [78.0, 20.0]]],
                },
                "start_date": "2025-12-01",
                "end_date": "2025-12-31",
                "max_cloud_coverage": 20,
                "limit": 10,
            },
        )

    assert response.status_code == 502
    assert "Earth Search STAC is unavailable" in response.json()["detail"]


def test_search_request_rejects_invalid_date_range() -> None:
    response = client.post(
        "/api/providers/earth-search/search",
        json={
            "geometry": {"type": "Point", "coordinates": [78.0, 20.0]},
            "start_date": "2025-12-31",
            "end_date": "2025-12-01",
            "max_cloud_coverage": 20,
        },
    )
    assert response.status_code == 422


def test_band_aliases_support_earth_search_asset_names() -> None:
    provider = EarthSearchProvider("https://earth-search.aws.element84.com/v1")
    red_asset = SimpleNamespace(href="https://example.test/B04.tif")
    item = SimpleNamespace(assets={"red": red_asset, "nir": SimpleNamespace(href="https://example.test/B08.tif")})

    assert provider.resolve_band_asset(item, "red") is red_asset
    assert provider.resolve_band_asset(item, "B04") is red_asset
