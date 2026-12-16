from app.services.recommendations import generate_recommendations


def test_recommendation_engine_returns_evidence_and_monitoring() -> None:
    actions = generate_recommendations(
        crop_type="Wheat",
        ndvi_mean=0.3,
        ndvi_change=-0.2,
        stress_zone_count=2,
        anomaly_percentage=6.0,
    )

    categories = {action["category"] for action in actions}
    assert "field_inspection" in categories
    assert "historical_review" in categories
    assert "spatial_verification" in categories
    assert "ml_validation" in categories
    assert all("support" in action for action in actions)
