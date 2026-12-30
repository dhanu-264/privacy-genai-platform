#!/usr/bin/env python3
"""Create .env with random secrets. Standard library only; never overwrites."""
import base64
import os
import secrets
import sys
from pathlib import Path

root = Path(__file__).resolve().parents[1]
target = root / ".env"
if target.exists():
    sys.exit(".env already exists; not overwriting")
admin = secrets.token_urlsafe(15)
values = {name: secrets.token_urlsafe(48) for name in ("JWT_SECRET", "API_KEY_PEPPER", "AUDIT_HMAC_KEY")}
values |= {name: secrets.token_hex(24) for name in
           ("POSTGRES_PASSWORD", "APP_DB_PASSWORD", "REDIS_PASSWORD", "METRICS_TOKEN", "GRAFANA_PASSWORD")}
values["VAULT_KEY"] = base64.urlsafe_b64encode(os.urandom(32)).decode()
values |= {"BOOTSTRAP_ADMIN_EMAIL": "admin@example.com", "BOOTSTRAP_ADMIN_PASSWORD": admin}
text = (root / ".env.example").read_text()
lines = [f"{line.split('=')[0]}={values[line.split('=')[0]]}" if line.split("=")[0] in values else line
         for line in text.splitlines()]
with os.fdopen(os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as f:
    f.write("\n".join(lines) + "\n")
print(f"Wrote {target}\nSign in as admin@example.com with the BOOTSTRAP_ADMIN_PASSWORD in that file.")
