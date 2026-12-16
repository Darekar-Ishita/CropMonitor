from fastapi import APIRouter, HTTPException, Query

from app.api.schemas.satellite import SceneSearchRequest
from app.core.config import settings
from app.providers.earth_search import EarthSearchProvider
from app.api.schemas.raster import RasterAlignRequest
from app.services.raster_processing import align_and_write_bands
from app.services.image_composites import create_visual_composite
from app.api.schemas.composites import CompositeRequest
from app.api.schemas.indices import IndexRequest
from app.services.vegetation_indices import (
    calculate_ndvi,
    calculate_ndre,
    calculate_ndmi,
    calculate_savi,
    calculate_evi,
    index_statistics,
    write_index_raster,
    write_index_preview,
)
import rasterio
import numpy as np
import httpx
from app.api.schemas.stress import StressRequest
from app.services.stress_zones import extract_stress_zones
from app.api.schemas.ml import MLRequest
from app.services.ml_analysis import run_unsupervised_analysis
from app.providers.planetary_computer import PlanetaryComputerProvider, SUPPORTED_COLLECTIONS as PC_COLLECTIONS
from app.providers.sentinel_hub import SentinelHubProvider
from app.api.schemas.historical import HistoricalComparisonRequest
from app.services.change_detection import calculate_ndvi_difference


router = APIRouter(prefix="/providers", tags=["Satellite Providers"])


def earth_search_provider() -> EarthSearchProvider:
    return EarthSearchProvider(settings.earth_search_stac_url)


def planetary_computer_provider() -> PlanetaryComputerProvider:
    return PlanetaryComputerProvider(settings.planetary_computer_stac_url)


@router.get("")
async def provider_status() -> dict[str, object]:
    earth_search = earth_search_provider()
    sentinel_hub = SentinelHubProvider(
        settings.sentinel_hub_client_id,
        settings.sentinel_hub_client_secret,
    )
    planetary_computer = planetary_computer_provider()
    return {
        "providers": [
            {
                "id": earth_search.name,
                "name": "Earth Search STAC",
                "collection": earth_search.collection,
                "configured": True,
                "available": await earth_search.check_availability(),
            },
            await sentinel_hub.check_configuration(),
            {
                "id": planetary_computer.name,
                "name": "Multispectral STAC (Planetary Computer)",
                "collections": PC_COLLECTIONS,
                "configured": True,
                "available": await planetary_computer.check_availability(),
            },
        ]
    }


@router.get("/supabase/status")
async def supabase_status() -> dict[str, object]:
    if not settings.supabase_url or not settings.supabase_publishable_key:
        return {
            "configured": False,
            "available": False,
            "database_mode": "sqlite",
            "message": "Supabase URL or publishable key is missing",
        }
    headers = {
        "apikey": settings.supabase_publishable_key,
        "Authorization": f"Bearer {settings.supabase_publishable_key}",
    }
    try:
        async with httpx.AsyncClient(timeout=20) as client:
            auth_response = await client.get(
                f"{settings.supabase_url.rstrip('/')}/auth/v1/settings",
                headers=headers,
            )
            table_response = await client.get(
                f"{settings.supabase_url.rstrip('/')}/rest/v1/farms",
                headers=headers,
                params={"select": "id", "limit": "1"},
            )
        auth_available = auth_response.status_code == 200
        table_ready = table_response.status_code == 200
        return {
            "configured": True,
            "available": auth_available,
            "table_ready": table_ready,
            "table_status": table_response.status_code,
            "database_mode": "supabase-rest" if table_ready else "sqlite-fallback",
            "message": (
                "Supabase Data API is reachable"
                if table_ready
                else "Publishable key is valid but the farms table or RLS policy is not ready"
            ),
        }
    except httpx.HTTPError as error:
        raise HTTPException(status_code=502, detail=f"Supabase connection failed: {error}") from error


