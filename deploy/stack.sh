#!/usr/bin/env bash
# Always use the isolated AWS project, never the local development database.
set -euo pipefail
cd "$(dirname "$0")/.."
[[ -f deploy/.secrets/aws.env ]] || { echo "Run bash deploy/setup-env.sh first."; exit 1; }
exec sudo docker compose -p knowvia-aws --env-file deploy/.secrets/aws.env -f docker-compose.aws.yml "$@"
