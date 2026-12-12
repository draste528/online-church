#!/usr/bin/env bash
# Проверка безопасности одной командой из корня репозитория:
#   ./scripts/security-check.sh 2>&1 | tee docs/security/security-check.txt
# Нужны: Docker, Python 3.12 с зависимостями backend/analytics (pip install -r backend/requirements.txt
# -r analytics/requirements.txt pytest httpx), Node.js 20. На Windows запускайте в Git Bash или WSL.
# Скрипт завершается с ошибкой, если упал тест, найдена критичная или высокая уязвимость или секрет.
set -euo pipefail

cd "$(dirname "$0")/.."
export PYTHONPATH=.
# Compose не стартует без JWT_SECRET; для сборки и сканирования образов хватает одноразового значения.
export JWT_SECRET="${JWT_SECRET:-$(python -c 'import secrets; print(secrets.token_urlsafe(48))')}"

# Файл compose лежит в корне; если его перенесли (ветка report-5-5: deploy/), берём новое место.
if [ -f docker-compose.yml ]; then COMPOSE_FILE=docker-compose.yml; else COMPOSE_FILE=deploy/docker-compose.yml; fi

step() { printf '\n=== %s ===\n' "$1"; }

step "1/6 Тесты доступа и обхода авторизации (матрица доступа, TE-003)"
python -m pytest -q backend/tests/test_access_matrix.py backend/tests/test_auth_bypass.py

step "2/6 Зависимости клиента (npm audit, high и critical)"
(cd frontend && npm ci --ignore-scripts --no-fund && npm audit --audit-level=high)

step "3/6 Зависимости сервера и аналитики (pip-audit)"
docker run --rm -v "$PWD":/repo -w /repo python:3.12-slim sh -c \
  "pip install -q pip-audit && pip-audit -r backend/requirements.txt -r analytics/requirements.txt"

step "4/6 Сборка образов"
docker compose -f "$COMPOSE_FILE" build

step "5/6 Образы (Trivy, критичные и высокие уязвимости)"
for image in $(docker compose -f "$COMPOSE_FILE" config --images); do
  echo "--- $image"
  docker run --rm -v /var/run/docker.sock:/var/run/docker.sock aquasec/trivy:latest \
    image --severity CRITICAL,HIGH --exit-code 1 "$image"
done

step "6/6 Секреты во всей истории репозитория (Gitleaks)"
if [ ! -d .git ]; then
  echo "Нет папки .git: Gitleaks ничего бы не проверил. Запускайте из корня клона." >&2
  exit 1
fi
echo "Коммитов в истории: $(git rev-list --all --count)"  # должно быть больше нуля
docker run --rm -v "$PWD":/repo zricethezav/gitleaks:latest detect --source /repo --verbose

echo
echo "OK: проверки завершены без критичных и высоких замечаний."
echo "ZAP Baseline запускается отдельно, против стенда из docker compose up:"
echo "  docker run --rm -v \"\$PWD/docs/security:/zap/wrk\" ghcr.io/zaproxy/zaproxy:stable \\"
echo "    zap-baseline.py -t http://host.docker.internal:3000 -r zap-baseline.html"
