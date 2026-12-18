#!/usr/bin/env bash
# Set DATABASE_URL on the Lambdas that use RDS (load, migrate and api, or the names given).
#
# The URL is built from the RDS endpoint and the password in SSM (/techjobradar/db-password),
# so the password never reaches the screen, a command line or the repo: it goes from SSM into
# a private temp directory read by the AWS CLI, deleted on exit. Each function's other
# environment variables are kept (update-function-configuration replaces the whole set).
#
# Run it after creating load or migrate, and after changing the password:
#   make database-url                 # load, migrate and api (skipped until it exists)
#   aws/set-database-url.sh migrate   # one function
# It changes AWS, so Claude Code asks first.
set -euo pipefail

REGION=${AWS_REGION:-ca-central-1}
INSTANCE=techjobradar
PARAMETER=/techjobradar/db-password
if [ $# -gt 0 ]; then FUNCTIONS=("$@"); else FUNCTIONS=(load migrate api); fi

HOST=$(aws rds describe-db-instances --region "$REGION" --db-instance-identifier "$INSTANCE" \
    --query 'DBInstances[0].Endpoint.Address' --output text)

umask 077
TMP=$(mktemp -d)
trap 'rm -rf "$TMP"' EXIT
aws ssm get-parameter --region "$REGION" --name "$PARAMETER" --with-decryption \
    --query Parameter.Value --output text >"$TMP/password"

updated=()
for name in "${FUNCTIONS[@]}"; do
    function=techjobradar-$name
    if ! aws lambda get-function --region "$REGION" --function-name "$function" \
        --query Configuration.FunctionName --output text >/dev/null 2>&1; then
        echo "Skipping $function: it doesn't exist yet."
        continue
    fi
    echo "Setting DATABASE_URL on $function ..."
    aws lambda get-function-configuration --region "$REGION" --function-name "$function" \
        --query 'Environment.Variables' --output json >"$TMP/variables.json"
    python3 - "$TMP" "$function" "$HOST" <<'PY'
import json, sys
from pathlib import Path
from urllib.parse import quote

tmp, function, host = Path(sys.argv[1]), sys.argv[2], sys.argv[3]
variables = json.loads((tmp / "variables.json").read_text()) or {}
password = quote((tmp / "password").read_text().strip(), safe="")
# sslmode=require: RDS for PostgreSQL 15+ refuses unencrypted connections anyway.
variables["DATABASE_URL"] = (
    f"postgresql://tjr_admin:{password}@{host}:5432/techjobradar?sslmode=require"
)
request = {"FunctionName": function, "Environment": {"Variables": variables}}
(tmp / "request.json").write_text(json.dumps(request))
PY
    # --query keeps the response, which echoes every variable, off the screen.
    aws lambda update-function-configuration --region "$REGION" \
        --cli-input-json "file://$TMP/request.json" --query LastUpdateStatus --output text >/dev/null
    aws lambda wait function-updated-v2 --region "$REGION" --function-name "$function"
    updated+=("$name")
done
echo "DATABASE_URL set on ${updated[*]}."
