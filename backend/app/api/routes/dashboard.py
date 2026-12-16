from fastapi import APIRouter, Depends
from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from app.db.database import get_db
from app.db.models import (
    Analysis,
    Farm,
    FarmImagery,
    ProcessingStatus,
    StressZone,
    VegetationResult,
)


router = APIRouter(prefix="/dashboard", tags=["Dashboard"])


@router.get("")
def dashboard_summary(database: Session = Depends(get_db)) -> dict[str, object]:
    farm_count = database.scalar(select(func.count(Farm.id))) or 0
    total_area = database.scalar(select(func.coalesce(func.sum(Farm.area_hectares), 0.0))) or 0.0
    analyzed_area = database.scalar(
        select(func.coalesce(func.sum(Farm.area_hectares), 0.0)).where(
            Farm.id.in_(
                select(Analysis.farm_id)
                .where(Analysis.status == ProcessingStatus.completed)
                .distinct()
            )
        )
    ) or 0.0
    stress_zone_count = database.scalar(
        select(func.count(StressZone.id))
        .join(Analysis, StressZone.analysis_id == Analysis.id)
        .where(Analysis.status == ProcessingStatus.completed)
    ) or 0
    latest_observation = database.scalar(
        select(FarmImagery.acquisition_date)
        .where(FarmImagery.acquisition_date.is_not(None))
        .order_by(FarmImagery.acquisition_date.desc())
        .limit(1)
    )
    analyses = list(database.scalars(
        select(Analysis)
        .options(
            selectinload(Analysis.farm),
            selectinload(Analysis.scene),
            selectinload(Analysis.vegetation_results),
        )
        .order_by(Analysis.analysis_date.desc())
        .limit(8)
    ))

    recent_analyses = []
    for analysis in analyses:
        ndvi_result = next(
            (result for result in analysis.vegetation_results if result.index_name == "ndvi"),
            None,
        )
        recent_analyses.append({
            "id": analysis.id,
            "farm_id": analysis.farm_id,
            "farm_name": analysis.farm.name,
            "status": analysis.status.value,
            "analysis_date": analysis.analysis_date.isoformat(),
            "acquisition_date": (
                analysis.scene.acquisition_date.isoformat()
                if analysis.scene is not None
                else None
            ),
            "ndvi_mean": (
                ndvi_result.statistics.get("mean")
                if ndvi_result is not None
                else None
            ),
            "preview_url": (
                ndvi_result.metadata_.get("preview_url")
                if ndvi_result is not None
                else None
            ),
        })

    return {
        "farm_count": farm_count,
        "total_area_hectares": round(float(total_area), 2),
        "analyzed_area_hectares": round(float(analyzed_area), 2),
        "latest_observation": latest_observation.isoformat() if latest_observation else None,
        "stress_zone_count": stress_zone_count,
        "recent_analyses": recent_analyses,
    }