@router.post("/planetary-computer/search")
async def search_planetary_computer(payload: SceneSearchRequest) -> dict[str, object]:
    if payload.start_date > payload.end_date:
        raise HTTPException(status_code=422, detail="start_date must be before or equal to end_date")
    provider = planetary_computer_provider()
    try:
        scenes = await provider.search_scenes(
            geometry=payload.geometry,
            datetime=f"{payload.start_date}/{payload.end_date}",
            max_cloud_coverage=payload.max_cloud_coverage,
            collections=payload.collections,
            limit=payload.limit,
        )
    except Exception as error:
        raise HTTPException(status_code=502, detail=f"Planetary Computer STAC is unavailable: {error}") from error
    return {"provider": provider.name, "count": len(scenes), "scenes": scenes}


@router.get("/planetary-computer/scenes/{scene_id}")
async def planetary_computer_scene_metadata(
    scene_id: str,
    collection: str | None = Query(default=None),
) -> dict[str, object]:
    provider = planetary_computer_provider()
    try:
        scene = await provider.get_scene_metadata(scene_id, collection=collection)
    except Exception as error:
        raise HTTPException(status_code=502, detail=f"Planetary Computer STAC is unavailable: {error}") from error
    if scene is None:
        raise HTTPException(status_code=404, detail="Scene not found")
    return scene


@router.post("/planetary-computer/indices")
async def calculate_planetary_computer_indices(
    payload: IndexRequest,
    collection: str | None = Query(default=None),
) -> dict[str, object]:
    normalized_indices = {name.lower() for name in payload.indices}
    supported = {"ndvi", "ndre", "ndmi", "savi", "evi"}
    unsupported = normalized_indices - supported
    if unsupported:
        raise HTTPException(status_code=422, detail=f"Unsupported indices: {', '.join(sorted(unsupported))}")

    provider = planetary_computer_provider()
    scene = await provider.get_scene_metadata(payload.scene_id, collection=collection)
    if scene is None:
        raise HTTPException(status_code=404, detail="Scene not found")

    required: set[str] = set()
    if normalized_indices & {"ndvi", "savi", "evi"}:
        required.update({"red", "nir"})
    if "ndre" in normalized_indices:
        required.update({"nir_narrow", "red_edge"})
    if "ndmi" in normalized_indices:
        required.update({"nir", "swir"})
    if "evi" in normalized_indices:
        required.add("blue")

    try:
        catalog_bands = await provider.resolve_signed_bands(scene, sorted(required))
    except KeyError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
    except Exception as error:
        raise HTTPException(status_code=502, detail=f"Planetary Computer asset signing failed: {error}") from error

    aligned = align_and_write_bands(catalog_bands, payload.geometry)
    arrays: dict[str, np.ndarray] = {}
    with rasterio.open(next(iter(aligned["bands"].values()))) as reference:
        reference_profile = {
            "height": reference.height,
            "width": reference.width,
            "crs": reference.crs,
            "transform": reference.transform,
        }
    for common_name, path in aligned["bands"].items():
        with rasterio.open(path) as band_raster:
            arrays[common_name] = band_raster.read(1).astype(np.float32)
            arrays[common_name][band_raster.read_masks(1) == 0] = np.nan
            arrays[common_name][arrays[common_name] <= -0.05] = np.nan

    outputs: dict[str, dict[str, object]] = {}
    for index_name in sorted(normalized_indices):
        if index_name == "ndvi":
            result = calculate_ndvi(arrays["nir"], arrays["red"])
        elif index_name == "ndre":
            result = calculate_ndre(arrays["nir_narrow"], arrays["red_edge"])
        elif index_name == "ndmi":
            result = calculate_ndmi(arrays["nir"], arrays["swir"])
        elif index_name == "savi":
            result = calculate_savi(arrays["nir"], arrays["red"], payload.savi_soil_factor)
        else:
            result = calculate_evi(arrays["nir"], arrays["red"], arrays["blue"])

        output_path = write_index_raster(index_name, result, reference_profile)
        preview_path = write_index_preview(index_name, result)
        outputs[index_name] = {
            "output_path": output_path,
            "preview_path": preview_path,
            "statistics": index_statistics(result),
            "formula": {
                "ndvi": "(NIR - Red) / (NIR + Red)",
                "ndre": "(NIR Narrow - Red Edge) / (NIR Narrow + Red Edge)",
                "ndmi": "(NIR - SWIR) / (NIR + SWIR)",
                "savi": "((NIR - Red) / (NIR + Red + L)) * (1 + L)",
                "evi": "2.5 * (NIR - Red) / (NIR + 6*Red - 7.5*Blue + 1)",
            }[index_name],
        }

    return {
        "provider": provider.name,
        "collection": scene.get("collection"),
        "scene_id": payload.scene_id,
        "crs": aligned["crs"],
        "indices": outputs,
    }


