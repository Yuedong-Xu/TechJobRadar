#!/usr/bin/env bash
# Build the Lambda image, push it to ECR, and point the four functions at it.
#
# The image is tagged with the git commit, and the script refuses to run with uncommitted
# changes, so what runs on AWS is always a commit you can check out. Needs `aws login` first,
# the ECR repository `techjobradar` and the functions techjobradar-{fetch,load,notify,migrate}
# (docs/aws-setup.md). Run it with `make deploy`. It changes AWS, so Claude Code asks first.
set -euo pipefail

REGION=${AWS_REGION:-ca-central-1}
REPOSITORY=techjobradar
FUNCTIONS=(fetch load notify migrate)

if ! git diff --quiet HEAD --; then
    echo "Uncommitted changes: commit them first, so the image matches a commit." >&2
    exit 1
fi
TAG=$(git rev-parse --short HEAD)
ACCOUNT=$(aws sts get-caller-identity --query Account --output text)
REGISTRY=$ACCOUNT.dkr.ecr.$REGION.amazonaws.com
IMAGE=$REGISTRY/$REPOSITORY:$TAG

echo "Building $IMAGE ..."
# --provenance=false: Lambda accepts a plain image manifest, not the attestation index
# that buildx adds by default.
docker build --platform linux/arm64 --provenance=false -f aws/Dockerfile -t "$IMAGE" .

echo "Pushing to ECR ..."
aws ecr get-login-password --region "$REGION" \
    | docker login --username AWS --password-stdin "$REGISTRY"
docker push "$IMAGE"

for name in "${FUNCTIONS[@]}"; do
    echo "Updating techjobradar-$name ..."
    aws lambda update-function-code --region "$REGION" \
        --function-name "techjobradar-$name" --image-uri "$IMAGE" --output text \
        --query 'LastUpdateStatus' >/dev/null
    aws lambda wait function-updated-v2 --region "$REGION" --function-name "techjobradar-$name"
done
echo "Deployed $TAG to ${FUNCTIONS[*]}."
