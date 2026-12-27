# Contributing

Use Python 3.10 in an isolated virtual environment. Install `python -m pip install -r requirements-dev.txt`, then run `pre-commit install` and `make check test`. For browser checks install Playwright and Chrome, run `make demo`, then `python validate_playground.py`. Stop with `docker compose -f compose.playground.yaml down`.

Use synthetic fixtures. For a graph change include a failing example, the expected tool and the review outcome. Explain every changed evaluation snapshot. Keep secrets and operational exports in ignored local storage. Report vulnerabilities through [SECURITY.md](SECURITY.md).
