#!/bin/bash
# Creates the least-privileged role the API connects with (audit table: no UPDATE/DELETE).
set -euo pipefail
psql -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB" -v pw="$APP_DB_PASSWORD" <<'SQL'
CREATE ROLE gateway_app LOGIN PASSWORD :'pw';
SQL
