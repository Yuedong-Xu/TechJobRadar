#!/usr/bin/env bash
# Create the metric filters and CloudWatch alarms that email tjr-alarms (docs/aws-setup.md §7).
#
# Metric filters count matching JSON log lines into custom metrics in the TechJobRadar
# namespace. Each alarm emails the SNS topic tjr-alarms once, when it goes to ALARM; recovery
# sends nothing (check the console), so an incident is one email, not one per hour.
# put-metric-filter and put-metric-alarm replace what has the same name, so the script can be
# run again. tjr-lambda-errors was made in the console; it is here too so the setup can be
# rebuilt. Run it with `make create-alarms`. It changes AWS, so Claude Code asks first.
set -euo pipefail

REGION=${AWS_REGION:-ca-central-1}
NAMESPACE=TechJobRadar
ACCOUNT=$(aws sts get-caller-identity --query Account --output text)
TOPIC=arn:aws:sns:$REGION:$ACCOUNT:tjr-alarms
RUNBOOK="See docs/runbook.md."
HOUR=3600

# filter FUNCTION METRIC PATTERN: count each log line of the function matching PATTERN.
filter() {
    aws logs put-metric-filter --region "$REGION" \
        --log-group-name "/aws/lambda/techjobradar-$1" --filter-name "tjr-$2" \
        --filter-pattern "$3" \
        --metric-transformations "metricName=$2,metricNamespace=$NAMESPACE,metricValue=1"
}

# Every handler ends with {"message": "lambda finished", "handler": ..., "exit_code": ...}.
# Exit code 1 means "finished, but something needs a look", not "didn't run".
for name in fetch load notify migrate; do
    filter "$name" RunsNeedingALook '{ $.message = "lambda finished" && $.exit_code = 1 }'
done
filter load SuspiciousEmpty '{ $.message = "suspicious empty*" }'
filter load LoadsFinished '{ $.message = "lambda finished" && $.handler = "load" }'
# Replaced by LoadsFinished (2026-12-05): it counted exit code 0 only, so a run that finished
# with a suspicious empty looked like no run at all.
aws logs delete-metric-filter --region "$REGION" --log-group-name /aws/lambda/techjobradar-load \
    --filter-name tjr-LoadsSucceeded 2>/dev/null || true

# alarm NAME DESCRIPTION NAMESPACE METRIC PERIOD PERIODS DATAPOINTS OPERATOR THRESHOLD MISSING
# It fires when DATAPOINTS of the last PERIODS periods breach.
alarm() {
    aws cloudwatch put-metric-alarm --region "$REGION" --alarm-name "$1" \
        --alarm-description "$2 $RUNBOOK" --namespace "$3" --metric-name "$4" \
        --statistic Sum --period "$5" --evaluation-periods "$6" --datapoints-to-alarm "$7" \
        --comparison-operator "$8" --threshold "$9" --treat-missing-data "${10}" \
        --alarm-actions "$TOPIC" --tags Key=project,Value=techjobradar
}

# A crash is always worth an email, at once.
alarm tjr-lambda-errors "A TechJobRadar Lambda crashed or timed out." \
    AWS/Lambda Errors 300 1 1 GreaterThanOrEqualToThreshold 1 notBreaching
# Runs are hourly, so these use hourly periods: with 5-minute periods an hourly event made
# the alarm flip to ALARM and back to OK every hour. A board failing once is usually the ATS
# being briefly down, so needs-a-look waits for 2 of the last 3 hours.
alarm tjr-run-needs-a-look "Runs finished with exit code 1 in 2 of the last 3 hours: a board failed, or an alert wasn't queued or sent." \
    "$NAMESPACE" RunsNeedingALook $HOUR 3 2 GreaterThanOrEqualToThreshold 1 notBreaching
alarm tjr-suspicious-empty "A board with 5 or more open postings returned none; nothing was closed." \
    "$NAMESPACE" SuspiciousEmpty $HOUR 2 1 GreaterThanOrEqualToThreshold 1 notBreaching
# No data counts as breaching: if nothing runs at all, there is nothing to count.
alarm tjr-no-load-3h "No load finished for 3 hours: is the schedule on, and did fetch run?" \
    "$NAMESPACE" LoadsFinished $HOUR 3 3 LessThanThreshold 1 breaching
# fetch requests its boards one after another, and Lambda stops it at 15 minutes (it took
# 6-10 in December 2026). Warn at 12, while there is still time to split it by source
# (docs/runbook.md). Lambda's own Duration metric, in milliseconds, the longest in the hour.
aws cloudwatch put-metric-alarm --region "$REGION" --alarm-name tjr-fetch-slow \
    --alarm-description "A fetch took over 12 minutes; Lambda stops it at 15. $RUNBOOK" \
    --namespace AWS/Lambda --metric-name Duration \
    --dimensions Name=FunctionName,Value=techjobradar-fetch \
    --statistic Maximum --period $HOUR --evaluation-periods 1 --datapoints-to-alarm 1 \
    --comparison-operator GreaterThanThreshold --threshold 720000 \
    --treat-missing-data notBreaching \
    --alarm-actions "$TOPIC" --tags Key=project,Value=techjobradar
echo "Metric filters and alarms are in place."
