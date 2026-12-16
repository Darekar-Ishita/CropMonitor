# Testing

## Backend

Run all backend tests from the workspace root:

```powershell
.\\.venv\\Scripts\\python.exe -m pytest backend/tests -q
```

Tests cover health, farm CRUD, Earth Search provider status, STAC error handling, band aliases, raster clipping, vegetation indices, stress zones, unsupervised ML, hyperspectral PCA, NDVI change detection, recommendations, and provider safe mode.

## Frontend

Run the production build:

```powershell
cd frontend
npm run build
```

## Live Integration

Start the backend and frontend:

```powershell
.\\.venv\\Scripts\\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
cd frontend
npm run dev -- --host 127.0.0.1 --port 5173
```

Live Earth Search integration can be checked through `/api/providers` and the scene-search endpoints. Pixxel and Sentinel Hub remain intentionally disabled.

## External API Testing

- Normal automated tests use mocked provider failures and local synthetic rasters.
- Live STAC checks are optional and may depend on public service availability.
- No paid or credential-consuming provider operation is included in tests.
