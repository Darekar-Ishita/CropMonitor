from typing import Any


def generate_recommendations(
    crop_type: str,
    ndvi_mean: float | None,
    ndvi_change: float | None,
    stress_zone_count: int,
    anomaly_percentage: float | None,
) -> list[dict[str, str]]:
    recommendations: list[dict[str, str]] = []
    if ndvi_mean is not None and ndvi_mean < 0.4:
        recommendations.append({
            "category": "field_inspection",
            "recommendation": f"Inspect the lowest-NDVI areas in the {crop_type or 'crop'} field before making management decisions.",
            "support": f"Mean NDVI was {ndvi_mean:.3f}, below the configurable 0.4 indicator threshold.",
        })
    if ndvi_change is not None and ndvi_change < -0.1:
        recommendations.append({
            "category": "historical_review",
            "recommendation": "Compare the declining area with field observations and the crop growth stage.",
            "support": f"Historical mean NDVI change was {ndvi_change:.3f}.",
        })
    if stress_zone_count > 0:
        recommendations.append({
            "category": "spatial_verification",
            "recommendation": "Check irrigation, canopy condition, and standing-water or soil constraints in identified zones.",
            "support": f"{stress_zone_count} possible stress indicator zones were identified.",
        })
    if anomaly_percentage is not None and anomaly_percentage >= 5:
        recommendations.append({
            "category": "ml_validation",
            "recommendation": "Treat spectral anomalies as areas for field review, not confirmed disease or pest activity.",
            "support": f"Unsupervised analysis marked {anomaly_percentage:.2f}% of valid pixels as anomalous.",
        })
    if not recommendations:
        recommendations.append({
            "category": "monitoring",
            "recommendation": "Continue routine monitoring and compare future observations at a comparable growth stage.",
            "support": "No predefined threshold produced a strong indicator from the supplied values.",
        })
    return recommendations
