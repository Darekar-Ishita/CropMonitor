import asyncio

import pytest

from app.providers.sentinel_hub import SentinelHubProvider


def test_sentinel_hub_never_performs_unverified_search() -> None:
    provider = SentinelHubProvider(None, None)

    with pytest.raises(RuntimeError, match="not activated"):
        asyncio.run(provider.search_scenes({}, "2025-01-01/2025-01-31", 20.0))


def test_sentinel_hub_requires_both_oauth_values_and_stays_disabled() -> None:
    provider = SentinelHubProvider("client-id", None)
    status = asyncio.run(provider.check_configuration())

    assert status["configured"] is False
    assert status["available"] is False
    assert status["paid_operations_allowed"] is False
