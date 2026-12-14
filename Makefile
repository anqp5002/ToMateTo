.PHONY: check-discovery check-service-kit check-contract check-boundaries

# Sprint A tests the Discovery subgraph in-process. Sprint B (B-Duy1) adds
# docker compose up and a curl smoke test once discovery.yml is available.
check-discovery:
	cd backend && ruff check src/tomateto/services/discovery tests/unit/discovery tests/integration/discovery tests/integration/assistant
	cd backend && ruff format --check src/tomateto/services/discovery tests/unit/discovery tests/integration/discovery tests/integration/assistant
	cd backend && mypy src/tomateto/services/discovery
	cd backend && REQUIRE_POSTGRES=1 pytest -q tests/unit/discovery tests/integration/discovery tests/integration/assistant
	$(MAKE) check-boundaries

check-service-kit:
	cd backend && ruff check src/tomateto/service_kit tests/unit/service_kit
	cd backend && mypy src/tomateto/service_kit
	cd backend && pytest -q tests/unit/service_kit

check-contract:
	cd backend && pytest -q tests/contract

check-boundaries:
	cd backend && PYTHONPATH=src lint-imports --config .importlinter
