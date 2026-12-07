from app.services.war_sync_service import normal_war_identity


def test_normal_war_identity_is_stable_and_discriminates_start():
    first = normal_war_identity("#ABC", "#XYZ", "20260925T120000.000Z", "20260926T120000.000Z", 15)
    assert first == normal_war_identity(
        "#abc", "#xyz", "20260925T120000.000Z", "20260926T120000.000Z", 15
    )
    assert first != normal_war_identity(
        "#ABC", "#XYZ", "20260925T120000.000Z", "20260927T120000.000Z", 15
    )
