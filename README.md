# Privacy-First Enterprise GenAI Platform

A self-hosted AI inference gateway. Applications call an OpenAI-compatible API; the gateway authenticates,
rate-limits, redacts PII, routes to a model on your own infrastructure, inspects the answer, restores approved
values and records sanitised metadata.

> **This is a prototype.** It has not had a security review, penetration test or compliance assessment. It makes
> no claim of compliance with DPDP, GDPR, HIPAA, PCI DSS, RBI guidance or any other regime.

## Verification status

| Area | Status |
|---|---|
| Backend tests (auth, RBAC, tenant isolation, limits, PII, leakage, failures, concurrency, banking flow) | Pass on SQLite + in-process Redis, and on PostgreSQL 16 + Redis |
| Inference with networking disabled (`unshare -n`, mock model server) | Pass |
| llama.cpp integration | Pass against `llama_cpp.server` with a tiny **random-weight** GGUF (output is gibberish). Not tested with a useful model |
| Production mode on PostgreSQL with the restricted DB role | Booted and served requests |
| Dashboard | Built, driven in Chrome behind nginx with the CSP; no console errors |
| nginx, Prometheus, Compose files | Syntax-validated |
| **Docker images and `docker compose up`** | **Not built or run** (no image registry access where this was written) |
| `llama-server` container, vLLM, GPU metrics, Grafana dashboard, TLS overlay | **Not run** |

## Architecture

```mermaid
flowchart TD
  C[Apps / OpenAI SDK] --> N[nginx: UI + API, TLS in prod]
  B[React dashboard] --> N
  N --> A
  subgraph GW[FastAPI gateway]
    A[Authentication + RBAC] --> R[Rate limits + quotas] --> V[Validation] --> P[PII redaction]
    P --> M[Model router] --> O[Output inspection] --> X[Controlled restoration]
  end
  M --> L[llama.cpp GGUF]
  M --> VL[vLLM, optional]
  A & R & O --> PG[(PostgreSQL: metadata, audit)]
  R & P --> RD[(Redis: counters, encrypted vault)]
  GW --> OT[OpenTelemetry] 
  GW --> PR[Prometheus] --> GF[Grafana]
```

In Compose, the backend, databases and model servers are on `internal` networks with no internet route.
Only nginx and Grafana publish ports, bound to localhost in development.

## Features

Nine dashboard pages (overview, playground with banking demo, models, privacy, API gateway, tracing, audit,
analytics, settings), light/dark, responsive. API: `/v1/chat/completions` (incl. streaming), `/v1/embeddings`,
`/v1/models`, `/v1/documents/loan-summary`, `/health`, `/metrics`, `/admin/usage` and the rest of `/admin/*`.

**Stack:** React, TypeScript, Tailwind, Recharts, Lucide · FastAPI, Pydantic, SQLAlchemy, Alembic ·
llama.cpp, vLLM · Presidio, spaCy · PostgreSQL, Redis · OpenTelemetry, Prometheus, Grafana · Docker.

## Run with Docker Compose

Needs Docker Compose 2.24+ and, at build time only, internet access for images, packages and the spaCy model.

```bash
python3 scripts/gen_env.py          # writes .env with random secrets and an admin password
docker compose up --build
```

Dashboard http://localhost:3000 · API http://localhost:8000/v1 · Grafana http://localhost:3001 (`admin` / `GRAFANA_PASSWORD`).
Without a model you get **demo mode**: `demo-simulator` returns clearly marked simulated text.

Development with reload: add `-f docker-compose.yml -f docker-compose.dev.yml`.

### Add a local model

1. Put a GGUF file from a source you trust in `models/` and verify its checksum. Nothing is auto-downloaded.
2. In `.env`: `GGUF_FILE=your.gguf`, `LLAMA_CPP_URL=http://llama:8080`.
3. `docker compose --profile model up --build`, then set it as default on the Models page.

GPU (vLLM): set `VLLM_URL=http://vllm:8000`, `VLLM_MODEL_NAME`, `VLLM_MODEL_DIR` and add
`-f docker-compose.yml -f docker-compose.gpu.yml`.

