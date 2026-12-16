from typing import Any

from pydantic import BaseModel, Field, field_validator


class RasterBandRequest(BaseModel):
    band: str = Field(min_length=1, max_length=50)
    scale: float = 1.0
    offset: float = 0.0


class RasterAlignRequest(BaseModel):
    scene_id: str = Field(min_length=1)
    geometry: dict[str, Any]
    bands: list[RasterBandRequest] = Field(min_length=1, max_length=20)

    @field_validator("geometry")
    @classmethod
    def validate_geometry(cls, geometry: dict[str, Any]) -> dict[str, Any]:
        if geometry.get("type") not in {"Polygon", "MultiPolygon"}:
            raise ValueError("geometry must be a GeoJSON Polygon or MultiPolygon")
        return geometry
