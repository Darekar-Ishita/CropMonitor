from typing import Any

from pydantic import BaseModel, Field, field_validator


class HistoricalComparisonRequest(BaseModel):
    geometry: dict[str, Any]
    earlier_start: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
    earlier_end: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
    later_start: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
    later_end: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
    max_cloud_coverage: float = Field(default=20.0, ge=0.0, le=100.0)

    @field_validator("geometry")
    @classmethod
    def validate_geometry(cls, geometry: dict[str, Any]) -> dict[str, Any]:
        if geometry.get("type") != "Polygon":
            raise ValueError("geometry must be a GeoJSON Polygon")
        return geometry
