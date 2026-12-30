import json
import os

import httpx
import pytest
from cryptography.fernet import Fernet
from fakeredis import FakeAsyncRedis
from fastapi.testclient import TestClient
from sqlalchemy import create_engine

from app.config import Settings
from app.database import Base
from app.main import create_app
from app.privacy.pii_detector import PIIDetector

ADMIN = ("admin@example.test", "correct-horse-battery-staple")
PG_URL = os.environ.get("TEST_DATABASE_URL", "")      # postgresql+psycopg://...
REDIS_URL = os.environ.get("TEST_REDIS_URL", "")


@pytest.fixture(scope="session")
def detector():
    return PIIDetector(os.environ.get("TEST_SPACY_MODEL", "en_core_web_lg"))


class FakeModelServer:
    """Stands in for llama-server at the HTTP boundary and records what it received."""

    def __init__(self):
        self.received: list[dict] = []
        self.reply = None     # str, or None to echo the last user message
        self.fail = None      # "down" | "500" | "timeout"

    def handler(self, request: httpx.Request):
        if self.fail == "down":
            raise httpx.ConnectError("refused", request=request)
        if self.fail == "timeout":
            raise httpx.ReadTimeout("slow", request=request)
        if request.url.path in ("/health", "/v1/models"):
            return httpx.Response(200, json={"status": "ok"})
        if self.fail == "500":
            return httpx.Response(500)
        body = json.loads(request.content)
        self.received.append(body)
        if request.url.path == "/v1/embeddings":
            return httpx.Response(200, json={"data": [{"object": "embedding", "index": 0,
                                  "embedding": [0.1, 0.2]}], "usage": {"prompt_tokens": 3}})
        text = self.reply if self.reply is not None else body["messages"][-1]["content"]
        events = [{"choices": [{"delta": {"content": text[i:i + 3]}}]} for i in range(0, len(text), 3)]
        events.append({"choices": [{"delta": {}, "finish_reason": "stop"}]})
        events.append({"choices": [], "usage": {"prompt_tokens": 11, "completion_tokens": 7}})
        sse = "".join(f"data: {json.dumps(e)}\n\n" for e in events) + "data: [DONE]\n\n"
        return httpx.Response(200, text=sse, headers={"content-type": "text/event-stream"})


@pytest.fixture
def server():
    return FakeModelServer()


class Env:
    def __init__(self, client, server, app):
        self.client, self.server, self.app = client, server, app
        self.admin = self.login(*ADMIN)
        self.tenant = self.client.get("/admin/tenants", headers=self.admin).json()["items"][0]["id"]

    def login(self, email, password):
        r = self.client.post("/admin/auth/login", json={"email": email, "password": password})
        assert r.status_code == 200, r.text
        return {"Authorization": f"Bearer {r.json()['access_token']}"}

    def key(self, tenant=None):
        r = self.client.post("/admin/keys", headers=self.admin,
                             json={"name": "t", "application": "tests", "tenant_id": tenant or self.tenant})
        return {"Authorization": f"Bearer {r.json()['secret']}"}

    def new_tenant(self, name):
        return self.client.post("/admin/tenants", headers=self.admin, json={"name": name}).json()["id"]

    def user(self, email, role, tenant):
        r = self.client.post("/admin/users", headers=self.admin, json={
            "email": email, "password": "a-long-test-password", "role": role, "tenant_id": tenant})
        assert r.status_code == 201, r.text
        return self.login(email, "a-long-test-password")

    def chat(self, auth, content="hello", model="llama", headers=None, **extra):
        return self.client.post("/v1/chat/completions", headers={**auth, **(headers or {})},
                                json={"model": model, "messages": [{"role": "user", "content": content}], **extra})

    def limits(self, tenant=None, **changes):
        values = {"requests_per_minute": 1000, "daily_token_quota": 10**6, "max_concurrent": 50,
                  "max_tokens_per_request": 512, "allowed_models": [], **changes}
        r = self.client.put(f"/admin/tenants/{tenant or self.tenant}/limits", headers=self.admin, json=values)
        assert r.status_code == 200, r.text

    def policy(self, **changes):
        url = f"/admin/privacy/policy?tenant_id={self.tenant}"
        policy = self.client.get(url, headers=self.admin).json()["policy"]
        for key, value in changes.items():
            if key == "entities":
                for name, patch in value.items():
                    policy["entities"][name].update(patch)
            else:
                policy[key] = value
        assert self.client.put(url, headers=self.admin, json=policy).status_code == 200


@pytest.fixture
def env(tmp_path, server, detector):
    url = PG_URL or f"sqlite+aiosqlite:///{tmp_path}/test.db"
    if PG_URL:
        sync = create_engine(PG_URL)
        Base.metadata.drop_all(sync)
        sync.dispose()
    settings = Settings(
        _env_file=None, environment="test", demo_mode=True, database_url=url,
        redis_url=REDIS_URL, vault_key=Fernet.generate_key().decode(),
        bootstrap_admin_email=ADMIN[0], bootstrap_admin_password=ADMIN[1],
        llama_cpp_url="http://127.0.0.1:9999", llama_cpp_model_name="llama")
    if REDIS_URL:
        import redis
        redis.from_url(REDIS_URL).flushdb()
    app = create_app(settings, redis=None if REDIS_URL else FakeAsyncRedis(), detector=detector,
                     transport=httpx.MockTransport(server.handler))
    with TestClient(app) as client:
        yield Env(client, server, app)
