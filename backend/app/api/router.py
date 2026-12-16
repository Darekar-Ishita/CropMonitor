from fastapi import APIRouter

from app.api.routes import analysis, dashboard, farms, health, hyperspectral, providers, reports


api_router = APIRouter()
api_router.include_router(health.router)
api_router.include_router(dashboard.router)
api_router.include_router(farms.router)
api_router.include_router(analysis.router)
api_router.include_router(providers.router)
api_router.include_router(hyperspectral.router)
api_router.include_router(reports.router)
