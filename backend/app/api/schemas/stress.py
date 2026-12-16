from typing import Any

from pydantic import BaseModel, Field, field_validator


class StressRequest(BaseModel):
    scene_id: str = Field(min_length=1)
    geometry: dict[str, Any]
    low_threshold: float = Field(default=0.4, ge=-1.0, le=1.0)
    moderate_threshold: float = Field(default=0.6, ge=-1.0, le=1.0)
    minimum_area_hectares: float = Field(default=0.01, ge=0)

    @field_validator("moderate_threshold")
    @classmethod
    def validate_threshold_order(cls, moderate_threshold: float, info) -> float:
        low_threshold = info.data.get("low_threshold")
        if low_threshold is not None and moderate_threshold < low_threshold:
            raise ValueError("moderate_threshold must be greater than or equal to low_threshold")
        return moderate_threshold

    @field_validator("geometry")
    @classmethod
    def validate_geometry(cls, geometry: dict[str, Any]) -> dict[str, Any]:
        if geometry.get("type") != "Polygon":
            raise ValueError("geometry must be a GeoJSON Polygon")
        return geometry