@router.post("/planetary-computer/stress-zones")
async def calculate_planetary_computer_stress_zones(
    payload: StressRequest,
    collection: str | None = Query(default=None),
) -> dict[str, object]:
    index_request = IndexRequest(
        scene_id=payload.scene_id,
        geometry=payload.geometry,
        indices=["ndvi"],
    )
    scene_result = await calculate_planetary_computer_indices(index_request, collection=collection)
    ndvi_output = scene_result["indices"]["ndvi"]["output_path"]

    with rasterio.open(ndvi_output) as ndvi_raster:
        ndvi = ndvi_raster.read(1).astype(np.float32)
        transform = ndvi_raster.transform
        crs = ndvi_raster.crs

    result = extract_stress_zones(
        ndvi=ndvi,
        raster_transform=transform,
        source_crs=crs.to_string(),
        low_threshold=payload.low_threshold,
        moderate_threshold=payload.moderate_threshold,
        minimum_area_m2=payload.minimum_area_hectares * 10000,
    )
    result["scene_id"] = payload.scene_id
    result["provider"] = "planetary-computer"
    result["layer_type"] = "model-independent-ndvi-stress-indicator"
    return result


@router.post("/planetary-computer/ml-analysis")
async def run_planetary_computer_ml_analysis(
    payload: MLRequest,
    collection: str | None = Query(default=None),
) -> dict[str, object]:
    provider = planetary_computer_provider()
    scene = await provider.get_scene_metadata(payload.scene_id, collection=collection)
    if scene is None:
        raise HTTPException(status_code=404, detail="Scene not found")
    try:
        catalog_bands = await provider.resolve_signed_bands(scene, ["blue", "green", "red", "nir"])
        aligned = align_and_write_bands(catalog_bands, payload.geometry)
        result = run_unsupervised_analysis(
            aligned["bands"],
            cluster_count=payload.cluster_count,
            contamination=payload.contamination,
        )
    except KeyError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    except Exception as error:
        raise HTTPException(status_code=502, detail=f"ML analysis failed: {error}") from error
    result["scene_id"] = payload.scene_id
    result["provider"] = provider.name
    result["crs"] = aligned["crs"]
    return result


@router.post("/earth-search/search")
async def search_earth_search(payload: SceneSearchRequest) -> dict[str, object]:
    if payload.start_date > payload.end_date:
        raise HTTPException(status_code=422, detail="start_date must be before or equal to end_date")
    provider = earth_search_provider()
    try:
        scenes = await provider.search_scenes(
            geometry=payload.geometry,
            datetime=f"{payload.start_date}/{payload.end_date}",
            max_cloud_coverage=payload.max_cloud_coverage,
            limit=payload.limit,
        )
    except Exception as error:
        raise HTTPException(status_code=502, detail=f"Earth Search STAC is unavailable: {error}") from error
    return {"provider": provider.name, "count": len(scenes), "scenes": scenes}


@router.get("/earth-search/scenes/{scene_id}")
async def earth_search_scene_metadata(scene_id: str) -> dict[str, object]:
    provider = earth_search_provider()
    try:
        scene = await provider.get_scene_metadata(scene_id)
    except Exception as error:
        raise HTTPException(status_code=502, detail=f"Earth Search STAC is unavailable: {error}") from error
    if scene is None:
        raise HTTPException(status_code=404, detail="Scene not found")
    return scene


@router.get("/earth-search/scenes/{scene_id}/bands/{band}")
async def validate_earth_search_band(scene_id: str, band: str) -> dict[str, object]:
    provider = earth_search_provider()
    try:
        return await provider.validate_band_asset(scene_id, band)
    except KeyError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
    except Exception as error:
        raise HTTPException(status_code=502, detail=f"Band asset could not be opened: {error}") from error


