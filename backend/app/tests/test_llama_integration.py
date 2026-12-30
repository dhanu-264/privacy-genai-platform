"""Real llama.cpp server, no mocks. Set LLAMA_TEST_URL to enable."""
import os

import httpx
import pytest
from cryptography.fernet import Fernet
from fakeredis import FakeAsyncRedis
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app

from .conftest import ADMIN, Env

URL = os.environ.get("LLAMA_TEST_URL")


@pytest.mark.skipif(not URL, reason="LLAMA_TEST_URL not set")
@pytest.mark.parametrize("stream", [False, True])
def test_real_llama_cpp(tmp_path, detector, stream):
    settings = Settings(_env_file=None, environment="test", database_url=f"sqlite+aiosqlite:///{tmp_path}/l.db",
                        redis_url="", vault_key=Fernet.generate_key().decode(), bootstrap_admin_email=ADMIN[0],
                        bootstrap_admin_password=ADMIN[1], llama_cpp_url=URL, llama_cpp_model_name="llama")
    with TestClient(create_app(settings, redis=FakeAsyncRedis(), detector=detector)) as client:
        env = Env(client, None, None)
        r = env.chat(env.key(), "PAN ABCDE1234F", max_tokens=8, stream=stream)
        assert r.status_code == 200, r.text
        record = client.get("/admin/requests", headers=env.admin).json()["items"][0]
        assert record["status"] == "success" and record["inference_ms"] > 0 and not record["simulated"]
