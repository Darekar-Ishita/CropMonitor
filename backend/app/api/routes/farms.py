import httpx
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.schemas.farm import FarmCreate, FarmResponse, FarmUpdate
from app.api.schemas.imagery import FarmImageryBatch, FarmImageryResponse
from app.db.database import get_db
from app.db.models import Analysis, Farm, FarmImagery, ProcessingStatus, SatelliteScene, VegetationResult
from app.core.config import settings


router = APIRouter(prefix="/farms", tags=["Farms"])


def _supabase_ready() -> bool:
    return bool(settings.supabase_url and settings.supabase_publishable_key)


def _supabase_headers() -> dict[str, str]:
    key = settings.supabase_publishable_key or ""
    return {
        "apikey": key,
        "Authorization": f"Bearer {key}",
        "Content-Type": "application/json",
    }


def _supabase_url(path: str) -> str:
    return f"{settings.supabase_url.rstrip('/')}/rest/v1/{path}"


def _mirror_remote_farm(database: Session, record: dict) -> None:
    farm_id = str(record["id"])
    farm = database.get(Farm, farm_id)
    if farm is None:
        farm = Farm(
            id=farm_id,
            name=record["name"],
            crop_type=record["crop_type"],
            geometry=record["geometry"],
            area_hectares=record["area_hectares"],
        )
        database.add(farm)
    else:
        farm.name = record["name"]
        farm.crop_type = record["crop_type"]
        farm.geometry = record["geometry"]
        farm.area_hectares = record["area_hectares"]
    database.commit()


@router.post("", response_model=FarmResponse, status_code=status.HTTP_201_CREATED)
def create_farm(payload: FarmCreate, database: Session = Depends(get_db)) -> Farm:
    if _supabase_ready():
        try:
            headers = _supabase_headers() | {"Prefer": "return=representation"}
            with httpx.Client(timeout=20) as client:
                response = client.post(
                    _supabase_url("farms"),
                    headers=headers,
                    json={
                        "name": payload.name,
                        "crop_type": payload.crop_type,
                        "geometry": payload.geometry,
                        "area_hectares": payload.area_hectares,
                    },
                )
            if response.status_code == 404:
                response = None
            if response is not None:
                response.raise_for_status()
                records = response.json()
                if not isinstance(records, list) or not records:
                    raise HTTPException(status_code=502, detail="Supabase did not return the created farm")
                _mirror_remote_farm(database, records[0])
                return records[0]
        except httpx.HTTPError as error:
            raise HTTPException(status_code=502, detail=f"Supabase farm create failed: {error}") from error
    farm = Farm(
        name=payload.name,
        crop_type=payload.crop_type,
        geometry=payload.geometry,
        area_hectares=payload.area_hectares,
    )
    database.add(farm)
    database.commit()
    database.refresh(farm)
    return farm


@router.get("", response_model=list[FarmResponse])
def list_farms(database: Session = Depends(get_db)) -> list[Farm]:
    if _supabase_ready():
        try:
            with httpx.Client(timeout=20) as client:
                response = client.get(
                    _supabase_url("farms"),
                    headers=_supabase_headers(),
                    params={"select": "*", "order": "updated_at.desc"},
                )
            if response.status_code == 404:
                pass
            else:
                response.raise_for_status()
                records = response.json()
                for record in records:
                    _mirror_remote_farm(database, record)
                return records
        except httpx.HTTPError as error:
            raise HTTPException(status_code=502, detail=f"Supabase farm list failed: {error}") from error
    return list(database.scalars(select(Farm).order_by(Farm.updated_at.desc())))


@router.get("/{farm_id}", response_model=FarmResponse)
def get_farm(farm_id: str, database: Session = Depends(get_db)) -> Farm:
    if _supabase_ready():
        with httpx.Client(timeout=20) as client:
            response = client.get(
                _supabase_url("farms"),
                headers=_supabase_headers(),
                params={"select": "*", "id": f"eq.{farm_id}", "limit": "1"},
            )
        if response.status_code == 404:
            pass
        else:
            response.raise_for_status()
            records = response.json()
            if not records:
                raise HTTPException(status_code=404, detail="Farm not found")
            _mirror_remote_farm(database, records[0])
            return records[0]
    farm = database.get(Farm, farm_id)
    if not farm:
        raise HTTPException(status_code=404, detail="Farm not found")
    return farm