@router.post("/earth-search/raster-align")
async def align_earth_search_bands(payload: RasterAlignRequest) -> dict[str, object]:
    provider = earth_search_provider()
    catalog_bands: list[tuple[str, str, float, float]] = []
    try:
        catalog = provider
        for requested_band in payload.bands:
            scene = await catalog.get_scene_metadata(payload.scene_id)
            if scene is None:
                raise KeyError("Scene not found")
            asset_name = requested_band.band
            assets = scene["assets"]
            normalized = asset_name.lower()
            aliases = {
                "blue": "B02",
                "green": "B03",
                "red": "B04",
                "red_edge_1": "B05",
                "nir": "B08",
                "nir_narrow": "B8A",
                "swir_1": "B11",
                "swir_2": "B12",
            }
            earth_aliases = {
                "nir_narrow": "nir08",
                "swir_1": "swir16",
                "swir_2": "swir22",
            }
            selected = (
                assets.get(normalized)
                or assets.get(aliases.get(normalized))
                or assets.get(earth_aliases.get(normalized))
            )
            if not selected:
                raise KeyError(
                    f"Band '{asset_name}' is unavailable. Available assets: {', '.join(sorted(assets))}"
                )
            catalog_bands.append((
                normalized,
                selected["href"],
                requested_band.scale,
                requested_band.offset,
            ))
    except KeyError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
    except Exception as error:
        raise HTTPException(status_code=502, detail=f"Satellite assets could not be resolved: {error}") from error

    try:
        return align_and_write_bands(catalog_bands, payload.geometry)
    except Exception as error:
        raise HTTPException(status_code=502, detail=f"Raster processing failed: {error}") from error


@router.post("/earth-search/composites")
async def create_earth_search_composites(payload: CompositeRequest) -> dict[str, object]:
    provider = earth_search_provider()
    scene = await provider.get_scene_metadata(payload.scene_id)
    if scene is None:
        raise HTTPException(status_code=404, detail="Scene not found")

    assets = scene["assets"]
    band_requests = {
        "blue": "blue",
        "green": "green",
        "red": "red",
        "nir": "nir",
    }
    band_files: dict[str, str] = {}
    band_scales: dict[str, tuple[float, float]] = {}
    for common_name, asset_name in band_requests.items():
        asset = assets.get(asset_name)
        if not asset:
            raise HTTPException(
                status_code=404,
                detail=f"Asset '{asset_name}' is unavailable",
            )
        band_files[common_name] = asset["href"]
        raster_bands = asset.get("raster_bands") or []
        first_band = raster_bands[0] if raster_bands else {}
        band_scales[common_name] = (
            float(first_band.get("scale", 1.0)),
            float(first_band.get("offset", 0.0)),
        )

    try:
        true_color = create_visual_composite(
            band_files,
            band_scales,
            payload.geometry,
            "true-color",
        )
        false_color = create_visual_composite(
            band_files,
            band_scales,
            payload.geometry,
            "false-color",
        )
    except Exception as error:
        raise HTTPException(status_code=502, detail=f"Composite generation failed: {error}") from error

    return {
        "scene_id": payload.scene_id,
        "outputs": [true_color, false_color],
    }


