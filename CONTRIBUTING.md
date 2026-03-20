# Contributing

Thanks for contributing. A few simple guidelines to help reviewers and maintainers:

- Code changes
  - Open a branch and submit a pull request against `main` (or `master` if configured).
  - Keep changes focused and add a short description of the problem and the fix.

- Tests
  - Run unit tests locally before opening a PR:

```powershell
python -m pytest -q
```

- Formatting and linting
  - Follow existing project style. Running a formatter (e.g., `black`) and a linter (e.g., `ruff`) is appreciated but not required for small fixes.

- Running the project locally
  - Create a virtual environment and install dependencies:

```powershell
python -m venv .venv
. .venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
```

  - Example: run the ETL stage:

```powershell
python scripts/etl.py --client client_events.json --server server_logs.json --db data/warehouse.db
```

- Security & Secrets
  - Do not commit secrets or API keys. Use `.env` (listed in `.gitignore`) for local keys.

- Questions
  - Open an issue or tag the repo owner for guidance on design or acceptance criteria.

Thanks — small, well-tested PRs get merged faster.
