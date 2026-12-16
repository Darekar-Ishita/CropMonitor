from datetime import date, datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class FarmImageryCreate(BaseModel):
    provider: str = Field(min_length=1, max_length=100)
    scene_id: str = Field(min_length=1, max_length=255)
    collection: str | None = Field(default=None, max_length=100)
    acquisition_date: date | None = None
    cloud_coverage: float | None = Field(default=None, ge=0, le=100)
    preview_url: str | None = Field(default=None, max_length=2000)
    geometry: dict[str, Any] | None = None
    assets: dict[str, Any] = Field(default_factory=dict)


class FarmImageryBatch(BaseModel):
    scenes: list[FarmImageryCreate] = Field(max_length=100)


class FarmImageryResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    farm_id: str
    provider: str
    scene_id: str
    collection: str | None
    acquisition_date: date | None
    cloud_coverage: float | None
    preview_url: str | None
    geometry: dict[str, Any] | None
    assets: dict[str, Any]
    saved_at: datetime
    analysis_preview_url: str | None = None
    ndvi_mean: float | None = None
    last_analyzed_at: datetime | None = None


class FarmNdviRequest(BaseModel):
    scene_id: str = Field(min_length=1)
    provider: str = Field(default="earth-search", min_length=1, max_length=100)
    collection: str | None = Field(default=None, max_length=100)
