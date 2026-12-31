"""Collect aggregate Windows metrics and submit or replay them in local Gateway storage."""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from contextlib import closing
from itertools import pairwise
from pathlib import Path
from typing import Annotated, Literal
from uuid import UUID, uuid4

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, model_validator

from ets.capture.otlp import OtlpObservationV1
from ets.core.sqlite_store import SQLiteEventStore
from ets.gateway.ingress import (
    GatewayBackpressureError,
    GatewayConflictError,
    GatewayIngressService,
    GatewayPartialCommitError,
)
from ets.gateway.otlp_capture import GatewayOtlpCaptureRequest
from ets.gateway.source_registry import SourceRegistration, StaticSourceRegistry
from ets.runtime.sync_queue import SyncQueue

MAX_SAMPLES = 60
MAX_STREAM_BYTES = 64 * 1024
PRINCIPAL = "spiffe://ets.local/workload/windows-system-state"
REGISTRATION = SourceRegistration(
    principal=PRINCIPAL,
    source_id="windows-system-state",
    source_system="opentelemetry",
    tenant_id="local",
    workspace_id="windows-system-state",
    adapter_id="gateway-otlp",
    adapter_version="1.0",
    event_type="telemetry.observed",
    classification="internal",
    redaction_profile="otlp-redaction-v1",
    minimization_profile="otlp-metadata-v1",
    clock_quality="unknown",
)

# Run fixed commands without interpolating paths or other user input into PowerShell.
_WINDOWS_SAMPLE = """
$ErrorActionPreference = 'Stop'
function Read-Counter($class, $property, $filter) {
    try {
        $query = @{ClassName = $class; OperationTimeoutSec = 5}
        if ($filter) { $query.Filter = $filter }
        $result = Get-CimInstance @query
        if ($null -ne $result -and $null -ne $result.$property) {
            return [long]$result.$property
        }
    } catch {
        # Missing, inaccessible, and timed-out counters are unavailable.
    }
    return $null
}
$cpu = Read-Counter Win32_PerfFormattedData_PerfOS_Processor PercentProcessorTime "Name='_Total'"
$memory = Read-Counter Win32_PerfFormattedData_PerfOS_Memory AvailableMBytes
[ordered]@{
    observed_at = [DateTime]::UtcNow.ToString('o')
    cpu_percent = $cpu
    memory_available_mib = $memory
} | ConvertTo-Json -Compress
"""


class WindowsSample(BaseModel):
    model_config = ConfigDict(extra="forbid")

    observed_at: AwareDatetime
    cpu_percent: Annotated[int, Field(strict=True, ge=0, le=100)] | None
    memory_available_mib: Annotated[int, Field(strict=True, ge=0)] | None


class WindowsStateStream(BaseModel):
    model_config = ConfigDict(extra="forbid")

    schema_version: Literal["ets.windows-system-state.v1"] = "ets.windows-system-state.v1"
    delivery_id: UUID
    samples: Annotated[list[WindowsSample], Field(min_length=1, max_length=MAX_SAMPLES)]

    @model_validator(mode="after")
    def check_sample_order(self) -> WindowsStateStream:
        if any(a.observed_at >= b.observed_at for a, b in pairwise(self.samples)):
            raise ValueError("sample timestamps must increase strictly")
        return self


def collect(sample_count: int) -> WindowsStateStream:
    if sys.platform != "win32":
        raise ValueError("Windows system-state collection requires Windows")
    if not 1 <= sample_count <= MAX_SAMPLES:
        raise ValueError(f"sample count must be between 1 and {MAX_SAMPLES}")
    samples = []
    for _ in range(sample_count):
        result = subprocess.run(
            ["pwsh.exe", "-NoLogo", "-NoProfile", "-NonInteractive", "-Command", _WINDOWS_SAMPLE],
            check=True,
            capture_output=True,
            timeout=30,
            text=True,
            encoding="utf-8",
        )
        samples.append(WindowsSample.model_validate_json(result.stdout))
    return WindowsStateStream(delivery_id=uuid4(), samples=samples)


def read_stream(path: Path) -> WindowsStateStream:
    with path.open("rb") as stream:
        data = stream.read(MAX_STREAM_BYTES + 1)
    if len(data) > MAX_STREAM_BYTES:
        raise ValueError("Windows system-state stream exceeds the size limit")
    return WindowsStateStream.model_validate_json(data)


def ingest(stream: WindowsStateStream, state_dir: Path) -> list[dict[str, str | int | bool]]:
    """Submit a saved stream using Gateway's durable event store and sync queue."""
    state_dir.mkdir(parents=True, exist_ok=True)
    receipts: list[dict[str, str | int | bool]] = []
    with closing(SQLiteEventStore(state_dir / "gateway-events.db")) as store:
        service = GatewayIngressService(
            registry=StaticSourceRegistry([REGISTRATION]),
            event_log=store,
            sync_queue=SyncQueue(state_dir / "gateway-sync.db"),
        )
        for ordinal, sample in enumerate(stream.samples):
            observation = OtlpObservationV1(
                schema_version="ets.otlp.observation.v1",
                signal_class="metrics",
                record_ordinal=ordinal,
                source_timestamp_utc=sample.observed_at,
                decoder_profile="otlp-semantic.v1",
                transformation_profile="otlp-metadata.v1",
                resource_metadata={"os.type": "windows"},
                scope_metadata={"name": "ets.windows-system-state"},
                record_metadata={
                    "cpu_percent": sample.cpu_percent,
                    "memory_available_mib": sample.memory_available_mib,
                    "temperature_status": "unsupported",
                },
            )
            receipt = service.ingest_otlp(
                PRINCIPAL,
                GatewayOtlpCaptureRequest(
                    observation=observation,
                    delivery_id=str(stream.delivery_id),
                ),
            )
            metadata = store.get_by_event_id(receipt.event_id).event.metadata
            receipts.append(
                {
                    "capture_id": str(metadata["capture_id"]),
                    "event_id": receipt.event_id,
                    "content_hash": receipt.content_hash,
                    "log_index": receipt.log_index,
                    "duplicate": receipt.duplicate,
                    "committed_local": receipt.committed_local,
                    "sync_queued": receipt.sync_queued,
                }
            )
    return receipts


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    capture = commands.add_parser("capture", help="save a fresh Windows observation stream")
    capture.add_argument("stream", type=Path)
    capture.add_argument("--samples", type=int, default=3)
    replay = commands.add_parser("replay", help="submit or retry a saved stream in local Gateway")
    replay.add_argument("stream", type=Path)
    replay.add_argument("--state-dir", type=Path, required=True)
    args = parser.parse_args()
    try:
        if args.command == "capture":
            stream = collect(args.samples)
            with args.stream.open("x", encoding="utf-8") as output:
                output.write(stream.model_dump_json(indent=2) + "\n")
        else:
            print(json.dumps(ingest(read_stream(args.stream), args.state_dir), indent=2))
    except (
        OSError,
        ValueError,
        subprocess.SubprocessError,
        GatewayConflictError,
        GatewayBackpressureError,
        GatewayPartialCommitError,
    ) as exc:
        parser.exit(1, f"Windows system state: {exc}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
