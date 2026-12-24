#!/usr/bin/env bash
# Creates or completes the .env that docker compose reads, so `docker compose up --build` just works.
# Never prints a secret. Safe to run again: values that are already set stay as they are.
#   scripts/init-env.sh              -> .env in the repository root (docker compose run from the root)
#   scripts/init-env.sh deploy/.env  -> for running from deploy/
set -euo pipefail
cd "$(dirname "$0")/.."
env_file=${1:-.env}
volume=online-church-project_postgres_church_data

[[ -f $env_file ]] || cp deploy/.env.example "$env_file"

has() { grep -Eq "^$1=.+" "$env_file"; }
put() {  # fill an empty KEY= line, or add the line
  if grep -Eq "^$1=$" "$env_file"; then sed -i "s|^$1=$|$1=$2|" "$env_file"; else printf '%s=%s\n' "$1" "$2" >> "$env_file"; fi
}
random() { python3 -c "import secrets; print(secrets.token_urlsafe($1))"; }

has JWT_SECRET || put JWT_SECRET "$(random 48)"

if ! has POSTGRES_PASSWORD; then
  # The database volume keeps the password it was created with; volumes made before this setting use church_secret.
  if docker info >/dev/null 2>&1 && ! docker volume inspect "$volume" >/dev/null 2>&1; then
    put POSTGRES_PASSWORD "$(random 24)"
  else
    put POSTGRES_PASSWORD church_secret
  fi
fi

# An old template had SMTP_PORT=587: without SMTP_HOST the letters go to Mailpit, which listens on its own port.
has SMTP_HOST || sed -i 's/^SMTP_PORT=.*/SMTP_PORT=/' "$env_file"

echo "$env_file is ready (JWT_SECRET and POSTGRES_PASSWORD are set; values are not shown)."
