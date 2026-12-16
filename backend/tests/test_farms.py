from unittest.mock import AsyncMock

import numpy as np
import rasterio
from fastapi.testclient import TestClient
from rasterio.transform import from_origin

from app.db.database import init_db
from app.main import app


client = TestClient(app)
init_db()


def test_farm_crud() -> None:
    payload = {
        "name": "Test Farm",
        "crop_type": "Wheat",
        "geometry": {
            "type": "Polygon",
            "coordinates": [[[78.0, 20.0], [78.1, 20.0], [78.1, 20.1], [78.0, 20.1], [78.0, 20.0]]],
        },
        "area_hectares": 125.5,
    }

    created = client.post("/api/farms", json=payload)
    assert created.status_code == 201
    farm_id = created.json()["id"]

    listed = client.get("/api/farms")
    assert listed.status_code == 200
    assert any(farm["id"] == farm_id for farm in listed.json())

    updated = client.patch(f"/api/farms/{farm_id}", json={"crop_type": "Rice"})
    assert updated.status_code == 200
    assert updated.json()["crop_type"] == "Rice"

    deleted = client.delete(f"/api/farms/{farm_id}")
    assert deleted.status_code == 204

    missing = client.get(f"/api/farms/{farm_id}")
    assert missing.status_code == 404


def test_farm_boundary_requires_four_distinct_points(monkeypatch) -> None:
    monkeypatch.setattr("app.api.routes.farms._supabase_ready", lambda: False)
    response = client.post(
        "/api/farms",
        json={
            "name": "Triangle",
            "crop_type": "Wheat",
            "geometry": {
                "type": "Polygon",
                "coordinates": [[[78.0, 20.0], [78.1, 20.0], [78.1, 20.1], [78.0, 20.0]]],
            },
            "area_hectares": 10,
        },
    )

    assert response.status_code == 422
    assert "at least four boundary points" in response.text


def test_farm_imagery_history_is_persisted_and_deduplicated(monkeypatch) -> None:
    monkeypatch.setattr("app.api.routes.farms._supabase_ready", lambda: False)
    created = client.post(
        "/api/farms",
        json={
            "name": "History Farm",
            "crop_type": "Rice",
            "geometry": {
                "type": "Polygon",
                "coordinates": [[[78.0, 20.0], [78.1, 20.0], [78.1, 20.1], [78.0, 20.1], [78.0, 20.0]]],
            },
            "area_hectares": 10,
        },
    )
    farm_id = created.json()["id"]
    payload = {
        "scenes": [{
            "provider": "earth-search",
            "scene_id": "history-test-scene",
            "collection": "sentinel-2-l2a",
            "acquisition_date": "2025-12-10",
            "cloud_coverage": 4.5,
            "preview_url": "https://example.test/preview.png",
            "assets": {"thumbnail": {"href": "https://example.test/preview.png"}},
        }],
    }

    first_save = client.post(f"/api/farms/{farm_id}/imagery", json=payload)
    second_save = client.post(f"/api/farms/{farm_id}/imagery", json=payload)
    history = client.get(f"/api/farms/{farm_id}/imagery")

    assert first_save.status_code == 201
    assert second_save.status_code == 201
    assert history.status_code == 200
    assert len(history.json()) == 1
    assert history.json()[0]["scene_id"] == "history-test-scene"

    client.delete(f"/api/farms/{farm_id}")


def test_dashboard_returns_database_metrics() -> None:
    response = client.get("/api/dashboard")

    assert response.status_code == 200
    assert isinstance(response.json()["farm_count"], int)
    assert "analyzed_area_hectares" in response.json()
    assert isinstance(response.json()["recent_analyses"], list)


def test_farm_ndvi_analysis_uses_and_persists_real_scene_results(monkeypatch, tmp_path) -> None:
    monkeypatch.setattr("app.api.routes.farms._supabase_ready", lambda: False)
    monkeypatch.setattr("app.api.routes.analysis.RASTER_DIR", tmp_path)
    ndvi_path = tmp_path / "ndvi.tif"
    with rasterio.open(
        ndvi_path,
        "w",
        driver="GTiff",
        height=2,
        width=2,
        count=1,
        dtype="float32",
        crs="EPSG:32644",
        transform=from_origin(500000, 2200000, 10, 10),
    ) as raster:
        raster.write(np.array([[0.2, 0.2], [0.8, 0.8]], dtype=np.float32), 1)
    monkeypatch.setattr(
        "app.api.routes.analysis.EarthSearchProvider.get_scene_metadata",
        AsyncMock(return_value={
            "scene_id": "analysis-test-scene",
            "provider": "earth-search",
            "collection": "sentinel-2-l2a",
            "acquisition_date": "2025-12-10T00:00:00Z",
            "cloud_coverage": 3.0,
            "geometry": None,
            "assets": {},
            "metadata": {},
        }),
    )
    monkeypatch.setattr(
        "app.api.routes.analysis.calculate_earth_search_indices",
        AsyncMock(return_value={
            "indices": {
                "ndvi": {
                    "statistics": {"mean": 0.42, "valid_pixel_count": 5},
                    "output_path": str(ndvi_path),
                    "preview_path": str(tmp_path / "ndvi.png"),
                    "formula": "(NIR - Red) / (NIR + Red)",
                },
            },
        }),
    )
    created = client.post(
        "/api/farms",
        json={
            "name": "Analysis Farm",
            "crop_type": "Wheat",
            "geometry": {
                "type": "Polygon",
                "coordinates": [[[78.0, 20.0], [78.1, 20.0], [78.1, 20.1], [78.0, 20.1], [78.0, 20.0]]],
            },
            "area_hectares": 10,
        },
    )
    farm_id = created.json()["id"]

    response = client.post(
        f"/api/farms/{farm_id}/analyses/ndvi",
        json={"scene_id": "analysis-test-scene"},
    )
    history = client.get("/api/dashboard")

    assert response.status_code == 200
    assert response.json()["statistics"]["mean"] == 0.42
    assert response.json()["preview_url"].startswith("/generated/")
    assert response.json()["stress_zone_count"] == 1
    assert any(item["farm_id"] == farm_id for item in history.json()["recent_analyses"])

    client.delete(f"/api/farms/{farm_id}")
