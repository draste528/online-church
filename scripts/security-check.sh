#!/usr/bin/env bash
# Run with preinstalled local tools. Never mount the repository or daemon socket in third-party images.
set -euo pipefail
cd "$(dirname "$0")/.."
export PYTHONPATH=.
export JWT_SECRET="$(python -c 'import secrets; print(secrets.token_urlsafe(48))')"
export POSTGRES_PASSWORD="${POSTGRES_PASSWORD:-$(python -c 'import secrets; print(secrets.token_urlsafe(24))')}"
compose=docker-compose.yml
if [[ ! -f $compose ]]; then compose=deploy/docker-compose.yml; fi
python -m pytest -q backend/tests/test_access_matrix.py backend/tests/test_auth_bypass.py
(cd frontend && npm audit --audit-level=high)
pip-audit -r backend/requirements.txt -r analytics/requirements.txt
docker compose -f "$compose" build
images="$(docker compose -f "$compose" config --images)"
for image in $images; do
  trivy image --severity CRITICAL,HIGH --exit-code 1 "$image"
done
gitleaks git --redact .
