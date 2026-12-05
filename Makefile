.PHONY: help up down logs build backend-install migrate dev-api dev-web worker test lint fmt eval

help:
	@echo "KnowAss commands"
	@echo "  make up              docker compose up -d --build"
	@echo "  make down            docker compose down"
	@echo "  make logs            docker compose logs -f api worker"
	@echo "  make build           docker compose build"
	@echo "  make backend-install pip install -r backend/requirements.txt"
	@echo "  make migrate         alembic upgrade head"
	@echo "  make dev-api         uvicorn app.main:app --reload --port 8000"
	@echo "  make dev-web         npm run dev"
	@echo "  make worker          arq app.workers.settings.WorkerSettings"
	@echo "  make test            pytest"
	@echo "  make lint            ruff check ."
	@echo "  make eval            DATASET=... WORKSPACE_ID=... 离线评测，可加 EVAL_ARGS"

up:
	docker compose up -d --build

down:
	docker compose down

logs:
	docker compose logs -f api worker

build:
	docker compose build

backend-install:
	cd backend && pip install -r requirements.txt

migrate:
	cd backend && alembic upgrade head

dev-api:
	cd backend && uvicorn app.main:app --reload --port 8000

dev-web:
	cd frontend && npm run dev

worker:
	cd backend && arq app.workers.settings.WorkerSettings

test:
	cd backend && pytest -q

lint:
	cd backend && ruff check app tests

eval:
	cd backend && python -m app.evaluation.runner --dataset "$(DATASET)" --workspace-id "$(WORKSPACE_ID)" $(EVAL_ARGS)
