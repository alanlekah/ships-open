from app.ais import CRUISE_BOXES, AisClient


def test_subscription_skips_broken_mmsi_filter():
    client = AisClient(lambda *_a, **_k: None)
    sub = client.subscription_body()
    assert "FiltersShipMMSI" not in sub
    assert sub["BoundingBoxes"] == CRUISE_BOXES
    assert "PositionReport" in sub["FilterMessageTypes"]
    assert len(CRUISE_BOXES) >= 6
