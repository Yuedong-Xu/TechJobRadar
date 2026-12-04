#!/usr/bin/env bash
# Create the metric filters and CloudWatch alarms that email tjr-alarms (docs/aws-setup.md §7).
#
# Metric filters count matching JSON log lines into custom metrics in the TechJobRadar
# namespace; each alarm emails the SNS topic tjr-alarms when it goes to ALARM and when it
# recovers. put-metric-filter and put-metric-alarm replace what has the same name, so the
# script can be run again. tjr-lambda-errors was made in the console; it is here too so the
# setup can be rebuilt. Run it with `make create-alarms`. It changes AWS, so Claude Code asks.
set -euo pipefail

REGION=${AWS_REGION:-ca-central-1}
NAMESPACE=TechJobRadar
ACCOUNT=$(aws sts get-caller-identity --query Account --output text)
TOPIC=arn:aws:sns:$REGION:$ACCOUNT:tjr-alarms
RUNBOOK="See docs/runbook.md."

# filter FUNCTION METRIC PATTERN: count each log line of the function matching PATTERN.
filter() {
    aws logs put-metric-filter --region "$REGION" \
        --log-group-name "/aws/lambda/techjobradar-$1" --filter-name "tjr-$2" \
        --filter-pattern "$3" \
        --metric-transformations "metricName=$2,metricNamespace=$NAMESPACE,metricValue=1"
}

# Every handler ends with {"message": "lambda finished", "handler": ..., "exit_code": ...}.
for name in fetch load notify migrate; do
    filter "$name" RunsNeedingALook '{ $.message = "lambda finished" && $.exit_code = 1 }'
done
filter load SuspiciousEmpty '{ $.message = "suspicious empty*" }'
filter load LoadsSucceeded '{ $.message = "lambda finished" && $.handler = "load" && $.exit_code = 0 }'

# alarm NAME DESCRIPTION NAMESPACE METRIC PERIOD PERIODS OPERATOR THRESHOLD MISSING_DATA
alarm() {
    aws cloudwatch put-metric-alarm --region "$REGION" --alarm-name "$1" \
        --alarm-description "$2 $RUNBOOK" --namespace "$3" --metric-name "$4" \
        --statistic Sum --period "$5" --evaluation-periods "$6" --datapoints-to-alarm "$6" \
        --comparison-operator "$7" --threshold "$8" --treat-missing-data "$9" \
        --alarm-actions "$TOPIC" --ok-actions "$TOPIC" --tags Key=project,Value=techjobradar
}

alarm tjr-lambda-errors "A TechJobRadar Lambda crashed or timed out." \
    AWS/Lambda Errors 300 1 GreaterThanOrEqualToThreshold 1 notBreaching
alarm tjr-run-needs-a-look "A run finished with exit code 1: a board failed, or an alert wasn't queued or sent." \
    "$NAMESPACE" RunsNeedingALook 300 1 GreaterThanOrEqualToThreshold 1 notBreaching
alarm tjr-suspicious-empty "A board with 5 or more open postings returned none; nothing was closed." \
    "$NAMESPACE" SuspiciousEmpty 300 1 GreaterThanOrEqualToThreshold 1 notBreaching
# No data counts as breaching: if nothing runs at all, there is nothing to count.
alarm tjr-no-load-3h "No load succeeded for 3 hours: is the schedule on, and did fetch run?" \
    "$NAMESPACE" LoadsSucceeded 3600 3 LessThanThreshold 1 breaching
echo "Metric filters and alarms are in place."