@router.post("/earth-search/indices")
async def calculate_earth_search_indices(payload: IndexRequest) -> dict[str, object]:
    normalized_indices = {name.lower() for name in payload.indices}
    supported = {"ndvi", "ndre", "ndmi", "savi", "evi"}
    unsupported = normalized_indices - supported
    if unsupported:
        raise HTTPException(status_code=422, detail=f"Unsupported indices: {', '.join(sorted(unsupported))}")

    scene = await earth_search_provider().get_scene_metadata(payload.scene_id)
    if scene is None:
        raise HTTPException(status_code=404, detail="Scene not found")
    assets = scene["assets"]

    asset_aliases = {
        "red": "red",
        "nir": "nir",
        "red_edge": "rededge1",
        "swir": "swir16",
        "blue": "blue",
    }
    required: set[str] = set()
    if normalized_indices & {"ndvi", "savi", "evi"}:
        required.update({"red", "nir"})
    if "ndre" in normalized_indices:
        required.update({"nir_narrow", "red_edge"})
    if "ndmi" in normalized_indices:
        required.update({"nir", "swir"})
    if "evi" in normalized_indices:
        required.add("blue")

    catalog_bands: list[tuple[str, str, float, float]] = []
    for common_name in sorted(required):
        earth_asset_name = (
            "nir08" if common_name == "nir_narrow"
            else asset_aliases.get(common_name, common_name)
        )
        asset = assets.get(earth_asset_name)
        if not asset:
            raise HTTPException(status_code=404, detail=f"Asset '{earth_asset_name}' is unavailable")
        raster_bands = asset.get("raster_bands") or []
        first_band = raster_bands[0] if raster_bands else {}
        catalog_bands.append((
            common_name,
            asset["href"],
            float(first_band.get("scale", 1.0)),
            float(first_band.get("offset", 0.0)),
        ))

    aligned = align_and_write_bands(catalog_bands, payload.geometry)
    arrays: dict[str, np.ndarray] = {}
    with rasterio.open(next(iter(aligned["bands"].values()))) as reference:
        reference_profile = {
            "height": reference.height,
            "width": reference.width,
            "crs": reference.crs,
            "transform": reference.transform,
        }
    for common_name, path in aligned["bands"].items():
        with rasterio.open(path) as band_raster:
            arrays[common_name] = band_raster.read(1).astype(np.float32)
            arrays[common_name][band_raster.read_masks(1) == 0] = np.nan
            arrays[common_name][arrays[common_name] <= -0.05] = np.nan

    outputs: dict[str, dict[str, object]] = {}
    for index_name in sorted(normalized_indices):
        if index_name == "ndvi":
            result = calculate_ndvi(arrays["nir"], arrays["red"])
        elif index_name == "ndre":
            result = calculate_ndre(arrays["nir_narrow"], arrays["red_edge"])
        elif index_name == "ndmi":
            result = calculate_ndmi(arrays["nir"], arrays["swir"])
        elif index_name == "savi":
            result = calculate_savi(arrays["nir"], arrays["red"], payload.savi_soil_factor)
        else:
            result = calculate_evi(arrays["nir"], arrays["red"], arrays["blue"])

        output_path = write_index_raster(index_name, result, reference_profile)
        preview_path = write_index_preview(index_name, result)
        outputs[index_name] = {
            "output_path": output_path,
            "preview_path": preview_path,
            "statistics": index_statistics(result),
            "formula": {
                "ndvi": "(NIR - Red) / (NIR + Red)",
                "ndre": "(NIR Narrow - Red Edge) / (NIR Narrow + Red Edge)",
                "ndmi": "(NIR - SWIR) / (NIR + SWIR)",
                "savi": "((NIR - Red) / (NIR + Red + L)) * (1 + L)",
                "evi": "2.5 * (NIR - Red) / (NIR + 6*Red - 7.5*Blue + 1)",
            }[index_name],
        }

    return {
        "scene_id": payload.scene_id,
        "crs": aligned["crs"],
        "indices": outputs,
    }


@router.post("/earth-search/stress-zones")
async def calculate_stress_zones(payload: StressRequest) -> dict[str, object]:
    index_request = IndexRequest(
        scene_id=payload.scene_id,
        geometry=payload.geometry,
        indices=["ndvi"],
    )
    scene_result = await calculate_earth_search_indices(index_request)
    ndvi_output = scene_result["indices"]["ndvi"]["output_path"]

    with rasterio.open(ndvi_output) as ndvi_raster:
        ndvi = ndvi_raster.read(1).astype(np.float32)
        transform = ndvi_raster.transform
        crs = ndvi_raster.crs

    result = extract_stress_zones(
        ndvi=ndvi,
        raster_transform=transform,
        source_crs=crs.to_string(),
        low_threshold=payload.low_threshold,
        moderate_threshold=payload.moderate_threshold,
        minimum_area_m2=payload.minimum_area_hectares * 10000,
    )
    result["scene_id"] = payload.scene_id
    result["layer_type"] = "model-independent-ndvi-stress-indicator"
    return result


