# Architecture

## Frontend

The React application provides responsive dashboard, farm, imagery, analysis, history, and settings views.

## Backend

FastAPI exposes versioned API routes under `/api`. Services and providers are isolated from route handlers.

## Database

SQLite is the initial development database. SQLAlchemy is used so the implementation can later be migrated to PostgreSQL/PostGIS.

## Future Storage

Rasters and generated output products will be stored below `data/rasters`; database records will reference their paths and metadata.
