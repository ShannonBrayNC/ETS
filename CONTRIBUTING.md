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

Run the Explorer checks from the repository root with Node.js 22.12 or newer
within the Node.js 22 series used by CI.

```powershell
npm ci
npm run lint:explorer
npm run test:explorer
npm ci --prefix ets/explorer-ui
npm run build --prefix ets/explorer-ui
```

## Dependency Updates

Dependabot checks the root Python package and the Console and Explorer npm
packages weekly. Review update pull requests through the usual CI and review
process. Use the repository's Dependabot version update logs to confirm updates
are running after the configuration reaches the default branch.
