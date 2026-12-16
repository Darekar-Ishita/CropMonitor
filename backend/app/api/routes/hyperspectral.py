import json
from pathlib import Path
import tempfile

from fastapi import APIRouter, File, Form, HTTPException, UploadFile
from pydantic import BaseModel, Field

from app.core.config import RASTER_DIR
from app.services.hyperspectral import (
    analyze_hyperspectral_raster,
    compare_hyperspectral_rasters,
    process_hyperspectral_scene,
)


router = APIRouter(prefix="/hyperspectral", tags=["Hyperspectral"])


class HyperspectralCompareRequest(BaseModel):
    earlier_ndvi_path: str = Field(min_length=1)
    later_ndvi_path: str = Field(min_length=1)


def _resolve_safe_raster_path(raw_path: str) -> Path:
    raster_root = RASTER_DIR.resolve()
    candidate = Path(raw_path)
    if not candidate.is_absolute():
        candidate = raster_root / candidate
    resolved = candidate.resolve()
    try:
        resolved.relative_to(raster_root)
    except ValueError as error:
        raise HTTPException(status_code=403, detail="Raster path must reside inside the managed raster directory") from error
    if not resolved.exists() or not resolved.is_file():
        raise HTTPException(status_code=404, detail="Raster file not found")
    return resolved


@router.post("/analyze")
async def analyze_hyperspectral(
    file: UploadFile = File(...),
    principal_components: int = Form(default=3, ge=1, le=20),
    contamination: float = Form(default=0.05, gt=0.0, le=0.5),
) -> dict[str, object]:
    if not file.filename or not file.filename.lower().endswith((".tif", ".tiff")):
        raise HTTPException(status_code=422, detail="Upload a GeoTIFF hyperspectral raster")

    suffix = Path(file.filename).suffix.lower()
    with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as temporary:
        temporary_path = Path(temporary.name)
        total_bytes = 0
        while True:
            chunk = await file.read(1024 * 1024)
            if not chunk:
                break
            total_bytes += len(chunk)
            if total_bytes > 50 * 1024 * 1024:
                temporary_path.unlink(missing_ok=True)
                raise HTTPException(status_code=413, detail="Hyperspectral upload exceeds 50 MB")
            temporary.write(chunk)

    try:
        result = analyze_hyperspectral_raster(
            str(temporary_path),
            principal_components=principal_components,
            contamination=contamination,
        )
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    except Exception as error:
        raise HTTPException(status_code=502, detail=f"Hyperspectral processing failed: {error}") from error
    finally:
        temporary_path.unlink(missing_ok=True)

    return result


@router.post("/process")
async def process_hyperspectral_upload(
    file: UploadFile = File(...),
    hdr_file: UploadFile | None = File(default=None),
    geometry_json: str | None = Form(default=None),
    principal_components: int = Form(default=3, ge=1, le=20),
    cluster_count: int = Form(default=4, ge=2, le=10),
    contamination: float = Form(default=0.05, gt=0.0, le=0.5),
) -> dict[str, object]:
    if not file.filename or not file.filename.lower().endswith((".tif", ".tiff")):
        raise HTTPException(status_code=422, detail="Upload a GeoTIFF hyperspectral raster (.tif or .tiff)")

    parsed_geometry: dict[str, object] | None = None
    if geometry_json:
        try:
            candidate = json.loads(geometry_json)
            if not isinstance(candidate, dict) or candidate.get("type") not in {"Polygon", "MultiPolygon"}:
                raise ValueError("geometry_json must be a GeoJSON Polygon or MultiPolygon")
            parsed_geometry = candidate
        except (ValueError, json.JSONDecodeError) as error:
            raise HTTPException(status_code=422, detail=f"Invalid geometry_json: {error}") from error

    suffix = Path(file.filename).suffix.lower()
    with tempfile.TemporaryDirectory() as tmp_dir:
        tmp_root = Path(tmp_dir)
        raster_path = tmp_root / f"upload{suffix}"
        total_bytes = 0
        with open(raster_path, "wb") as handle:
            while True:
                chunk = await file.read(1024 * 1024)
                if not chunk:
                    break
                total_bytes += len(chunk)
                if total_bytes > 150 * 1024 * 1024:
                    raise HTTPException(status_code=413, detail="Hyperspectral upload exceeds 150 MB")
                handle.write(chunk)

        if hdr_file and hdr_file.filename:
            hdr_path = raster_path.with_suffix(".hdr")
            hdr_bytes = await hdr_file.read(2 * 1024 * 1024)
            hdr_path.write_bytes(hdr_bytes)

        try:
            result = process_hyperspectral_scene(
                str(raster_path),
                geometry=parsed_geometry,
                principal_components=principal_components,
                cluster_count=cluster_count,
                contamination=contamination,
            )
        except ValueError as error:
            raise HTTPException(status_code=422, detail=str(error)) from error
        except Exception as error:
            raise HTTPException(status_code=502, detail=f"Hyperspectral processing failed: {error}") from error

    result["filename"] = file.filename
    return result


@router.post("/compare")
async def compare_hyperspectral(payload: HyperspectralCompareRequest) -> dict[str, object]:
    earlier = _resolve_safe_raster_path(payload.earlier_ndvi_path)
    later = _resolve_safe_raster_path(payload.later_ndvi_path)
    try:
        return compare_hyperspectral_rasters(str(earlier), str(later))
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    except Exception as error:
        raise HTTPException(status_code=502, detail=f"Hyperspectral comparison failed: {error}") from error
