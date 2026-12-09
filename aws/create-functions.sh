#!/usr/bin/env bash
# Create the fetch, load and notify Lambdas from the image migrate already runs, once.
#
# migrate was created by hand in the console (docs/aws-setup.md §5); these three follow the
# same pattern, so they are scripted. The roles come from aws/iam/. Settings come from .env
# (TJR_BUCKET, TJR_CONTACT_EMAIL, TJR_TELEGRAM_CHAT_ID), loaded by `make create-functions`.
# A function that already exists is skipped. Afterwards run `make database-url` for load.
# It changes AWS, so Claude Code asks first.
set -euo pipefail

REGION=${AWS_REGION:-ca-central-1}
: "${TJR_BUCKET:?Set TJR_BUCKET in .env}"
: "${TJR_CONTACT_EMAIL:?Set TJR_CONTACT_EMAIL in .env}"
: "${TJR_TELEGRAM_CHAT_ID:?Set TJR_TELEGRAM_CHAT_ID in .env}"
TOKEN_PARAMETER=/techjobradar/telegram-bot-token
LOG_RETENTION_DAYS=14

ACCOUNT=$(aws sts get-caller-identity --query Account --output text)
IMAGE=$(aws lambda get-function --region "$REGION" --function-name techjobradar-migrate \
    --query Code.ImageUri --output text)
VPC=$(aws lambda get-function-configuration --region "$REGION" \
    --function-name techjobradar-migrate --query VpcConfig --output json)
SUBNETS=$(echo "$VPC" | python3 -c "import json,sys; print(','.join(json.load(sys.stdin)['SubnetIds']))")
SECURITY_GROUPS=$(echo "$VPC" | python3 -c "import json,sys; print(','.join(json.load(sys.stdin)['SecurityGroupIds']))")

# create NAME MEMORY_MB TIMEOUT_S VPC(yes|no) ENVIRONMENT
create() {
    local name=$1 memory=$2 timeout=$3 vpc=$4 environment=$5
    local function=techjobradar-$name
    if aws lambda get-function --region "$REGION" --function-name "$function" >/dev/null 2>&1; then
        echo "$function exists, skipped."
        return
    fi
    local vpc_args=()
    if [ "$vpc" = yes ]; then
        vpc_args=(--vpc-config "SubnetIds=$SUBNETS,SecurityGroupIds=$SECURITY_GROUPS")
    fi
    echo "Creating $function ..."
    aws lambda create-function --region "$REGION" --function-name "$function" \
        --package-type Image --code "ImageUri=$IMAGE" --architectures arm64 \
        --role "arn:aws:iam::$ACCOUNT:role/tjr-$name-role" \
        --image-config "Command=techjobradar.aws.handlers.$name" \
        --memory-size "$memory" --timeout "$timeout" ${vpc_args[@]+"${vpc_args[@]}"} \
        --environment "Variables={$environment}" \
        --tags project=techjobradar --query State --output text >/dev/null
    aws lambda wait function-active-v2 --region "$REGION" --function-name "$function"
}

create fetch 768 900 no "TJR_BUCKET=$TJR_BUCKET,TJR_CONTACT_EMAIL=$TJR_CONTACT_EMAIL"
create load 1024 300 yes "TJR_BUCKET=$TJR_BUCKET"
create notify 256 120 no \
    "TJR_BUCKET=$TJR_BUCKET,TJR_TELEGRAM_CHAT_ID=$TJR_TELEGRAM_CHAT_ID,TJR_TELEGRAM_TOKEN_PARAMETER=$TOKEN_PARAMETER"

# Scheduler invokes fetch asynchronously, and Lambda retries a failed asynchronous invocation
# twice by default: a crash would fetch every board up to three times in an hour. Rule 5
# allows once an hour, so fetch is never retried; the next hour runs anyway.
aws lambda put-function-event-invoke-config --region "$REGION" --function-name techjobradar-fetch \
    --maximum-retry-attempts 0 --maximum-event-age-in-seconds 3600 >/dev/null

# Lambda creates a log group on the first invocation, kept forever. Create them now with
# a retention period, so old logs don't pile up and get billed.
for name in fetch load notify migrate; do
    group=/aws/lambda/techjobradar-$name
    aws logs create-log-group --region "$REGION" --log-group-name "$group" 2>/dev/null || true
    aws logs put-retention-policy --region "$REGION" --log-group-name "$group" \
        --retention-in-days "$LOG_RETENTION_DAYS"
done
echo "Done. Logs are kept $LOG_RETENTION_DAYS days. Next: make database-url"
