from typing import Any

from pydantic import BaseModel, Field, field_validator


class SceneSearchRequest(BaseModel):
    geometry: dict[str, Any]
    start_date: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
    end_date: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
    max_cloud_coverage: float = Field(default=20.0, ge=0, le=100)
    collections: list[str] | None = None
    limit: int = Field(default=20, ge=1, le=100)

    @field_validator("geometry")
    @classmethod
    def validate_intersects_geometry(cls, geometry: dict[str, Any]) -> dict[str, Any]:
        if geometry.get("type") not in {"Polygon", "Point", "MultiPolygon"}:
            raise ValueError("geometry must be a GeoJSON Polygon, Point, or MultiPolygon")
        return geometry
