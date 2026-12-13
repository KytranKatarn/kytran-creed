import json
from unittest.mock import Mock

import pytest


@pytest.mark.parametrize("pg_query_fails", [False, True])
def test_configured_postgres_event_api_never_falls_back(client, monkeypatch, pg_query_fails):
    from kytran_creed import pg
    from kytran_creed.routes import api_routes

    monkeypatch.setattr(api_routes.Config, "PG_HOST", "postgres.test")
    monkeypatch.setattr(pg, "get_institute_tenant_id", lambda: "institute")
    conn = Mock() if pg_query_fails else None
    if conn:
        conn.cursor.return_value.execute.side_effect = RuntimeError("PostgreSQL query failed")
    monkeypatch.setattr(api_routes, "get_pg", lambda: conn)
    sqlite = Mock(side_effect=AssertionError("SQLite must not be used"))
    monkeypatch.setattr(api_routes, "get_db", sqlite)
    event = {
        "event_type": "agent_action",
        "source_platform": "archie",
        "agent_id": "agent-1",
        "agent_name": "Test",
        "category": "safety",
        "severity": "info",
        "description": "Test event",
    }

    read = client.get("/api/v1/events")
    write = client.post("/api/v1/events", json=event)
    assert read.status_code == write.status_code == 503
    assert read.json == write.json == {"success": False, "error": "Governance event store unavailable"}
    sqlite.assert_not_called()


def test_post_event_returns_201(client):
    event = {
        "event_type": "agent_action",
        "source_platform": "archie",
        "agent_id": "agent-131",
        "agent_name": "Beacon-A",
        "category": "transparency",
        "severity": "info",
        "description": "Agent completed task with full audit trail",
    }
    resp = client.post("/api/v1/events", json=event)
    assert resp.status_code == 201
    data = resp.get_json()
    assert data["success"] is True
    assert "event_id" in data


def test_post_event_missing_fields_returns_400(client):
    resp = client.post("/api/v1/events", json={"event_type": "agent_action"})
    assert resp.status_code == 400


def test_get_events_returns_list(client):
    event = {
        "event_type": "agent_action",
        "source_platform": "archie",
        "agent_id": "agent-1",
        "agent_name": "Test",
        "category": "safety",
        "severity": "info",
        "description": "Test event",
    }
    client.post("/api/v1/events", json=event)
    resp = client.get("/api/v1/events")
    assert resp.status_code == 200
    data = resp.get_json()
    assert isinstance(data["events"], list)
    assert len(data["events"]) >= 1


def test_get_audit_requires_auth(client):
    # Audit rows carry user_id + ip_address — anonymous access is refused.
    resp = client.get("/api/v1/audit")
    assert resp.status_code == 403


def test_get_audit_admin_session_allowed(app, client):
    from kytran_creed.auth import create_admin

    create_admin("auditor", "correct-horse-battery")
    login = client.post(
        "/login",
        data={"username": "auditor", "password": "correct-horse-battery"},
    )
    assert login.status_code == 302

    resp = client.get("/api/v1/audit")
    assert resp.status_code == 200
    assert "entries" in resp.get_json()
