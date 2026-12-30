"""Rate limits, routing, API compatibility, failures, concurrency and the banking flow."""
import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from openai import BadRequestError, OpenAI

DEMO = Path(__file__).resolve().parents[2] / "demo" / "synthetic_loan_application.txt"


def test_requests_per_minute(env):
    env.limits(requests_per_minute=2)
    auth = env.key()
    codes = [env.chat(auth).status_code for _ in range(3)]
    assert codes == [200, 200, 429]
    assert env.chat(auth).headers["retry-after"]


def test_limits_are_per_tenant(env):
    other = env.new_tenant("Second")
    env.limits(requests_per_minute=1)
    env.chat(env.key())
    assert env.chat(env.key()).status_code == 429
    assert env.chat(env.key(other)).status_code == 200


def test_token_quota(env):
    env.limits(daily_token_quota=50, max_tokens_per_request=30)
    auth = env.key()
    assert env.chat(auth).status_code == 200  # reserves ~36, settles at the reported 18
    r = env.chat(auth)
    assert r.status_code == 429 and r.json()["error"]["code"] == "token_quota_exceeded"


def test_max_tokens_is_clamped(env):
    env.limits(max_tokens_per_request=20)
    env.chat(env.key(), max_tokens=5000)
    assert env.server.received[-1]["max_tokens"] == 20


def test_concurrent_requests_respect_rate_limit(env):
    env.limits(requests_per_minute=10)
    auth = env.key()
    with ThreadPoolExecutor(8) as pool:
        codes = list(pool.map(lambda i: env.chat(auth, f"q{i}").status_code, range(25)))
    assert codes.count(200) == 10 and codes.count(429) == 15
    assert env.client.get("/admin/audit/verify", headers=env.admin).json()["valid"]


def test_concurrent_requests_do_not_share_placeholders(env):
    auth = env.key()
    prompts = [f"PAN ABCDE{1000 + i}F" for i in range(12)]
    with ThreadPoolExecutor(6) as pool:
        replies = list(pool.map(lambda p: env.chat(auth, p).json()["choices"][0]["message"]["content"], prompts))
    assert replies == prompts


def test_model_routing_and_allow_list(env):
    auth = env.key()
    assert env.chat(auth, model="nope").status_code == 404
    assert env.chat(auth, model="local-model").json()["model"] == "llama"
    env.limits(allowed_models=["demo-simulator"])
    assert env.chat(auth, model="llama").status_code == 404
    body = env.chat(auth, model="demo-simulator").json()
    assert body["x_gateway"]["simulated"] is True and "SIMULATED" in body["choices"][0]["message"]["content"]


@pytest.mark.parametrize("failure,status", [("down", 503), ("500", 502), ("timeout", 504)])
@pytest.mark.parametrize("stream", [False, True])
def test_model_server_failures(env, failure, status, stream):
    env.server.fail = failure
    r = env.chat(env.key(), stream=stream)
    assert r.status_code == status and "error" in r.json()
    item = env.client.get("/admin/requests", headers=env.admin).json()["items"][0]
    assert item["status"] == "failed" and item["http_status"] == status


@pytest.mark.parametrize("inspection", ["redact", "off"])
def test_openai_sdk_compatibility(env, inspection):
    env.policy(output_inspection=inspection)
    key = env.key()["Authorization"].split()[1]
    client = OpenAI(base_url="http://testserver/v1", api_key=key, http_client=env.client, max_retries=0)
    messages = [{"role": "user", "content": "Customer Rahul Sharma, PAN ABCDE1234F. Say it back."}]
    response = client.chat.completions.create(model="llama", messages=messages)
    assert "ABCDE1234F" in response.choices[0].message.content and response.usage.total_tokens == 18
    chunks = list(client.chat.completions.create(model="llama", messages=messages, stream=True,
                                                 stream_options={"include_usage": True}))
    text = "".join(c.choices[0].delta.content or "" for c in chunks if c.choices)
    assert text == messages[0]["content"] and chunks[-1].usage.total_tokens == 18
    assert "llama" in [m.id for m in client.models.list()]
    with pytest.raises(BadRequestError):
        client.chat.completions.create(model="llama", messages=messages,
                                       tools=[{"type": "function", "function": {"name": "f"}}])


def test_embeddings(env):
    auth = env.key()
    body = {"model": "llama", "input": "PAN ABCDE1234F"}
    assert env.client.post("/v1/embeddings", headers=auth, json=body).status_code == 400
    model = next(m for m in env.client.get("/admin/models", headers=env.admin).json()["items"]
                 if m["name"] == "llama")
    env.client.patch(f"/admin/models/{model['id']}", headers=env.admin, json={"supports_embeddings": True})
    r = env.client.post("/v1/embeddings", headers=auth, json=body)
    assert r.status_code == 200 and env.server.received[-1]["input"] == ["PAN <PAN_1>"]


def test_trace_usage_health_metrics(env):
    rid = env.chat(env.key(), "PAN ABCDE1234F").json()["x_gateway"]["request_id"]
    trace = env.client.get(f"/admin/requests/{rid}", headers=env.admin).json()
    for stage in ("authentication", "rate_limit", "validation", "pii_detection", "routing",
                  "model_inference", "output_inspection", "restoration"):
        assert stage in trace["timings"], stage
    assert trace["prompt_tokens"] == 11 and trace["application"] == "tests" and trace["ttft_ms"] is not None
    assert env.client.get("/admin/usage", headers=env.admin).json()["usage"][0]["pii_detections"] == 1
    assert env.client.get("/health").json()["status"] == "ok"
    assert "gateway_requests_total" in env.client.get("/metrics").text
    csv = env.client.get("/admin/audit/export", headers=env.admin)
    assert csv.status_code == 200 and rid in csv.text


def test_banking_demo_end_to_end(env):
    """Upload -> extract -> redact -> infer -> inspect -> restore -> trace."""
    auth = env.key()
    data = DEMO.read_bytes()
    r = env.client.post("/v1/documents/loan-summary?model=demo-simulator",
                        headers={**auth, "X-Include-Privacy-Preview": "true"},
                        files={"file": ("loan.txt", data, "text/plain")})
    assert r.status_code == 200, r.text
    body = r.json()
    summary, info = body["choices"][0]["message"]["content"], body["x_gateway"]
    for heading in ("Applicant overview", "Employment information", "Income overview",
                    "Loan amount requested", "Existing liabilities", "Risk indicators",
                    "Missing documentation", "Suggested follow-up checks"):
        assert heading in summary
    assert info["simulated"] and info["pii"]["status"] == "detected"
    preview = info["redacted_prompt_preview"]
    for secret in ("Arjun", "Mehta", "ABCDE1234F", "50100987654321", "arjun.mehta", "98765", "Lotus"):
        assert secret not in preview, secret
    assert "Arjun Mehta" in summary and "text_extraction" in info["timings"]
    assert info["pii"]["categories"]["PERSON"] == 1 and "Salary account number" in preview
    assert "delayed by 12 days" in summary and "[PERSON" not in preview


def test_credit_decisions_are_removed(env):
    env.server.reply = "Income looks stable. I recommend approval of this loan."
    r = env.client.post("/v1/documents/loan-summary?model=llama", headers=env.key(),
                        files={"file": ("loan.txt", b"Loan amount: 5", "text/plain")})
    text = r.json()["choices"][0]["message"]["content"]
    assert "recommend approval" not in text and "human review" in text
