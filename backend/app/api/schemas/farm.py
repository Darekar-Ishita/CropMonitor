from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator


class FarmCreate(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    crop_type: str = Field(min_length=1, max_length=100)
    geometry: dict[str, Any]
    area_hectares: float = Field(ge=0)

    @field_validator("geometry")
    @classmethod
    def validate_polygon(cls, geometry: dict[str, Any]) -> dict[str, Any]:
        if geometry.get("type") != "Polygon":
            raise ValueError("geometry must be a GeoJSON Polygon")
        coordinates = geometry.get("coordinates")
        if not isinstance(coordinates, list) or not coordinates:
            raise ValueError("polygon coordinates are required")
        ring = coordinates[0]
        if not isinstance(ring, list) or len(ring) < 5:
            raise ValueError("polygon must contain at least four boundary points plus the closing point")
        if ring[0] != ring[-1]:
            raise ValueError("polygon ring must be closed")
        for position in ring:
            if not isinstance(position, list) or len(position) < 2:
                raise ValueError("invalid coordinate position")
            longitude, latitude = position[0], position[1]
            if not isinstance(longitude, (int, float)) or not isinstance(latitude, (int, float)):
                raise ValueError("coordinates must be numeric")
            if longitude < -180 or longitude > 180 or latitude < -90 or latitude > 90:
                raise ValueError("coordinate outside valid WGS84 bounds")
        if len({(position[0], position[1]) for position in ring[:-1]}) < 4:
            raise ValueError("polygon must have at least four distinct boundary points")
        return geometry


class FarmUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    crop_type: str | None = Field(default=None, min_length=1, max_length=100)
    geometry: dict[str, Any] | None = None
    area_hectares: float | None = Field(default=None, ge=0)


class FarmResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    name: str
    crop_type: str
    geometry: dict[str, Any]
    area_hectares: float
    created_at: datetime
    updated_at: datetime
