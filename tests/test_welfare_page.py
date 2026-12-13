import pytest


@pytest.mark.parametrize("has_coverage", [False, True])
def test_public_welfare_page_matches_api_when_hub_times_out(client, monkeypatch, has_coverage):
    from kytran_creed.auth import create_admin
    from kytran_creed.services import platform_stats
    from kytran_creed.routes import welfare_routes
    from kytran_creed.services.welfare_engine import DIMENSIONS, WELFARE_MIN_EVENTS, WELFARE_MIN_SPAN_DAYS

    with client.application.app_context():
        create_admin("test-admin", "test-password")

    calls = []

    def fetch(url, timeout):
        calls.append((url, timeout))
        raise TimeoutError

    monkeypatch.setattr(platform_stats, "_fetch_json", fetch)
    monkeypatch.setattr(platform_stats, "_stats_cache", {"data": None, "expires": 0})
    monkeypatch.setattr(platform_stats, "_trend_cache", {})
    monkeypatch.setattr(platform_stats, "_overflow_cache", {"data": None, "expires": 0})

    events = [
        {"severity": "info", "metadata": {"dimension": dimension}}
        for dimension in DIMENSIONS
        for _ in range(WELFARE_MIN_EVENTS)
    ] if has_coverage else []
    span = WELFARE_MIN_SPAN_DAYS if has_coverage else 0
    monkeypatch.setattr(welfare_routes, "_get_welfare_events", lambda days, tenant_id: (events, span))

    response = client.get("/welfare")

    assert response.status_code == 200
    page = response.get_data(as_text=True)
    score = client.get("/api/v1/welfare").get_json()
    assert score["provisional"] is not has_coverage
    if has_coverage:
        assert f'{score["overall"]}/100' in page
        assert f'{score["event_count"]} recorded observations spanning {score["span_days"]} days.' in page
    else:
        assert "There is insufficient evidence to publish a score." in page
        assert "/100" not in page
    assert 'href="/api/v1/welfare/methodology"' in page
    assert calls == [
        (platform_stats.PLATFORM_STATS_URL, 2),
        (f"{platform_stats.ETHICS_TREND_URL}?days=30", 2),
        (platform_stats.OVERFLOW_ACTIVATIONS_URL, 2),
    ]
