# Load .env if it exists and export its variables (e.g. DATABASE_URL) to every command.
-include .env
export

PYTHON ?= python
CONDA_ENV := techjobradar
# npm from the conda env first (Node 24 is installed there), even if the shell's PATH puts
# another Node ahead of it. Runs in frontend/.
NPM = PATH="$(CONDA_PREFIX)/bin:$$PATH" npm --prefix frontend

.PHONY: setup db-up db-down db-migrate api web web-check check-counts discover api-samples fetch load alert alert-preview telegram-chat-id run test lint image lambda-try deploy deploy-web create-functions create-alarms database-url upload-config

# Install the package into the active conda env, create .env, start PostgreSQL.
setup:
	@if [ "$$CONDA_DEFAULT_ENV" != "$(CONDA_ENV)" ]; then \
		echo "Active conda env is '$$CONDA_DEFAULT_ENV'. Run 'conda activate $(CONDA_ENV)' first."; \
		exit 1; \
	fi
	$(PYTHON) -m pip install -e ".[dev]"
	$(NPM) ci
	@[ -f .env ] || (cp .env.example .env && echo "Created .env from .env.example")
	docker compose up -d --wait

# Start PostgreSQL and wait until it is healthy (e.g. after a reboot).
db-up:
	docker compose up -d --wait

# Stop PostgreSQL. Data in the named volume is kept.
db-down:
	docker compose down

# Apply pending SQL migrations in filename order.
db-migrate:
	$(PYTHON) -m techjobradar.db.migrate

# Find job boards from every seed source (seeds.yaml, seed_links.txt, SimplifyJobs, yc-oss); writes data/discovery/.
discover:
	$(PYTHON) -m techjobradar.cli discover

# Call each job-board API once for a real board and once for a missing one; saves to data/samples/.
api-samples:
	@[ -n "$(TJR_CONTACT_EMAIL)" ] || { echo "Set TJR_CONTACT_EMAIL in .env first."; exit 1; }
	@sh scripts/api_samples.sh "$(TJR_CONTACT_EMAIL)"  # @: don't print the email

# Fetch every board in config/watchlist.yaml once; raw responses go to data/raw/, logs to data/logs/.
fetch:
	$(PYTHON) -m techjobradar.cli fetch

# Load every raw file in data/raw/ not loaded yet into PostgreSQL, oldest run first.
load:
	$(PYTHON) -m techjobradar.cli load

# Send each new posting that matches config/alerts.yaml to Telegram, once (docs/alerts.md).
alert:
	$(PYTHON) -m techjobradar.cli alert

# Print what `make alert` would send now. Sends and records nothing; needs no Telegram settings.
alert-preview:
	$(PYTHON) -m techjobradar.cli alert --preview

# Check the bot token, print the bot's link, and show who messaged it lately (docs/alerts.md).
telegram-chat-id:
	$(PYTHON) -m techjobradar.cli telegram-chat-id

# One full local cycle: fetch every watched board, load the results, then send alerts.
run:
	$(PYTHON) -m techjobradar.cli run

# Serve the dashboard's API on http://localhost:8000 (docs at /docs); reloads on code changes.
api:
	$(PYTHON) -m uvicorn techjobradar.api.app:app --reload --port 8000

# Serve the dashboard on http://localhost:5173, reloading on changes; /api goes to `make api`.
web:
	$(NPM) run dev

# Check the dashboard's code (oxlint) and build it into frontend/dist, as CI does.
web-check:
	$(NPM) run lint
	$(NPM) run build

# Recompute the Market page's numbers straight from core.*, without the mart views, in the
# local database (sql/check_counts.sql). Compare with the page or GET /api/market.
check-counts:
	docker compose exec -T postgres sh -c 'psql -U "$$POSTGRES_USER" -d "$$POSTGRES_DB" -X -q -P pager=off' < sql/check_counts.sql

test:
	$(PYTHON) -m pytest

lint:
	$(PYTHON) -m ruff check .
	$(PYTHON) -m ruff format --check .

# AWS (Step 6, docs/aws-setup.md).

# Build the Lambda image for arm64, locally. Free: nothing leaves the laptop.
image:
	docker build --platform linux/arm64 --provenance=false -f aws/Dockerfile -t techjobradar-lambda:local .

# Run the image as Lambda would, and invoke its migrate handler on a throwaway local database.
lambda-try: image
	aws/try-local.sh

# Push the image to ECR and point the five Lambdas at it. Changes AWS.
deploy:
	aws/deploy.sh

# Build the dashboard and publish it to the site bucket behind CloudFront. Changes AWS.
deploy-web:
	PATH="$(CONDA_PREFIX)/bin:$$PATH" aws/deploy-web.sh

# Create the fetch, load and notify Lambdas once, like migrate, with settings from .env. Changes AWS.
create-functions:
	aws/create-functions.sh

# Create the log metric filters and the CloudWatch alarms that email tjr-alarms. Changes AWS.
create-alarms:
	aws/create-alarms.sh

# Set DATABASE_URL on load, migrate and api from the RDS endpoint and the password in SSM. Changes AWS.
database-url:
	aws/set-database-url.sh

# Upload the watchlists and alert rules to s3://$TJR_BUCKET/config/. Changes AWS.
upload-config:
	@[ -n "$(TJR_BUCKET)" ] || { echo "Set TJR_BUCKET in .env first."; exit 1; }
	aws s3 cp config/watchlist.yaml s3://$(TJR_BUCKET)/config/watchlist.yaml
	aws s3 cp config/watchlist.auto.yaml s3://$(TJR_BUCKET)/config/watchlist.auto.yaml
	aws s3 cp config/alerts.yaml s3://$(TJR_BUCKET)/config/alerts.yaml
