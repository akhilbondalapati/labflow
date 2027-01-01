.DEFAULT_GOAL := help

# A second stack with its own database and ports, for tests that change things. The tests know it by
# this name as well (frontend/e2e/stack.ts).
E2E := COMPOSE_PROJECT_NAME=labflow-e2e DB_PORT=5434 API_PORT=8002 WEB_PORT=8082 docker compose

.PHONY: help setup up down watch logs dev-api dev-worker dev-web migrate data data-week data-million ingest detect forecast types benchmark benchmark-indexes benchmark-ingestion benchmark-api benchmark-anomalies benchmark-forecasts charts screenshots check lint test test-unit e2e audit build

help: ## Show this help
	@grep -hE '^[a-z0-9-]+:.*## ' $(MAKEFILE_LIST) | awk -F ':.*## ' '{printf "  %-20s %s\n", $$1, $$2}'

setup: ## Create .env and install all dependencies
	@test -f .env || cp .env.example .env
	cd backend && uv sync --locked
	cd simulation && uv sync --locked
	cd frontend && npm ci

up: ## Build and start the full stack, then wait until it is healthy
	docker compose up --build --detach --wait

down: ## Stop the stack and keep the database volume
	docker compose down

watch: ## Run the stack and apply source edits as they are saved
	docker compose watch

logs: ## Follow logs from all services
	docker compose logs --follow

dev-api: ## Run the API on the host with reload (stop the api and worker containers first)
	docker compose up --detach --wait db
	cd backend && uv run --env-file ../.env python -m app.migrate
	cd backend && uv run --env-file ../.env uvicorn --factory app.main:create_app --reload --port 8001

dev-worker: ## Run the worker on the host, for files uploaded to `make dev-api`
	cd backend && uv run --env-file ../.env python -m app.worker

dev-web: ## Run the frontend on the host with hot reload, at localhost:5174
	cd frontend && npm run dev

migrate: ## Update the database schema (`make up` does this too)
	docker compose up --detach --wait db
	docker compose run --build --rm migrate

data: ## Generate the default synthetic dataset in data/default
	cd simulation && uv run python -m labsim --out ../data/default --force

data-week: ## Generate seven daily files that follow the default dataset, to try the upload
	# Its records get other numbers, because those of the default dataset belong to other tests.
	cd simulation && uv run python -m labsim --days 187 --partition day --first-id 1000001 --out ../data/longer --force
	mkdir -p data/week
	cp $$(ls data/longer/source/* | tail -7) data/week

data-million: ## Generate about one million records in data/million
	cd simulation && uv run python -m labsim --config configs/million.toml --out ../data/million --force

ingest: ## Load the catalog, then the default dataset (run `make data` and `make up` first)
	cd backend && uv run --env-file ../.env python -m app.ingestion catalog
	cd backend && uv run --env-file ../.env python -m app.ingestion files ../data/default/source

detect: ## Look for anomalies in everything that was ingested
	cd backend && uv run --env-file ../.env python -m app.anomaly_detection

forecast: ## Forecast the workload of the next seven days from everything that was ingested
	cd backend && uv run --env-file ../.env python -m app.forecasting

types: ## Generate the frontend's types from the API (run it after changing the API)
	cd backend && uv run python -m app.openapi
	cd frontend && npm run types

benchmark: benchmark-indexes benchmark-ingestion benchmark-api benchmark-anomalies benchmark-forecasts ## Run all benchmarks, one after another (about 25 minutes)

benchmark-indexes: ## Time the named queries with and without indexes (about 1 minute)
	cd simulation && uv run python -m labsim --config configs/clean-million.toml --out ../data/clean-million --force
	docker compose up --detach --wait db
	cd backend && PYTHONPATH=.:../benchmarks uv run --env-file ../.env python ../benchmarks/index_benchmark.py \
		../data/clean-million/source/records.csv --out ../benchmarks/results/index_benchmark.json

benchmark-ingestion: data-million ## Time ingestion by method, batch size and file size (about 12 minutes)
	docker compose up --detach --wait db
	cd backend && PYTHONPATH=.:../benchmarks uv run --env-file ../.env python ../benchmarks/ingestion_benchmark.py \
		../data/million/source/records.csv --out ../benchmarks/results/ingestion_benchmark.json

benchmark-api: data-million ## Time the API with several clients at once (about 5 minutes)
	docker compose up --detach --wait db
	cd backend && PYTHONPATH=.:../benchmarks uv run --env-file ../.env python ../benchmarks/api_benchmark.py \
		../data/million/source/records.csv --out ../benchmarks/results/api_benchmark.json

benchmark-anomalies: ## Score anomaly detection on ten datasets with a known answer (about 2 minutes)
	docker compose up --detach --wait db
	cd backend && OMP_NUM_THREADS=1 PYTHONPATH=.:../benchmarks uv run --env-file ../.env python \
		../benchmarks/anomaly_benchmark.py --out ../benchmarks/results/anomaly_evaluation.json

benchmark-forecasts: ## Compare forecasting methods on ten datasets (about 3 minutes)
	docker compose up --detach --wait db
	cd backend && OMP_NUM_THREADS=1 PYTHONPATH=.:../benchmarks uv run --env-file ../.env python \
		../benchmarks/forecast_benchmark.py --out ../benchmarks/results/forecast_evaluation.json

charts: ## Draw the charts of the documentation from the saved benchmark results
	cd backend && PYTHONPATH=.:../benchmarks uv run python ../benchmarks/charts.py

screenshots: ## Take the pictures of the documentation from the running stack (after the steps in the README)
	cd frontend && npx playwright install --only-shell chromium && node screenshots.ts "http://$$(docker compose port web 8080)"

check: lint test build ## Run everything CI runs, except what needs the full stack (`make e2e`) and `make audit`

lint: ## Lint and type-check every project
	cd backend && uv run ruff format --check . ../benchmarks && uv run ruff check . ../benchmarks && uv run mypy
	cd simulation && uv run ruff format --check . && uv run ruff check . && uv run mypy
	cd frontend && npm run types:check && npm run lint && npm run typecheck

test: ## Run all tests with coverage (starts the database)
	cd simulation && uv run pytest --cov
	docker compose up --detach --wait db
	cd backend && LABFLOW_TEST_DATABASE_URL="postgresql+psycopg://labflow:labflow@$$(docker compose port db 5432)/labflow_test" uv run pytest --cov
	cd frontend && npm test

test-unit: ## Run only the backend tests that need no database
	cd backend && uv run pytest -m "not integration"

e2e: ## Test the whole system in a real browser, next to your own stack (about 3 minutes)
	cd simulation && uv run python -m labsim --days 70 --laboratories 2 --out ../data/e2e --force
	$(E2E) down --volumes
	$(E2E) up --build --detach --wait
	cd frontend && npx playwright install --only-shell chromium && npm run e2e
	$(E2E) down --volumes --rmi local

audit: ## Look up known vulnerabilities of all dependencies
	cd frontend && npm audit
	cd simulation && uv audit --locked --preview-features audit-command
	# Pillow comes with matplotlib, which only draws the charts of the documentation. The flaw is in a
	# function that LabFlow does not use. This fails again as soon as there is a fix to install.
	cd backend && uv audit --locked --preview-features audit-command --ignore-until-fixed GHSA-rr9w-vmjp-9cg9

build: ## Build the production frontend bundle
	cd frontend && npm run build
