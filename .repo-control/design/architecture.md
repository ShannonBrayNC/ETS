# ETS architecture

ETS records evidence events in an append-only transparency log. Producers submit
an event or register an artifact, and reviewers use tree heads and proofs to
verify what the log committed. Artifact registrations retain hashes and metadata.
Producers keep the original evidence bytes in their evidence storage.

## Runtime components

| Component | Responsibility |
| --- | --- |
| [Protocol core](../../ets/core) | Defines event canonicalization, hashing, Merkle trees, and proof construction and verification. API, CLI, SDK, and product integrations reuse this implementation. |
| [FastAPI service](../../ets/api/app.py) | Applies authentication and authorization, validates writes, and serves log heads, event reads, inclusion and consistency proofs, and verification endpoints. |
| [Event store](../../ets/core/storage.py) | Assigns append order and supplies committed log snapshots. Local modes use memory or [SQLite](../../ets/core/sqlite_store.py). The [Azure hosted profile](../../ets/api/hosted_runtime.py) uses [Azure Table Storage](../../ets/core/azure_table_store.py). |
| [Explorer](../../ets/explorer-ui), [Python SDK](../../ets/sdk), and [verifier CLI](../../ets/verifier/cli.py) | Explorer and the SDK consume the HTTP interface. The `ets-verify` CLI supports offline verification of exported evidence. |

## Interfaces and operating boundaries

- HTTP clients append through `POST /api/v1/events`, read the current head
  through `GET /api/v1/log/head`, and fetch proofs under `/api/v1/proofs`.
  Container health and readiness are exposed at `/health` and `/ready`.
- Proofs and their tree heads must use the same committed snapshot. Storage and
  API changes must preserve append order and allow artifact registration retries
  to recover metadata after an interrupted write.
- The [local federation demo](../../docker-compose.yml) binds published ports
  to loopback. The Azure hosted profile requires production JWKS authentication
  and Azure Key Vault signing. A local demo or CI result covers only the profile
  and cases it exercised.
- [CI](../../.github/workflows/ci.yml) runs repository tests and validation.
  [Security Audit](../../.github/workflows/security-audit.yml) checks dependencies
  and secrets. Follow the [repository guardrails](../codex/guardrails.md) and
  [branch protection runbook](../../docs/runbooks/branch-protection.md) when
  changing these interfaces.

See the [architecture index](../../docs/architecture/README.md) for design
references and [Contributing](../../CONTRIBUTING.md) for local setup and checks.
