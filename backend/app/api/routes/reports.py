import csv
import io
from datetime import datetime, timezone

from fastapi import APIRouter
from fastapi.responses import StreamingResponse

from app.api.schemas.recommendation import RecommendationRequest
from app.services.recommendations import generate_recommendations


router = APIRouter(prefix="/reports", tags=["Reports"])


@router.post("/recommendations")
async def recommendations(payload: RecommendationRequest) -> dict[str, object]:
    actions = generate_recommendations(
        payload.crop_type,
        payload.ndvi_mean,
        payload.ndvi_change,
        payload.stress_zone_count,
        payload.anomaly_percentage,
    )
    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "category": "suggested_actions",
        "recommendations": actions,
        "limitations": [
            "Satellite indicators do not confirm disease, pest, nutrient deficiency, or yield.",
            "Field verification and growth-stage context are required.",
        ],
    }


@router.post("/export/csv")
async def export_recommendations_csv(payload: RecommendationRequest) -> StreamingResponse:
    actions = generate_recommendations(
        payload.crop_type,
        payload.ndvi_mean,
        payload.ndvi_change,
        payload.stress_zone_count,
        payload.anomaly_percentage,
    )
    buffer = io.StringIO()
    writer = csv.DictWriter(buffer, fieldnames=["category", "recommendation", "support"])
    writer.writeheader()
    writer.writerows(actions)
    buffer.seek(0)
    return StreamingResponse(
        iter([buffer.getvalue()]),
        media_type="text/csv",
        headers={"Content-Disposition": "attachment; filename=crop-monitor-recommendations.csv"},
    )
