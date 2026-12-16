from typing import Any

from pydantic import BaseModel, Field, field_validator


class MLRequest(BaseModel):
    scene_id: str = Field(min_length=1)
    geometry: dict[str, Any]
    cluster_count: int = Field(default=4, ge=2, le=10)
    contamination: float = Field(default=0.05, gt=0.0, le=0.5)

    @field_validator("geometry")
    @classmethod
    def validate_geometry(cls, geometry: dict[str, Any]) -> dict[str, Any]:
        if geometry.get("type") != "Polygon":
            raise ValueError("geometry must be a GeoJSON Polygon")
        return geometry