### Production

Put `tls.crt` and `tls.key` in `certs/` (readable by uid 101), set `CORS_ORIGINS` to your HTTPS origin, then
`docker compose -f docker-compose.yml -f docker-compose.prod.yml up -d --build`.
Production mode disables the simulator and API docs, and refuses to start with weak or missing secrets.

## Run without Docker

```bash
cd backend
python3 -m venv .venv && . .venv/bin/activate
pip install -r requirements-dev.txt
pip install https://github.com/explosion/spacy-models/releases/download/en_core_web_lg-3.8.0/en_core_web_lg-3.8.0-py3-none-any.whl
BOOTSTRAP_ADMIN_EMAIL=admin@example.com BOOTSTRAP_ADMIN_PASSWORD='choose-a-long-password' \
  uvicorn --factory app.main:app_factory --port 8000
# second terminal
cd frontend && npm ci && npm run dev        # http://localhost:5173
```

This uses SQLite and an in-process Redis stand-in: development only.

## Configuration

See `.env.example` and `backend/app/config.py` (the full list). Key settings: `DEMO_MODE`, `DATABASE_URL`,
`REDIS_URL`, `JWT_SECRET`, `API_KEY_PEPPER`, `AUDIT_HMAC_KEY`, `VAULT_KEY`, `METRICS_TOKEN`, `CORS_ORIGINS`,
`ALLOWED_INFERENCE_HOSTS`, `LLAMA_CPP_URL`, `VLLM_URL`, `OTLP_ENDPOINT`.

## API usage

```python
from openai import OpenAI

client = OpenAI(base_url="http://localhost:8000/v1", api_key="YOUR_API_KEY")  # create on the API Gateway page
r = client.chat.completions.create(model="local-model",
        messages=[{"role": "user", "content": "Summarize this document"}])
print(r.choices[0].message.content)
```

`local-model` (or `default`) resolves to the default model.

```bash
curl -H "Authorization: Bearer $KEY" -F file=@frontend/public/synthetic_loan_application.txt \
  http://localhost:8000/v1/documents/loan-summary
```

Dashboard users (JWT) with no tenant must send `X-Tenant-ID`. Not supported: tool/function calling, images,
`n>1` (rejected, because they would bypass redaction or are unimplemented).

## Security architecture

- API keys: 256-bit random, stored as HMAC-SHA256, shown once, expiring and revocable. Passwords: Argon2.
  Dashboard: short-lived JWT; role and tenant are re-read from the database on every request.
- Roles: `platform_admin`, `tenant_admin`, `auditor`, `developer`. API keys can only call inference.
- Tenant isolation is applied in every management query; cross-tenant lookups return 404.
- No prompt or response columns exist. Logs hold paths, IDs, counts and codes. Validation errors do not echo input.
- Audit events are HMAC-chained; on PostgreSQL the app role cannot update or delete them and triggers block the owner too.
  A database superuser can still drop triggers, and removing the newest rows is only detectable if you record the
  head hash (Audit page, "Verify integrity") somewhere external.
- Inference endpoints must resolve to private or loopback addresses; redirects and HTTP proxies are ignored.
  This is a safeguard, not a substitute for the network isolation (it does not pin DNS answers).
- TLS terminates at nginx. **Traffic inside the Compose networks is plaintext.**
- Secrets come from environment variables. Use a secrets manager for real deployments. Database disk encryption
  is your infrastructure's job; only the placeholder vault is encrypted by the application.

## PII workflow

1. All messages are scanned (Presidio, spaCy NER, custom regex with Luhn and Aadhaar checksum scoring).
2. Each value is handled per policy: `placeholder`, `mask`, `remove`, `block` or `allow`.
3. The placeholder map is Fernet-encrypted in Redis under tenant + request ID, with a TTL, and deleted after the request.
4. Output is inspected **before** restoration, so newly generated PII is caught. Inspected streams are buffered,
   so tokens arrive only after generation ends. True token streaming requires inspection `off`.
5. Only categories marked "restore" are put back (card and Aadhaar are not, by default).

