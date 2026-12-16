from typing import Any

from app.providers.base import SatelliteProvider


class SentinelHubProvider(SatelliteProvider):
    name = "sentinel-hub"

    def __init__(self, client_id: str | None, client_secret: str | None) -> None:
        self.client_id = client_id
        self.client_secret = client_secret

    async def check_availability(self) -> bool:
        return False

    async def search_scenes(
        self,
        geometry: dict[str, Any],
        datetime: str,
        max_cloud_coverage: float,
    ) -> list[dict[str, Any]]:
        raise RuntimeError(
            "Sentinel Hub is not activated. OAuth2 credentials are not sufficient alone; "
            "account collection access and processing-unit limits must be verified."
        )

    async def check_configuration(self) -> dict[str, Any]:
        configured = bool(self.client_id and self.client_secret)
        return {
            "id": self.name,
            "name": "Sentinel Hub",
            "configured": configured,
            "available": False,
            "safe_mode": True,
            "requirements": [
                "Verified OAuth2 client credentials",
                "Account collection and catalog access",
                "Processing-unit quota confirmation",
                "Service-specific endpoint verification",
            ],
            "paid_operations_allowed": False,
        }
