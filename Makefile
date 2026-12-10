# Shortcuts for local work. Scripts in scripts/ do the real work (run from the repo root).
#   make dev-up | dev-down | test | lint | build TAG=<sha> | k8s-up | deploy TAG=<sha> | smoke | netpol | chmod
SHELL := /bin/bash
TAG ?= $(shell git rev-parse --short=7 HEAD 2>/dev/null || echo dev)

.PHONY: dev-up dev-down test lint build push k8s-up migrate deploy smoke netpol rollback load chmod recover

dev-up: ## start DBs + Part A services with docker compose
	@test -f .env || { echo "copy .env.example to .env and fill the passwords first"; exit 1; }
	docker compose up -d --build
	docker compose ps

dev-down: ## stop compose (named volumes are kept)
	docker compose down

test: ## every pytest suite (libs, services, jobs, eval/retrieval, tests/behaviour)
	bash scripts/test_all.sh

lint: ## ruff + mypy (same as CI)
	ruff check .
	ruff format --check .
	MYPYPATH=libs/contracts:libs/common mypy --config-file pyproject.toml libs/contracts/contracts libs/common/common
	@rc=0; for d in services/*/ jobs/*/; do d=$${d%/}; [ -d $$d/src ] || continue; (cd $$d && mypy --config-file $(CURDIR)/pyproject.toml src) || rc=1; done; exit $$rc

build: ## build every image: make build TAG=<sha>
	bash scripts/build_images.sh $(TAG)

push: ## push every image to ghcr.io (docker login ghcr.io first)
	bash scripts/push_images.sh $(TAG)

k8s-up: ## minikube (calico, ingress, metrics-server) + manifests + migrations
	bash scripts/minikube_up.sh
	@kubectl -n idea-validator get secret app-secrets >/dev/null 2>&1 || { echo "create app-secrets first (command printed above), then re-run make k8s-up"; exit 1; }
	bash scripts/apply_k8s.sh $(TAG)
	bash scripts/run_migrations.sh $(TAG)
	kubectl -n idea-validator get pods

migrate: ## run the alembic Jobs with TAG
	bash scripts/run_migrations.sh $(TAG)

deploy: ## roll every deployment/cronjob to TAG: make deploy TAG=<sha>
	bash scripts/apply_k8s.sh $(TAG)
	bash scripts/deploy.sh $(TAG)

smoke: ## /ready of every service (+ one validate run when the gateway exists)
	bash scripts/smoke_test.sh

netpol: ## NetworkPolicy test: verdict cannot reach the internet, tools can
	bash scripts/netpol_test.sh

rollback: ## undo the last deploy
	bash scripts/rollback.sh

load: ## load test + kubectl top samples (N=20 C=5)
	bash scripts/load.sh

recover: ## after a laptop reboot: Ollama bridge, kind node, stuck pods, stale hostPort rules
	bash scripts/local_recover.sh

chmod: ## mark scripts executable on disk and in git (git cannot store +x from Windows otherwise)
	chmod +x scripts/*.sh
	git update-index --chmod=+x scripts/*.sh
