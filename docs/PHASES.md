# Build log by phase

| Phase | Implemented | Main files | Verified by |
|---|---|---|---|
| 1 Architecture | Modular layout, pipeline design | `README.md`, `backend/app/` | - |
| 2 Backend, DB, auth | FastAPI, models, migrations, JWT, API keys, RBAC | `main.py`, `database.py`, `core/`, `migrations/` | `test_security.py`, migration + trigger checks |
| 3 Inference | llama.cpp, vLLM, simulator, OpenAI routing | `inference/`, `api/chat.py`, `api/embeddings.py` | `test_gateway.py`, `test_llama_integration.py` (vLLM not run) |
| 4 Privacy | Recognisers, policies, vault, output guard | `privacy/` | `test_privacy.py` |
| 5 Limits, tenants, tracing | Redis limiter, quotas, stage timings, audit chain | `core/rate_limiter.py`, `services/`, `observability/` | `test_gateway.py`, `test_security.py` |
| 6 Frontend | Nine pages | `frontend/src/` | Type check, build, Chrome walkthrough (no automated UI tests) |
| 7 Observability | Prometheus, OTel, Grafana | `deploy/` | Trace export received locally; promtool; Grafana not run |
| 8 Banking demo | Upload, redact, summarise, trace | `api/chat.py`, `frontend/public/` | end-to-end test (simulator) |
| 9 Tests | Automated suite | `backend/app/tests/` | SQLite and PostgreSQL runs |
| 10 Deployment, docs | Dockerfiles, Compose dev/prod/GPU, README | repo root, `deploy/` | Config validation only; images not built |

Bugs found and fixed during verification: contextual name detection swallowing "Customer"; an account number
classed as a card; optional filters crashing trace/audit queries; upload stream read twice; "Salary" flagged as a
name; the system prompt's placeholder example being rewritten; simulator missing risk lines.

Later hardening: DOB and passport categories, masked/partial numbers, obfuscated emails, landlines, large NER
model by default, and an evaluation harness (`backend/scripts/evaluate_pii.py`).
