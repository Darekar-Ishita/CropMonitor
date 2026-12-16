from pydantic import BaseModel, Field


class RecommendationRequest(BaseModel):
    crop_type: str = Field(default="Crop", max_length=100)
    ndvi_mean: float | None = Field(default=None, ge=-1.0, le=1.0)
    ndvi_change: float | None = Field(default=None, ge=-2.0, le=2.0)
    stress_zone_count: int = Field(default=0, ge=0)
    anomaly_percentage: float | None = Field(default=None, ge=0.0, le=100.0)
