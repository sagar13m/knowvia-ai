#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
umask 077
mkdir -p deploy/.secrets
chmod 700 deploy/.secrets
if [[ -e deploy/.secrets/aws.env ]]; then
  echo "Configuration already exists; not overwriting credentials."
  exit 0
fi
python3 - <<'PY'
from pathlib import Path
import re, secrets
pool = input("Existing Cognito user pool ID: ").strip()
client = input("Existing PUBLIC Cognito app client ID: ").strip()
if not re.fullmatch(r"[a-z]{2}(?:-[a-z]+)+-[0-9]_[A-Za-z0-9]+", pool):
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
p = Path("deploy/.secrets/aws.env")
with p.open("x", encoding="ascii") as f:
    f.write("\n".join(config) + "\n")
p.chmod(0o600)
print("Private staging configuration created; no paid AI calls enabled.")
PY
git check-ignore deploy/.secrets/aws.env >/dev/null || {
  echo "ERROR: configuration is not Git-ignored. Stop and fix deploy/.gitignore."; exit 1;
}
