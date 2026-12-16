from typing import Any

from pydantic import BaseModel, Field, field_validator


class CompositeRequest(BaseModel):
    scene_id: str = Field(min_length=1)
    geometry: dict[str, Any]

    @field_validator("geometry")
    @classmethod
    def validate_geometry(cls, geometry: dict[str, Any]) -> dict[str, Any]:
        if geometry.get("type") != "Polygon":
            raise ValueError("geometry must be a GeoJSON Polygon")
        return geometry