@router.get("/{farm_id}/imagery", response_model=list[FarmImageryResponse])
def list_farm_imagery(
    farm_id: str,
    database: Session = Depends(get_db),
) -> list[dict[str, object]]:
    if not database.get(Farm, farm_id):
        raise HTTPException(status_code=404, detail="Farm not found")
    records = list(database.scalars(
        select(FarmImagery)
        .where(FarmImagery.farm_id == farm_id)
        .order_by(FarmImagery.acquisition_date.desc(), FarmImagery.saved_at.desc())
    ))
    latest_analyses = {}
    analysis_rows = database.execute(
        select(
            SatelliteScene.scene_id,
            VegetationResult.statistics,
            VegetationResult.metadata_,
            Analysis.analysis_date,
        )
        .join(Analysis, Analysis.scene_id == SatelliteScene.id)
        .join(VegetationResult, VegetationResult.analysis_id == Analysis.id)
        .where(
            Analysis.farm_id == farm_id,
            Analysis.status == ProcessingStatus.completed,
            VegetationResult.index_name == "ndvi",
        )
        .order_by(Analysis.analysis_date.desc())
    )
    for scene_id, statistics, metadata, analysis_date in analysis_rows:
        latest_analyses.setdefault(scene_id, {
            "analysis_preview_url": metadata.get("preview_url"),
            "ndvi_mean": statistics.get("mean"),
            "last_analyzed_at": analysis_date,
        })
    return [
        {
            **FarmImageryResponse.model_validate(record).model_dump(),
            **latest_analyses.get(record.scene_id, {}),
        }
        for record in records
    ]


@router.post(
    "/{farm_id}/imagery",
    response_model=list[FarmImageryResponse],
    status_code=status.HTTP_201_CREATED,
)
def save_farm_imagery(
    farm_id: str,
    payload: FarmImageryBatch,
    database: Session = Depends(get_db),
) -> list[FarmImagery]:
    if not database.get(Farm, farm_id):
        raise HTTPException(status_code=404, detail="Farm not found")
    saved_records = []
    for scene in payload.scenes:
        record = database.scalar(
            select(FarmImagery).where(
                FarmImagery.farm_id == farm_id,
                FarmImagery.provider == scene.provider,
                FarmImagery.scene_id == scene.scene_id,
            )
        )
        if record is None:
            record = FarmImagery(
                farm_id=farm_id,
                provider=scene.provider,
                scene_id=scene.scene_id,
            )
            database.add(record)
        for field, value in scene.model_dump(exclude={"scene_id", "provider"}).items():
            setattr(record, field, value)
        saved_records.append(record)
    database.commit()
    for record in saved_records:
        database.refresh(record)
    return saved_records


@router.patch("/{farm_id}", response_model=FarmResponse)
def update_farm(farm_id: str, payload: FarmUpdate, database: Session = Depends(get_db)) -> Farm:
    if _supabase_ready():
        values = payload.model_dump(exclude_unset=True)
        if not values:
            raise HTTPException(status_code=422, detail="No farm fields were provided")
        with httpx.Client(timeout=20) as client:
            response = client.patch(
                _supabase_url("farms"),
                headers=_supabase_headers() | {"Prefer": "return=representation"},
                params={"id": f"eq.{farm_id}"},
                json=values,
            )
        if response.status_code == 404:
            pass
        else:
            response.raise_for_status()
            records = response.json()
            if not records:
                raise HTTPException(status_code=404, detail="Farm not found")
            _mirror_remote_farm(database, records[0])
            return records[0]
    farm = database.get(Farm, farm_id)
    if not farm:
        raise HTTPException(status_code=404, detail="Farm not found")
    for field, value in payload.model_dump(exclude_unset=True).items():
        setattr(farm, field, value)
    database.commit()
    database.refresh(farm)
    return farm


@router.delete("/{farm_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_farm(farm_id: str, database: Session = Depends(get_db)) -> None:
    if _supabase_ready():
        with httpx.Client(timeout=20) as client:
            response = client.delete(
                _supabase_url("farms"),
                headers=_supabase_headers(),
                params={"id": f"eq.{farm_id}"},
            )
        if response.status_code == 404:
            pass
        else:
            response.raise_for_status()
            local_farm = database.get(Farm, farm_id)
            if local_farm is not None:
                database.delete(local_farm)
                database.commit()
            return None
    farm = database.get(Farm, farm_id)
    if not farm:
        raise HTTPException(status_code=404, detail="Farm not found")
    database.delete(farm)
    database.commit()
