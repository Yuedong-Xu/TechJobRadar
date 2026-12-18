#!/bin/sh
# Phase 0 check: call each ATS list API by hand, once for a real board and once for a
# board that doesn't exist, and save the raw responses to data/samples/ (gitignored).
# What we learn from them goes into docs/sources.md.
#
# Run from the project folder:  make api-samples  (takes TJR_CONTACT_EMAIL from .env)
# or:                           sh scripts/api_samples.sh you@example.org
# (your contact email, sent in the User-Agent header)

set -eu

if [ $# -ne 1 ] || [ -z "$1" ]; then
  echo "Usage: sh scripts/api_samples.sh <your contact email>" >&2
  exit 1
fi

user_agent="TechJobRadar/0.0.1 (contact: $1)"
missing="techjobradar-no-such-board"
mkdir -p data/samples

# get NAME URL: save the response body to data/samples/NAME.json, print the status code.
get() {
  printf '%-20s HTTP ' "$1"
  curl --silent --show-error --max-time 30 --user-agent "$user_agent" \
    --output "data/samples/$1.json" --write-out '%{http_code}\n' "$2"
  sleep 1 # be polite: at most one request per second
}

get greenhouse-discord "https://boards-api.greenhouse.io/v1/boards/discord/jobs?content=true&pay_transparency=true"
get greenhouse-missing "https://boards-api.greenhouse.io/v1/boards/$missing/jobs?content=true&pay_transparency=true"
get lever-palantir "https://api.lever.co/v0/postings/palantir?mode=json"
get lever-missing "https://api.lever.co/v0/postings/$missing?mode=json"
get ashby-linear "https://api.ashbyhq.com/posting-api/job-board/linear?includeCompensation=true"
get ashby-missing "https://api.ashbyhq.com/posting-api/job-board/$missing?includeCompensation=true"
# Workable documents the first address; it redirects (HTTP 302) to the one the connector calls.
get workable-documented "https://www.workable.com/api/accounts/genetec-inc?details=true"
get workable-genetec "https://apply.workable.com/api/v1/widget/accounts/genetec-inc?details=true"
get workable-missing "https://apply.workable.com/api/v1/widget/accounts/$missing?details=true"
