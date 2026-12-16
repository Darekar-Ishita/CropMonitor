# CropMonitor

CropMonitor is a local-first satellite crop-health monitoring platform. It is being developed in phases with real Sentinel-2 observations and a modular provider architecture.

## Technology Choices

- React, TypeScript, and Vite for the responsive frontend
- Leaflet for geospatial map interaction
- Recharts for visual analytics
- FastAPI and Pydantic for the backend API
- SQLite and SQLAlchemy for local development
- Rasterio and PySTAC for raster processing and Earth Search STAC access
- Raster data is stored outside the database

## Initial Local Setup

From the workspace root:

```powershell
python -m venv .venv
.\\.venv\\Scripts\\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -e "./backend" -e "./backend[raster,dev]"

cd frontend
npm install
```

## Run Locally

Backend:

```powershell
cd backend
uvicorn app.main:app --reload
```

Frontend:

```powershell
cd frontend
npm run dev
```

Open `http://localhost:5173`.

## Optional Provider Status

- Earth Search STAC is available without account credentials.
- Pixxel Aurora remains disabled until verified account-specific endpoints, Personal Access Token access, and data permissions are supplied.
- Sentinel Hub remains disabled until OAuth2 credentials are configured.
- No optional provider performs paid, archive, imagery-ordering, or token-consuming operations automatically.
