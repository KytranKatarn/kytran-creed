"""Integration checks. Point CREED_TEST_PG_DSN at a disposable PostgreSQL database."""

import os
from contextlib import closing
from uuid import uuid4

import psycopg2
from psycopg2 import sql
import pytest

from kytran_creed import pg
from kytran_creed.auth import create_admin
from kytran_creed.tenant_auth import generate_api_key


@pytest.fixture
def tenant_client(monkeypatch, tmp_path):
    dsn = os.getenv("CREED_TEST_PG_DSN")
    if not dsn:
        pytest.skip("CREED_TEST_PG_DSN is required for the PostgreSQL integration test")

    from kytran_creed.app import create_app

    schema = "creed_isolation_" + uuid4().hex
    with closing(psycopg2.connect(dsn)) as admin, admin:
        with admin.cursor() as cur:
            cur.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))

    def connect():
        return psycopg2.connect(dsn, options=f"-c search_path={schema}")

    monkeypatch.setattr(pg.Config, "PG_HOST", "integration-test")
    monkeypatch.setattr(pg, "_get_pg_conn", connect)
    monkeypatch.setattr(pg, "_pg_available", False)
    monkeypatch.setattr(pg, "_institute_tenant_id", None)
    monkeypatch.setenv("REQUIRE_READ_KEYS", "true")
    try:
        app = create_app({"TESTING": True, "DB_PATH": str(tmp_path / "auth.db"), "SECRET_KEY": "test"})
        assert pg.is_pg_available(), "Fresh PostgreSQL schema initialization failed"
        with app.app_context():
            create_admin("auditor", "integration-test-password")
        yield app.test_client(), connect
    finally:
        with closing(psycopg2.connect(dsn)) as admin, admin:
            with admin.cursor() as cur:
                cur.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))


def test_postgres_events_and_institute_assessments_are_tenant_scoped(tenant_client):
    client, connect = tenant_client
    keys = {}
    assessments = {}
    with closing(connect()) as conn, conn:
        with conn.cursor() as cur:
            for slug in ("tenant-a", "tenant-b"):
                cur.execute(
                    "INSERT INTO tenants (slug, name, contact_email, status) VALUES (%s,%s,%s,'active')",
                    (slug, slug, "fixture@example.invalid"),
                )
            for slug in ("tenant-a", "tenant-b", pg.INSTITUTE_SLUG):
                raw, hashed = generate_api_key()
                cur.execute(
                    "INSERT INTO api_keys (tenant_id,key_hash) SELECT id,%s FROM tenants WHERE slug=%s",
                    (hashed, slug),
                )
                keys[slug] = {"Authorization": "Bearer " + raw}
                cur.execute(
                    """INSERT INTO governance_events (tenant_id,event_type,source_platform,agent_id,category,severity)
                       SELECT id,'agent_action',slug,'fixture','safety','info' FROM tenants WHERE slug=%s""",
                    (slug,),
                )
                cur.execute(
                    """INSERT INTO aia_assessments (tenant_id,name,purpose,affected_parties,human_oversight)
                       SELECT id,slug,'fixture','fixture','fixture' FROM tenants WHERE slug=%s RETURNING id""",
                    (slug,),
                )
                assessments[slug] = cur.fetchone()[0]

    for slug, headers in keys.items():
        result = client.get("/api/v1/events", headers=headers)
        assert result.status_code == 200
        assert [event["source_platform"] for event in result.json["events"]] == [slug]
    unregistered_key, _ = generate_api_key()
    for headers in ({}, {"Authorization": f"Bearer {unregistered_key}"}):
        result = client.get("/api/v1/events", headers=headers)
        assert result.status_code == 401
        assert result.json["success"] is False
        assert "events" not in result.json
    assert client.get("/api/v1/audit", headers=keys["tenant-a"]).status_code == 403
    assert client.get("/api/v1/audit").status_code == 403
    assert client.post("/login", data={"username": "auditor", "password": "integration-test-password"}).status_code == 302
    assert client.get("/api/v1/audit").status_code == 200
    assert client.get(f"/aia/{assessments[pg.INSTITUTE_SLUG]}").status_code == 200
    for slug in ("tenant-a", "tenant-b"):
        denied = client.get(f"/aia/{assessments[slug]}", follow_redirects=True)
        assert [(response.status_code, response.location) for response in denied.history] == [(302, "/aia/")]
        assert denied.status_code == 200
        page = denied.get_data(as_text=True)
        assert "Assessment not found." in page
        assert pg.INSTITUTE_SLUG in page
        assert slug not in page
