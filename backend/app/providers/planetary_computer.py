from __future__ import annotations

import logging
import time
from typing import Any

import httpx
import pystac_client

from app.providers.base import SatelliteProvider


logger = logging.getLogger("app.providers.planetary_computer")

SUPPORTED_COLLECTIONS = [
    "sentinel-2-l2a",
    "landsat-c2-l2",
    "hls2-s30",
    "hls2-l30",
]

_SAS_SIGN_URL = "https://planetarycomputer.microsoft.com/api/sas/v1/sign"
_SAS_CACHE: dict[str, tuple[float, str]] = {}
_SAS_TTL_SECONDS = 600.0


class PlanetaryComputerProvider(SatelliteProvider):
    name = "planetary-computer"
    default_collection = "sentinel-2-l2a"

    def __init__(self, stac_url: str = "https://planetarycomputer.microsoft.com/api/stac/v1") -> None:
        self.stac_url = stac_url

    async def check_availability(self) -> bool:
        try:
            pystac_client.Client.open(self.stac_url)
            return True
        except Exception:
            return False

    async def sign_href(self, href: str) -> str:
        if not href.startswith("http"):
            return href
        cached = _SAS_CACHE.get(href)
        if cached and time.monotonic() < cached[0]:
            return cached[1]
        try:
            async with httpx.AsyncClient(timeout=15.0) as client:
                response = await client.get(_SAS_SIGN_URL, params={"href": href})
            if response.status_code == 200:
                signed = response.json().get("href") or href
                _SAS_CACHE[href] = (time.monotonic() + _SAS_TTL_SECONDS, signed)
                return signed
        except httpx.HTTPError as error:
            logger.warning("Planetary Computer SAS sign failed: %s", type(error).__name__)
        return href

    async def search_scenes(
        self,
        geometry: dict[str, Any],
        datetime: str,
        max_cloud_coverage: float = 20.0,
        *,
        collections: list[str] | None = None,
        limit: int = 20,
    ) -> list[dict[str, Any]]:
        target_collections = collections or [self.default_collection]
        catalog = pystac_client.Client.open(self.stac_url)
        search = catalog.search(
            collections=target_collections,
            intersects=geometry,
            datetime=datetime,
            query={"eo:cloud_cover": {"lt": max_cloud_coverage}},
            limit=limit,
        )

        scenes: list[dict[str, Any]] = []
        for item in search.items():
            properties = item.properties
            preview_asset = next(
                (
                    item.assets[name]
                    for name in ("rendered_preview", "preview", "thumbnail", "visual")
                    if name in item.assets
                ),
                None,
            )
            preview_url = await self.sign_href(preview_asset.href) if preview_asset else None
            assets = {
                key: {
                    "href": asset.href,
                    "title": asset.title,
                    "media_type": asset.media_type,
                    "roles": asset.roles,
                    "raster_bands": asset.extra_fields.get("raster:bands"),
                }
                for key, asset in item.assets.items()
            }
            scenes.append({
                "scene_id": item.id,
                "provider": self.name,
                "collection": item.collection_id or target_collections[0],
                "acquisition_date": properties.get("datetime"),
                "cloud_coverage": properties.get("eo:cloud_cover"),
                "geometry": item.geometry,
                "bbox": item.bbox,
                "crs": properties.get("proj:epsg") or properties.get("proj:code"),
                "spatial_resolution": properties.get("gsd"),
                "platform": properties.get("platform"),
                "available_bands": sorted(assets),
                "assets": assets,
                "preview_url": preview_url,
                "metadata": {
                    "platform": properties.get("platform"),
                    "instrument": properties.get("instruments"),
                    "sun_elevation": properties.get("view:sun_elevation"),
                    "collection": item.collection_id,
                },
            })
        return scenes

    async def get_scene_metadata(
        self,
        scene_id: str,
        collection: str | None = None,
    ) -> dict[str, Any] | None:
        catalog = pystac_client.Client.open(self.stac_url)
        collections_to_search = [collection] if collection else SUPPORTED_COLLECTIONS
        search = catalog.search(
            collections=collections_to_search,
            ids=[scene_id],
            max_items=1,
        )
        items = list(search.items())
        if not items:
            return None
        item = items[0]
        properties = item.properties
        return {
            "scene_id": item.id,
            "provider": self.name,
            "collection": item.collection_id,
            "acquisition_date": properties.get("datetime"),
            "cloud_coverage": properties.get("eo:cloud_cover"),
            "geometry": item.geometry,
            "bbox": item.bbox,
            "crs": properties.get("proj:epsg") or properties.get("proj:code"),
            "spatial_resolution": properties.get("gsd"),
            "available_bands": sorted(item.assets),
            "assets": {
                key: {
                    "href": asset.href,
                    "title": asset.title,
                    "media_type": asset.media_type,
                    "roles": asset.roles,
                    "raster_bands": asset.extra_fields.get("raster:bands"),
                }
                for key, asset in item.assets.items()
            },
            "metadata": dict(properties),
        }

    def resolve_band_key(self, collection: str | None, assets: dict[str, Any], common_name: str) -> str:
        norm = common_name.lower()
        col = (collection or "").lower()

        if col == "hls2-l30":
            mapping = {
                "blue": ["B02"],
                "green": ["B03"],
                "red": ["B04"],
                "nir": ["B05"],
                "nir_narrow": ["B05"],
                "swir": ["B06"],
                "swir_1": ["B06"],
                "swir_2": ["B07"],
            }
        elif col == "landsat-c2-l2":
            mapping = {
                "blue": ["blue"],
                "green": ["green"],
                "red": ["red"],
                "nir": ["nir08"],
                "nir_narrow": ["nir08"],
                "swir": ["swir16"],
                "swir_1": ["swir16"],
                "swir_2": ["swir22"],
            }
        else:
            # sentinel-2-l2a and hls2-s30
            mapping = {
                "blue": ["B02", "blue"],
                "green": ["B03", "green"],
                "red": ["B04", "red"],
                "red_edge": ["B05", "rededge1"],
                "red_edge_1": ["B05", "rededge1"],
                "nir": ["B08", "nir"],
                "nir_narrow": ["B8A", "nir08"],
                "swir": ["B11", "swir16"],
                "swir_1": ["B11", "swir16"],
                "swir_2": ["B12", "swir22"],
            }

        for candidate in mapping.get(norm, [norm]):
            if candidate in assets:
                return candidate
        raise KeyError(
            f"Band '{common_name}' is unavailable for collection '{collection}'. Available assets: {', '.join(sorted(assets))}"
        )

    async def resolve_signed_bands(
        self,
        scene: dict[str, Any],
        required_bands: list[str],
    ) -> list[tuple[str, str, float, float]]:
        assets = scene.get("assets", {})
        collection = scene.get("collection")
        resolved: list[tuple[str, str, float, float]] = []
        for common_name in required_bands:
            asset_key = self.resolve_band_key(collection, assets, common_name)
            asset = assets[asset_key]
            signed_href = await self.sign_href(asset["href"])
            raster_bands = asset.get("raster_bands") or []
            first_band = raster_bands[0] if raster_bands else {}
            scale = float(first_band.get("scale", 1.0))
            offset = float(first_band.get("offset", 0.0))
            resolved.append((common_name, signed_href, scale, offset))
        return resolved