### Detection limits: read before using real data

Detection is best-effort and **will miss PII**. Results with `scripts/evaluate_pii.py`
(a value counts only if fully redacted):

| Set | `en_core_web_sm` | `en_core_web_lg` (default) |
|---|---|---|
| `pii_eval.jsonl` (25 values; rules were written against it, so optimistic) | 20/25 caught, 0 false positive(s) | 25/25 caught, 1 false positive(s) |
| `pii_eval_holdout.jsonl` (15 values; not used to write rules) | 9/15 caught, 1 false positive(s) | 9/15 caught, 1 false positive(s) |

Both sets are tiny, synthetic and written by the same author as the rules, so treat them as smoke tests, not
accuracy figures. Held-out misses with the default model include "Birth date:", "His birthday is",
"(passport) number is", "last four digits of my account are", "last 4:" and an address without a PIN code.
"The company was born on ..." is wrongly flagged as a birth date. Non-English text is largely uncovered.

The large model needs about 760 MB of process memory against about 150 MB for the small one
(`SPACY_MODEL` selects it; the model must be installed).

Before production: build a labelled set from your own domain, run
`python scripts/evaluate_pii.py --data yours.jsonl --show-misses`, and use `block` for categories you cannot
afford to leak.

## Benchmarking FP16 / INT8 / INT4

Run one server per precision of the same model, then:

```bash
cd backend
GATEWAY_TOKEN=<platform admin JWT> python scripts/benchmark.py --name my-model \
  --target FP16=http://127.0.0.1:8081,../models/f16.gguf,<server pid> \
  --target INT8=http://127.0.0.1:8082,../models/q8.gguf,<server pid> \
  --target INT4=http://127.0.0.1:8083,../models/q4.gguf,<server pid> \
  --upload http://localhost:8000
```

It measures size, resident memory, time to first token, tokens/s, average and P95 latency, and keyword recall on
`scripts/eval_dataset.jsonl`. Five prompts is a smoke test: replace them with your own tasks. Quantization can
reduce accuracy, and runtime memory exceeds weight size (context cache, buffers). No results ship with the project.

## Tests

```bash
cd backend && pytest
TEST_DATABASE_URL=postgresql+psycopg://... TEST_REDIS_URL=redis://... pytest   # DESTROYS data in those databases
LLAMA_TEST_URL=http://127.0.0.1:8081 pytest app/tests/test_llama_integration.py
python scripts/make_test_gguf.py /tmp/tiny.gguf   # tiny random model for integration testing
```

## Known limitations

- One gateway worker per container. PII detection runs on the event loop, which limits concurrency.
- Dashboard latency percentiles use at most the newest 20,000 requests in the range. CPU/RAM describe the gateway
  container, not the model server. GPU metrics need `nvidia-ml-py` and device access in the gateway (not included).
- The simulator's loan summary is keyword extraction. With a real model, the eight headings and the
  no-credit-decision rule are prompted; a pattern filter removes obvious decision statements but cannot catch all.
  A human must make every credit decision.
- Scanned documents are not OCRed. Retention purge is manual.
- Unauthenticated floods are only limited by the nginx request limit.
- The Compose images use version tags (llama.cpp uses a moving tag); pin digests before deploying.

## Troubleshooting

| Symptom | Check |
|---|---|
| Startup: "Unsafe production configuration" | The message lists each setting to fix |
| "no admin created" warning | Set `BOOTSTRAP_ADMIN_*` (password 12+ chars) before first start |
| Model "unavailable" | `docker compose logs llama`; file name matches `GGUF_FILE`; rechecked every 30 s |
| `model_not_found` | Model enabled, and in the tenant's allowed list |
| 429 | `error.code` says whether it is rate, concurrency or token quota |
| `external_endpoint_forbidden` | Endpoint resolves to a public IP |
| Changed DB passwords have no effect | The Postgres init script runs only on an empty volume |

## Screenshots

In `docs/screenshots/` (synthetic data). To recapture, run the app, use the playground to create traffic, and
capture each page from the sidebar.
