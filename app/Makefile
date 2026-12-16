export UV_PROJECT_ENVIRONMENT := $(CURDIR)/../.pilot/medina-venv
export PYTHONDONTWRITEBYTECODE := 1

.PHONY: check check-core test proof proof-herdr proof-https proof-team proof-session proof-vm proof-enterprise proof-knowledge proof-notify proof-five
test:
	uv run --locked python -B -m unittest discover -s tests -p 'test_*.py' -v

check-core: test proof-https proof-five
	uv run --locked python -B tests/notify_proof.py

check: check-core proof-knowledge proof-session proof-enterprise proof proof-herdr proof-team
	uv run --locked python -B tests/omp_notify_proof.py

proof-five:
	uv run --locked python -B tests/five_proof.py

proof-notify:
	uv run --locked python -B tests/notify_proof.py
	uv run --locked python -B tests/omp_notify_proof.py

proof:
	uv run --locked python -B tests/omp_proof.py

proof-herdr:
	uv run --locked python -B tests/omp_proof.py --herdr

proof-https:
	uv run --locked python -B tests/https_proof.py

proof-knowledge:
	uv run --locked python -B tests/knowledge_proof.py

proof-team:
	uv run --locked python -B tests/omp_proof.py --hosted --herdr

proof-session:
	uv run --locked python -B tests/session_proof.py

proof-vm:
	uv run --locked python -B -m unittest discover -s tests -p 'session_vm_proof.py' -v

proof-enterprise:
	uv run --locked python -B -m unittest discover -s tests -p 'enterprise_proof.py' -v
