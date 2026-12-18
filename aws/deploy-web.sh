#!/usr/bin/env bash
# Build the dashboard (frontend/) and publish it: S3 holds the files, CloudFront serves them.
#
# Two uploads, because the two kinds of file age differently:
# - assets/*: Vite puts a hash of each file's content in its name (index-CN5RC6ol.js), so a
#   changed file gets a new name. Browsers and CloudFront may keep them a year (immutable).
# - index.html: always the same name, and it names the current assets, so it must never be
#   cached stale: no-cache makes every visit check for a newer one.
# Then CloudFront is told to drop its copies (an invalidation of /*, free for the first 1,000
# paths a month), so the new page shows at once.
#
# Needs `aws login`, TJR_SITE_BUCKET and TJR_DISTRIBUTION_ID in .env (docs/aws-setup.md).
# Run it with `make deploy-web`. It changes AWS, so Claude Code asks first.
set -euo pipefail

: "${TJR_SITE_BUCKET:?Set TJR_SITE_BUCKET in .env first.}"
: "${TJR_DISTRIBUTION_ID:?Set TJR_DISTRIBUTION_ID in .env first.}"
NPM=(npm --prefix frontend)

"${NPM[@]}" ci
"${NPM[@]}" run build

echo "Uploading to s3://$TJR_SITE_BUCKET ..."
aws s3 sync frontend/dist/assets "s3://$TJR_SITE_BUCKET/assets" --delete \
    --cache-control "public, max-age=31536000, immutable"
aws s3 sync frontend/dist "s3://$TJR_SITE_BUCKET" --delete --exclude "assets/*" \
    --cache-control "no-cache"

echo "Invalidating CloudFront's cache ..."
aws cloudfront create-invalidation --distribution-id "$TJR_DISTRIBUTION_ID" --paths "/*" \
    --query Invalidation.Id --output text
echo "Published. The page updates within a minute or two."
