# Contributing to ETS

## Local Setup

Use Python 3.12 or newer.

```powershell
.\.venv\Scripts\python.exe -m pip install -e ".[dev]"
```

## Checks

```powershell
.\.venv\Scripts\python.exe -m pytest
.\.venv\Scripts\python.exe -m ruff check .
```

Core protocol code must stay independent of API, persistence, and UI runtime
dependencies.

## Dependency Updates

Dependabot checks the root Python package and the Console and Explorer npm
packages weekly. Review update pull requests through the usual CI and review
process. Use the repository's Dependabot version update logs to confirm updates
are running after the configuration reaches the default branch.