@router.post("/earth-search/ml-analysis")
async def run_ml_analysis(payload: MLRequest) -> dict[str, object]:
    scene = await earth_search_provider().get_scene_metadata(payload.scene_id)
    if scene is None:
        raise HTTPException(status_code=404, detail="Scene not found")
    assets = scene["assets"]
    band_requests = [
        ("blue", "blue"),
        ("green", "green"),
        ("red", "red"),
        ("nir", "nir"),
    ]
    catalog_bands: list[tuple[str, str, float, float]] = []
    for common_name, asset_name in band_requests:
        asset = assets.get(asset_name)
        if not asset:
            raise HTTPException(status_code=404, detail=f"Asset '{asset_name}' is unavailable")
        raster_bands = asset.get("raster_bands") or []
        first_band = raster_bands[0] if raster_bands else {}
        catalog_bands.append((
            common_name,
            asset["href"],
            float(first_band.get("scale", 1.0)),
            float(first_band.get("offset", 0.0)),
        ))
    try:
        aligned = align_and_write_bands(catalog_bands, payload.geometry)
        result = run_unsupervised_analysis(
            aligned["bands"],
            cluster_count=payload.cluster_count,
            contamination=payload.contamination,
        )
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    except Exception as error:
        raise HTTPException(status_code=502, detail=f"ML analysis failed: {error}") from error
    result["scene_id"] = payload.scene_id
    result["crs"] = aligned["crs"]
    return result


@router.post("/earth-search/historical-ndvi")
async def historical_ndvi_comparison(payload: HistoricalComparisonRequest) -> dict[str, object]:
    provider = earth_search_provider()
    try:
        earlier_scenes = await provider.search_scenes(
            payload.geometry,
            f"{payload.earlier_start}/{payload.earlier_end}",
            payload.max_cloud_coverage,
            limit=10,
        )
        later_scenes = await provider.search_scenes(
            payload.geometry,
            f"{payload.later_start}/{payload.later_end}",
            payload.max_cloud_coverage,
            limit=10,
        )
    except Exception as error:
        raise HTTPException(status_code=502, detail=f"Historical scene search failed: {error}") from error

    if not earlier_scenes or not later_scenes:
        return {
            "earlier": {"status": "missing", "scene": None},
            "later": {"status": "missing", "scene": None},
            "comparison": None,
        }

    earlier_scene = earlier_scenes[0]
    later_scene = later_scenes[0]

    async def aligned_ndvi(scene: dict[str, object]) -> tuple[np.ndarray, dict]:
        assets = scene["assets"]
        catalog_bands: list[tuple[str, str, float, float]] = []
        for name in ("red", "nir"):
            asset = assets[name]
            raster_bands = asset["raster_bands"] or []
            first_band = raster_bands[0] if raster_bands else {}
            catalog_bands.append((
                name,
                asset["href"],
                float(first_band.get("scale", 1.0)),
                float(first_band.get("offset", 0.0)),
            ))
        aligned = align_and_write_bands(catalog_bands, payload.geometry)
        arrays: dict[str, np.ndarray] = {}
        profile = None
        for name, path in aligned["bands"].items():
            with rasterio.open(path) as band_raster:
                arrays[name] = band_raster.read(1).astype(np.float32)
                if profile is None:
                    profile = {
                        "height": band_raster.height,
                        "width": band_raster.width,
                        "crs": band_raster.crs,
                        "transform": band_raster.transform,
                    }
        return calculate_ndvi(arrays["nir"], arrays["red"]), profile

    try:
        earlier_ndvi, earlier_profile = await aligned_ndvi(earlier_scene)
        later_ndvi, later_profile = await aligned_ndvi(later_scene)
        if earlier_ndvi.shape != later_ndvi.shape:
            raise ValueError("Compared scenes have different aligned raster grids")
        profile = earlier_profile
        comparison = calculate_ndvi_difference(earlier_ndvi, later_ndvi, profile)
    except KeyError as error:
        raise HTTPException(status_code=404, detail=f"Required band asset is unavailable: {error}") from error
    except Exception as error:
        raise HTTPException(status_code=502, detail=f"Historical NDVI comparison failed: {error}") from error

    return {
        "earlier": {"status": "available", "scene": earlier_scene},
        "later": {"status": "available", "scene": later_scene},
        "comparison": comparison,
    }
