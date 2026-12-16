from typing import Any

from pydantic import BaseModel, Field, field_validator


class IndexRequest(BaseModel):
    scene_id: str = Field(min_length=1)
    geometry: dict[str, Any]
    indices: list[str] = Field(default=["ndvi"], min_length=1, max_length=5)
    savi_soil_factor: float = Field(default=0.5, ge=0.0, le=1.0)

    @field_validator("geometry")
    @classmethod
    def validate_geometry(cls, geometry: dict[str, Any]) -> dict[str, Any]:
        if geometry.get("type") != "Polygon":
            raise ValueError("geometry must be a GeoJSON Polygon")
        return geometry
