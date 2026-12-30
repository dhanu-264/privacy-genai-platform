"""Authentication, authorization, tenant isolation, audit protection, config safety."""
import pytest
from sqlalchemy import select

from app.config import Settings
from app.database import ApiKey, AuditEvent, User


def test_authentication_required(env):
    assert env.chat({}).status_code == 401
    assert env.chat({"Authorization": "Bearer pgw_wrong"}).status_code == 401
    assert env.client.get("/admin/usage").status_code == 401
    assert env.client.post("/admin/auth/login", json={"email": "admin@example.test",
                                                      "password": "nope"}).status_code == 401


def test_forged_jwt_rejected(env):
    import jwt
    token = jwt.encode({"sub": "x", "exp": 9999999999}, "attacker-key-" * 4, algorithm="HS256")
    assert env.client.get("/admin/me", headers={"Authorization": f"Bearer {token}"}).status_code == 401


def test_login_is_rate_limited(env):
    codes = [env.client.post("/admin/auth/login", json={"email": "a@b.test", "password": "x"}).status_code
             for _ in range(12)]
    assert codes[-1] == 429


def test_secrets_are_hashed_and_never_listed(env):
    auth = env.key()
    secret = auth["Authorization"].split()[1]
    listed = env.client.get("/admin/keys", headers=env.admin).text
    assert secret not in listed and "key_hash" not in listed

    async def stored():
        async with env.app.state.db.session() as s:
            return ((await s.execute(select(ApiKey))).scalars().first().key_hash,
                    (await s.execute(select(User))).scalars().first().password_hash)
    key_hash, password_hash = env.client.portal.call(stored)
    assert secret not in key_hash and password_hash.startswith("$argon2")


def test_revoked_key_stops_working(env):
    auth = env.key()
    assert env.chat(auth).status_code == 200
    key_id = env.client.get("/admin/keys", headers=env.admin).json()["items"][0]["id"]
    env.client.delete(f"/admin/keys/{key_id}", headers=env.admin)
    assert env.chat(auth).status_code == 401


def test_api_keys_cannot_administer(env):
    auth = env.key()
    for path in ("/admin/usage", "/admin/keys", "/admin/audit", "/admin/models", "/admin/users"):
        assert env.client.get(path, headers=auth).status_code == 403, path


def test_role_permissions(env):
    auditor = env.user("aud@example.test", "auditor", env.tenant)
    developer = env.user("dev@example.test", "developer", env.tenant)
    assert env.chat(auditor).status_code == 403
    assert env.client.get("/admin/audit", headers=auditor).status_code == 200
    assert env.client.get("/admin/audit", headers=developer).status_code == 403
    assert env.client.get("/admin/keys", headers=developer).status_code == 403
    model = {"name": "m2", "backend": "llama_cpp", "endpoint": "http://127.0.0.1:1"}
    assert env.client.post("/admin/models", headers=developer, json=model).status_code == 403


def test_tenant_isolation(env):
    other = env.new_tenant("Other Bank")
    mine = env.chat(env.key(), "alpha").json()["x_gateway"]["request_id"]
    env.chat(env.key(other), "beta")
    intruder = env.user("ta@example.test", "tenant_admin", other)
    client = env.client
    assert client.get(f"/admin/requests/{mine}", headers=intruder).status_code == 404
    assert client.get(f"/admin/requests?tenant_id={env.tenant}", headers=intruder).status_code == 404
    for path in ("/admin/requests", "/admin/audit", "/admin/keys", "/admin/usage", "/admin/users"):
        data = client.get(path, headers=intruder).json()
        items = data.get("items", data.get("usage"))
        assert all(i["tenant_id"] == other for i in items), path
    assert client.get("/admin/overview", headers=intruder).json()["summary"]["total"] == 1
    assert client.put(f"/admin/privacy/policy?tenant_id={env.tenant}", headers=intruder,
                      json={}).status_code == 404
    victim_key = next(k["id"] for k in client.get("/admin/keys", headers=env.admin).json()["items"]
                      if k["tenant_id"] == env.tenant)
    assert client.delete(f"/admin/keys/{victim_key}", headers=intruder).status_code == 404
    assert client.get("/admin/audit/verify", headers=intruder).status_code == 403


def test_tenant_header_cannot_switch_tenant(env):
    other = env.new_tenant("Other")
    assert env.chat(env.key(), headers={"X-Tenant-ID": other}).status_code == 403


def test_tenant_admin_cannot_escalate(env):
    ta = env.user("ta@example.test", "tenant_admin", env.tenant)
    for body in ({"role": "platform_admin", "tenant_id": None},
                 {"role": "developer", "tenant_id": env.new_tenant("Zed")}):
        r = env.client.post("/admin/users", headers=ta, json={
            "email": "x@example.test", "password": "a-long-test-password", **body})
        assert r.status_code in (400, 403)
    assert env.client.put(f"/admin/tenants/{env.tenant}/limits", headers=ta, json={
        "requests_per_minute": 9999, "daily_token_quota": 1, "max_concurrent": 1,
        "max_tokens_per_request": 1}).status_code == 403


@pytest.mark.parametrize("url", ["https://api.openai.com", "http://8.8.8.8", "http://169.254.169.254",
                                 "file:///etc/passwd"])
def test_external_inference_endpoints_refused(env, url):
    r = env.client.post("/admin/models", headers=env.admin,
                        json={"name": "bad", "backend": "llama_cpp", "endpoint": url})
    assert r.status_code in (400, 503)


def test_audit_chain_detects_tampering(env):
    env.chat(env.key())
    assert env.client.get("/admin/audit/verify", headers=env.admin).json()["valid"]
    for method in ("delete", "put", "patch"):
        assert getattr(env.client, method)("/admin/audit", headers=env.admin).status_code == 405

    async def tamper():
        async with env.app.state.db.session() as s, s.begin():
            event = (await s.execute(select(AuditEvent).order_by(AuditEvent.seq))).scalars().first()
            event.actor = "someone-else"
    env.client.portal.call(tamper)
    assert env.client.get("/admin/audit/verify", headers=env.admin).json()["valid"] is False


def test_production_refuses_unsafe_config():
    with pytest.raises(RuntimeError, match="Unsafe production"):
        Settings(_env_file=None, environment="production").check_production()


def test_request_size_limit(env):
    r = env.client.post("/v1/chat/completions", headers=env.key(), content=b"x" * 1_000_001)
    assert r.status_code == 413


def test_cors_is_restricted(env):
    r = env.client.options("/v1/chat/completions", headers={
        "Origin": "https://evil.example", "Access-Control-Request-Method": "POST"})
    assert "access-control-allow-origin" not in r.headers
