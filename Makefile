.PHONY: install lint fmt test test-kind eval eval-baseline run docker-build helm-lint vendor
KIND_KUBECONFIG ?= $(HOME)/.kube/config

install:          ## dev environment
	uv sync --extra all
	uv run pre-commit install

lint:
	uv run ruff check .
	uv run ruff format --check .

fmt:
	uv run ruff check --fix .
	uv run ruff format .

test:             ## unit tests + coverage gate
	uv run pytest --cov=kubeinspector --cov-report=term-missing

test-kind:        ## integration tests against a kind cluster (needs KUBECONFIG)
	uv run pytest -m kind tests/integration --no-cov

eval:             ## eval suite with the configured LLM (creates a kind cluster)
	uv run python -m evals.run

eval-baseline:    ## eval suite with the deterministic heuristic baseline (no LLM)
	uv run python -m evals.run --model heuristic --no-fail

run:
	uv run kubeinspector serve

docker-build:
	docker build -t kubeinspector:dev .

helm-lint:
	helm lint deploy/helm/kubeinspector
	helm lint deploy/helm/kubeinspector -f deploy/helm/kubeinspector/values-write.yaml

vendor:           ## refresh vendored frontend libs (integrity-checked)
	./scripts/vendor-frontend.sh
