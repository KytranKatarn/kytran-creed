def test_public_welfare_page_renders_when_hub_times_out(client, monkeypatch):
    from kytran_creed.auth import create_admin
    from kytran_creed.services import platform_stats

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

    response = client.get("/welfare")

    assert response.status_code == 200
    assert calls == [
        (platform_stats.PLATFORM_STATS_URL, 2),
        (f"{platform_stats.ETHICS_TREND_URL}?days=30", 2),
        (platform_stats.OVERFLOW_ACTIVATIONS_URL, 2),
    ]
