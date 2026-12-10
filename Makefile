.PHONY: install db api migrate publish serve web web-install api-types districts yields weather forecast climate soil load data test lint fmt

install:
	pip install -e ".[dev,api]"

db:
	docker compose up -d db

migrate:
	alembic upgrade head

# Phase 3: write this season's forecasts to the database, then serve them.
publish:
	krishicast publish

serve:
	krishicast serve --reload

# Phase 4: the website (http://localhost:5173), talking to `make serve`.
web-install:
	cd frontend && npm install

web:
	cd frontend && npm run dev

# After changing the API: refresh the schema and the frontend's generated types.
api-types:
	krishicast openapi
	cd frontend && npm run gen:api

# API + database in Docker (http://localhost:8000/docs)
api:
	docker compose up -d --build api

districts:
	krishicast districts

yields:
	krishicast yields

weather:
	krishicast weather

forecast:
	krishicast forecast

climate:
	krishicast climate

soil:
	krishicast soil

load:
	krishicast load-db

# Full phase-1 pipeline (the weather download takes a while the first time).
data: districts yields climate soil weather forecast load

test:
	pytest

lint:
	ruff check src tests
	ruff format --check src tests

fmt:
	ruff format src tests
	ruff check --fix src tests
