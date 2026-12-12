export UV_PROJECT_ENVIRONMENT := $(CURDIR)/.pilot/medina-venv
export PYTHONDONTWRITEBYTECODE := 1

.PHONY: test proof proof-herdr proof-https proof-team
test:
	uv run --locked python -B -m unittest discover -s tests -p 'test_*.py' -v

proof:
	uv run --locked python -B tests/omp_proof.py

proof-herdr:
	uv run --locked python -B tests/omp_proof.py --herdr

proof-https:
	uv run --locked python -B tests/https_proof.py

proof-team:
	uv run --locked python -B tests/omp_proof.py --hosted --herdr
