#!/usr/bin/env bash
set -euo pipefail
for file in frontend/package.json frontend/package-lock.json frontend/Dockerfile frontend/tests/stream-client.test.mjs frontend/tests/citation-links.test.mjs frontend/tests/evaluation-report.test.mjs; do
  if [[ ! -f "$file" ]]; then
    echo "::error file=$file::Required frontend file is missing. Commit it from your working project."
    exit 1
  fi
done

# Same Node major version as the project's existing Dockerfile.
# Read-only checkout mount; npm writes only inside this disposable container.
docker run --rm \
  --mount "type=bind,src=$PWD/frontend,dst=/source,readonly" \
  -e CI=true -e NEXT_TELEMETRY_DISABLED=1 \
  node:24-alpine sh -ec '
    mkdir -p /tmp/knowvia
    cp -a /source/. /tmp/knowvia/
    cd /tmp/knowvia
    npm ci --no-fund --no-audit
    npx --no-install tsc --noEmit
    node --test tests/*.test.mjs
    # Report problems visibly without suppressing functional checks.
    # A high/critical finding still needs remediation before public deployment.
    if ! npm audit --omit=dev --audit-level=high; then
      echo "::warning::npm audit reported vulnerabilities or could not complete; review the audit output before deployment."
    fi
  '
