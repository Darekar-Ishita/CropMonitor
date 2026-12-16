# API Documentation

All API routes are served below `/api` and documented by FastAPI at `/docs`.

## Core

- `GET /api/health` — service status
- `GET /api/dashboard` — saved farms, monitored area, latest imagery, and recent analysis metrics
- `GET /api/providers` — provider configuration and availability

## Farms

- `POST /api/farms`
- `GET /api/farms`
- `GET /api/farms/{farm_id}`
- `PATCH /api/farms/{farm_id}`
- `DELETE /api/farms/{farm_id}`
- `GET /api/farms/{farm_id}/imagery` — saved scene history, with any stored NDVI results
- `POST /api/farms/{farm_id}/imagery` — persist imagery search results for a farm
- `POST /api/farms/{farm_id}/analyses/ndvi` — calculate and persist NDVI from the farm boundary and a Sentinel-2 scene

Farm polygons must contain at least four distinct exterior boundary points plus the closing coordinate.

## Earth Search

- `POST /api/providers/earth-search/search`
- `GET /api/providers/earth-search/scenes/{scene_id}`
- `GET /api/providers/earth-search/scenes/{scene_id}/bands/{band}`
- `POST /api/providers/earth-search/raster-align`
- `POST /api/providers/earth-search/composites`
- `POST /api/providers/earth-search/indices`
- `POST /api/providers/earth-search/stress-zones`
- `POST /api/providers/earth-search/ml-analysis`
- `POST /api/providers/earth-search/historical-ndvi`

Generated NDVI previews are served under `/generated/`.

## Hyperspectral and Reports

- `POST /api/hyperspectral/analyze`
- `POST /api/reports/recommendations`
- `POST /api/reports/export/csv`

## Error Behavior

Validation errors return HTTP 422. Missing scenes or assets return 404. Provider and raster failures return 502 only for external or processing failures; unsupported provider operations remain disabled rather than returning fake results.
