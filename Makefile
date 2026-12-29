.PHONY: check test replay demo monitor
check:
	ruff check *.py evaluations
	ruff format --check *.py evaluations
	mypy --strict contracts.py routing.py
test:
	coverage run --source=. --omit='test*,validate*,care/*,local/*,.venv/*' -m unittest -q
	coverage xml
	coverage report --fail-under=60
replay:
	python -m evaluations.run
	git diff --exit-code -- evaluations/rules.json
demo:
	docker compose -f compose.playground.yaml up --build --wait
monitor:
	GRAFANA_PASSWORD=$$(openssl rand -hex 24) docker compose -f compose.playground.yaml -f compose.monitoring.yaml up --build --wait
