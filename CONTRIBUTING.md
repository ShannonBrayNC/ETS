# Contributing to ETS

## Local Setup

Use Python 3.12 or newer. Run the setup command from the repository root.

Declare ETS Python runtime dependencies and extras in [pyproject.toml](pyproject.toml).
Use the development extra for local API and test dependencies.

```powershell
.\.venv\Scripts\python.exe -m pip install -e ".[dev]"
```

The Python package source lives in the repository-root `ets/` directory.

## Checks

```powershell
.\.venv\Scripts\python.exe -m pytest
.\.venv\Scripts\python.exe -m ruff check .
```

Core protocol code must stay independent of API, persistence, and UI runtime
dependencies.
