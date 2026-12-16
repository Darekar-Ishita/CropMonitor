from typing import Any

import pystac_client
import rasterio

from app.providers.base import SatelliteProvider


class EarthSearchProvider(SatelliteProvider):
    name = "earth-search"
    collection = "sentinel-2-l2a"

    def __init__(self, stac_url: str) -> None:
        self.stac_url = stac_url
        self.band_aliases = {
            "blue": "B02",
            "green": "B03",
            "red": "B04",
            "red_edge_1": "B05",
            "nir": "B08",
            "nir_narrow": "B8A",
            "swir_1": "B11",
            "swir_2": "B12",
        }

    def resolve_band_asset(self, item: Any, band: str) -> Any:
        normalized_band = band.lower()
        if normalized_band in item.assets:
            return item.assets[normalized_band]

        asset_key = self.band_aliases.get(normalized_band, normalized_band)
        if asset_key in item.assets:
            return item.assets[asset_key]

        for earth_key, physical_key in self.band_aliases.items():
            if normalized_band.upper() == physical_key.upper() and earth_key in item.assets:
                return item.assets[earth_key]

        earth_search_aliases = {
            "nir_narrow": "nir08",
            "swir_1": "swir16",
            "swir_2": "swir22",
        }
        earth_key = earth_search_aliases.get(normalized_band)
        if earth_key and earth_key in item.assets:
            return item.assets[earth_key]

        raise KeyError(
            f"Band '{band}' is unavailable. Available assets: {', '.join(sorted(item.assets))}"
        )

    async def validate_band_asset(self, scene_id: str, band: str) -> dict[str, Any]:
        catalog = pystac_client.Client.open(self.stac_url)
        search = catalog.search(
            collections=[self.collection],
            ids=[scene_id],
            max_items=1,
        )
        items = list(search.items())
        if not items:
            raise KeyError("Scene not found")

        asset = self.resolve_band_asset(items[0], band)
        asset_bands = asset.extra_fields.get("raster:bands", [])
        raster_band = asset_bands[0] if asset_bands else {}

        with rasterio.open(asset.href) as raster:
            return {
                "scene_id": scene_id,
                "band": band,
                "asset_key": next(
                    key for key, candidate in items[0].assets.items()
                    if candidate.href == asset.href
                ),
                "href": asset.href,
                "media_type": asset.media_type,
                "width": raster.width,
                "height": raster.height,
                "count": raster.count,
                "dtype": raster.dtypes[0],
                "crs": raster.crs.to_string() if raster.crs else None,
                "bounds": list(raster.bounds),
                "resolution": list(raster.res),
                "nodata": raster.nodata,
                "scale": raster_band.get("scale", 1.0),
                "offset": raster_band.get("offset", 0.0),
                "data_type": raster_band.get("data_type"),
                "spatial_resolution": raster_band.get("spatial_resolution"),
                "access": "public",
            }

    async def check_availability(self) -> bool:
        try:
            pystac_client.Client.open(self.stac_url)
            return True
        except Exception:
            return False

    async def search_scenes(
        self,
        geometry: dict[str, Any],
        datetime: str,
        max_cloud_coverage: float,
        limit: int = 20,
    ) -> list[dict[str, Any]]:
        catalog = pystac_client.Client.open(self.stac_url)
        search = catalog.search(
            collections=[self.collection],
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
                    for name in ("rendered_preview", "thumbnail", "preview", "visual")
                    if name in item.assets
                ),
                None,
            )
            assets = {
                key: {
                    "href": asset.href,
                    "title": asset.title,
                    "media_type": asset.media_type,
                    "roles": asset.roles,
                    "raster_bands": asset.extra_fields.get("raster:bands"),
                    "proj_epsg": asset.extra_fields.get("proj:epsg"),
                    "proj_shape": asset.extra_fields.get("proj:shape"),
                    "proj_transform": asset.extra_fields.get("proj:transform"),
                }
                for key, asset in item.assets.items()
            }
            scenes.append({
                "scene_id": item.id,
                "provider": self.name,
                "collection": self.collection,
                "acquisition_date": properties.get("datetime"),
                "cloud_coverage": properties.get("eo:cloud_cover"),
                "geometry": item.geometry,
                "bbox": item.bbox,
                "crs": item.properties.get("proj:epsg"),
                "spatial_resolution": properties.get("gsd"),
                "available_bands": sorted(assets),
                "assets": assets,
                "preview_url": preview_asset.href if preview_asset else None,
                "metadata": {
                    "platform": properties.get("platform"),
                    "instrument": properties.get("instruments"),
                    "sun_elevation": properties.get("view:sun_elevation"),
                    "processing_level": properties.get("s2:processing_baseline"),
                    "item_url": item.get_self_href(),
                },
            })
        return scenes

    async def get_scene_metadata(self, scene_id: str) -> dict[str, Any] | None:
        catalog = pystac_client.Client.open(self.stac_url)
        search = catalog.search(
            collections=[self.collection],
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
            "collection": self.collection,
            "acquisition_date": properties.get("datetime"),
            "cloud_coverage": properties.get("eo:cloud_cover"),
            "geometry": item.geometry,
            "bbox": item.bbox,
            "crs": properties.get("proj:epsg"),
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
