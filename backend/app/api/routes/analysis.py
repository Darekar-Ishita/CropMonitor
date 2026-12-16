from datetime import date
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session
import numpy as np
import rasterio
from rasterio.warp import transform_bounds

from app.api.routes.providers import calculate_earth_search_indices, calculate_planetary_computer_indices
from app.api.schemas.imagery import FarmNdviRequest
from app.api.schemas.indices import IndexRequest
from app.db.database import get_db
from app.db.models import Analysis, Farm, ProcessingStatus, SatelliteScene, StressZone, VegetationResult
from app.providers.earth_search import EarthSearchProvider
from app.providers.planetary_computer import PlanetaryComputerProvider
from app.core.config import RASTER_DIR, settings
from app.services.stress_zones import extract_stress_zones


router = APIRouter(prefix="/farms", tags=["Analysis"])


@router.post("/{farm_id}/analyses/ndvi")
async def analyze_farm_ndvi(
    farm_id: str,
    payload: FarmNdviRequest,
    database: Session = Depends(get_db),
) -> dict[str, object]:
    farm = database.get(Farm, farm_id)
    if farm is None:
        raise HTTPException(status_code=404, detail="Farm not found")

    provider_name = (payload.provider or "earth-search").lower()
    if provider_name not in {"earth-search", "planetary-computer"}:
        raise HTTPException(status_code=422, detail=f"Unsupported NDVI provider: {payload.provider}")

    try:
        if provider_name == "planetary-computer":
            provider = PlanetaryComputerProvider(settings.planetary_computer_stac_url)
            scene_data = await provider.get_scene_metadata(payload.scene_id, collection=payload.collection)
            if scene_data is None:
                raise HTTPException(status_code=404, detail="Satellite scene not found")
            result = await calculate_planetary_computer_indices(
                IndexRequest(scene_id=payload.scene_id, geometry=farm.geometry, indices=["ndvi"]),
                collection=payload.collection or scene_data.get("collection"),
            )
        else:
            provider = EarthSearchProvider(settings.earth_search_stac_url)
            scene_data = await provider.get_scene_metadata(payload.scene_id)
            if scene_data is None:
                raise HTTPException(status_code=404, detail="Satellite scene not found")
            result = await calculate_earth_search_indices(
                IndexRequest(scene_id=payload.scene_id, geometry=farm.geometry, indices=["ndvi"])
            )
    except HTTPException:
        raise
    except Exception as error:
        raise HTTPException(status_code=502, detail=f"NDVI analysis failed: {error}") from error

    ndvi = result["indices"]["ndvi"]
    statistics = ndvi["statistics"]
    preview_path = Path(str(ndvi["preview_path"]))
    try:
        preview_relative_path = preview_path.relative_to(RASTER_DIR).as_posix()
    except ValueError as error:
        raise HTTPException(status_code=500, detail="Analysis preview was written outside the raster directory") from error
    preview_url = f"/generated/{preview_relative_path}"

    acquisition_date = scene_data.get("acquisition_date")
    if not acquisition_date:
        raise HTTPException(status_code=502, detail="Satellite scene has no acquisition date")
    try:
        scene_date = date.fromisoformat(str(acquisition_date)[:10])
    except ValueError as error:
        raise HTTPException(status_code=502, detail="Satellite scene has an invalid acquisition date") from error

    scene = database.scalar(
        select(SatelliteScene).where(SatelliteScene.scene_id == payload.scene_id)
    )
    if scene is None:
        scene = SatelliteScene(
            provider=provider_name,
            collection=str(scene_data["collection"]),
            scene_id=payload.scene_id,
            acquisition_date=scene_date,
            cloud_coverage=scene_data.get("cloud_coverage"),
            geometry=scene_data.get("geometry"),
            assets=scene_data.get("assets", {}),
            metadata_=scene_data.get("metadata", {}),
        )
        database.add(scene)
        database.flush()

    analysis = Analysis(
        farm_id=farm_id,
        scene_id=scene.id,
        status=ProcessingStatus.completed,
        configuration={"provider": provider_name, "indices": ["ndvi"]},
    )
    database.add(analysis)
    database.flush()
    database.add(VegetationResult(
        analysis_id=analysis.id,
        index_name="ndvi",
        statistics=statistics,
        raster_path=str(ndvi["output_path"]),
        metadata_={"formula": ndvi["formula"], "preview_url": preview_url},
    ))
    with rasterio.open(str(ndvi["output_path"])) as raster:
        if raster.crs is None:
            raise HTTPException(status_code=502, detail="NDVI raster has no coordinate reference system")
        lon_min, lat_min, lon_max, lat_max = transform_bounds(raster.crs, "EPSG:4326", *raster.bounds)
        wgs84_bounds = [[lat_min, lon_min], [lat_max, lon_max]]
        stress_result = extract_stress_zones(
            ndvi=raster.read(1).astype(np.float32),
            raster_transform=raster.transform,
            source_crs=raster.crs.to_string(),
        )
    stress_features = stress_result["features"]
    for feature in stress_features:
        properties = feature["properties"]
        database.add(StressZone(
            analysis_id=analysis.id,
            geometry=feature["geometry"],
            severity=properties["severity"],
            area_hectares=properties["area_hectares"],
            index_statistics=properties,
        ))
    database.commit()

    return {
        "analysis_id": analysis.id,
        "farm_id": farm_id,
        "farm_name": farm.name,
        "scene_id": payload.scene_id,
        "acquisition_date": scene_date.isoformat(),
        "status": analysis.status.value,
        "index": "ndvi",
        "statistics": statistics,
        "preview_url": preview_url,
        "bounds": wgs84_bounds,
        "formula": ndvi["formula"],
        "stress_zone_count": len(stress_features),
        "stress_area_by_severity_hectares": stress_result["area_by_severity_hectares"],
        "stress_zones": stress_features,
    }
