from abc import ABC, abstractmethod
from typing import Any


class SatelliteProvider(ABC):
    @abstractmethod
    async def check_availability(self) -> bool:
        raise NotImplementedError

    @abstractmethod
    async def search_scenes(
        self,
        geometry: dict[str, Any],
        datetime: str,
        max_cloud_coverage: float,
    ) -> list[dict[str, Any]]:
        raise NotImplementedError
