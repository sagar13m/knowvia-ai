#!/usr/bin/env bash

set -euo pipefail
cd "$(dirname "$0")/.."

umask 077

mkdir -p deploy/.secrets
chmod 700 deploy/.secrets

if [[ -e deploy/.secrets/aws.env ]]; then
    echo "Configuration already exists. Not overwriting credentials."
    exit 0
fi

git check-ignore deploy/.secrets/aws.env >/dev/null || {
    echo "ERROR: Secrets directory is not Git-ignored."
    exit 1
}

read -r -p "Existing Cognito user pool ID: " pool
read -r -p "Existing PUBLIC Cognito app client ID: " client

python3 - "$pool" "$client" <<'PY'
from pathlib import Path
import re
import secrets
import sys

pool = sys.argv[1].strip()
client = sys.argv[2].strip()

if not re.fullmatch(
    r"[a-z]{2}(?:-[a-z]+)+-[0-9]_[A-Za-z0-9]+",
    pool
):
    raise SystemExit("Invalid user pool ID format.")

if not re.fullmatch(r"[A-Za-z0-9]{10,128}", client):
    raise SystemExit("Invalid app client ID format.")

region = pool.split("_", 1)[0]

config = [
    f"KNOWVIA_DB_ADMIN_PASSWORD={secrets.token_hex(32)}",
    f"KNOWVIA_DB_PASSWORD={secrets.token_hex(32)}",
    f"COGNITO_REGION={region}",
    f"COGNITO_USER_POOL_ID={pool}",
    f"COGNITO_CLIENT_ID={client}",
    "OPENAI_API_KEY=",
    "OPENAI_MODEL=gpt-4o-mini",
    "KNOWVIA_LLM_ENABLED=false",
]

path = Path("deploy/.secrets/aws.env")

with path.open("x", encoding="ascii") as file:
    file.write("\n".join(config) + "\n")

path.chmod(0o600)

print("Configuration created successfully.")
print("Secure database credentials generated.")
print("OpenAI generation is disabled by default.")
PY