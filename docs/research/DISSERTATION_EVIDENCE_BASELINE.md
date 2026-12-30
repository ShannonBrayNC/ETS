# ETS candidate evidence baseline

D1-001 · D1-R1 · Recorded 2026-12-23 · [Machine-readable inventory](dissertation-evidence-baseline.json)

## Candidate

The candidate is [`3d7bb0cc2a9d4d82966068210d73773e7586ce81`](https://github.com/ShannonBrayNC/ETS/tree/3d7bb0cc2a9d4d82966068210d73773e7586ce81) on `main`.
[CI run 44964502964, attempt 1](https://github.com/ShannonBrayNC/ETS/actions/runs/44964502964) was triggered by a push.
The [Python job](https://github.com/ShannonBrayNC/ETS/actions/runs/44964502964/job/137030379826) and the pytest archive both identify that exact head.
The [workflow definition](https://github.com/ShannonBrayNC/ETS/blob/3d7bb0cc2a9d4d82966068210d73773e7586ce81/.github/workflows/ci.yml) and [project configuration](https://github.com/ShannonBrayNC/ETS/blob/3d7bb0cc2a9d4d82966068210d73773e7586ce81/pyproject.toml)
are pinned to it. Local working-tree cleanliness is unknown.

## Observed execution

The Linux X64 runner used Ubuntu 26.04 image 20261116.202.1, Git 2.56.1,
Python 3.12.16, pytest 9.2.0, pluggy 1.7.0, Ruff 0.17.6 and mypy 1.20.2.
The job ran from 2026-11-22T00:00:48Z to 2026-11-22T00:03:10Z.

| Command | Recorded result |
| --- | --- |
| `ruff check .` | Passed |
| `mypy` | Passed across 373 source files |
| `pytest --junitxml=test-results/pytest.xml` | 3,843 passed, 12 skipped, 12 warnings in 86.78 seconds |

The dataset was the repository test suite. A global random seed is unknown.
The [pytest archive](https://github.com/ShannonBrayNC/ETS/actions/runs/44964502964/artifacts/14731190696) contained 71,431 bytes at capture.
The upload log and GitHub metadata agree on `sha256:ec63fdbed5412d59441b290ba55f85fbf48bfffc0aa11fbf5ce6d259ebb67ecf`.
The archive was not independently rehashed. GitHub lists 2027-02-20T00:00:32Z as the expiry.

## Review boundary

Recheck the push head, job and report against the same SHA before reuse.
If the archive expires, recover a verified retained copy or repeat the run and record
its environment separately. Installation uses version ranges so results may change.
This inventory leaves the twelve skipped tests unqualified. Formal claims, live tenant
results, release readiness and academic approvals remain separate review items.
