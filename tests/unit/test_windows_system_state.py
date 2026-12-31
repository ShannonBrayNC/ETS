from __future__ import annotations

from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

import pytest

from ets.core.sqlite_store import SQLiteEventStore
from ets.gateway.ingress import GatewayConflictError
from ets.gateway.windows_system_state import WindowsSample, WindowsStateStream, ingest, read_stream
from ets.runtime.sync_queue import SyncQueue


def test_windows_stream_replays_from_durable_gateway_storage(tmp_path: Path) -> None:
    sample = WindowsSample(
        observed_at=datetime(2026, 12, 31, tzinfo=UTC),
        cpu_percent=15,
        memory_available_mib=None,
    )
    stream = WindowsStateStream(delivery_id=uuid4(), samples=[sample])
    path = tmp_path / "stream.json"
    path.write_text(stream.model_dump_json(), encoding="utf-8")
    state = tmp_path / "state"

    (first,) = ingest(stream, state)
    (replay,) = ingest(read_stream(path), state)
    assert first["duplicate"] is False
    assert replay == {**first, "duplicate": True}

    changed = WindowsStateStream(
        delivery_id=stream.delivery_id,
        samples=[sample.model_copy(update={"cpu_percent": 16})],
    )
    with pytest.raises(GatewayConflictError):
        ingest(changed, state)

    with closing(SQLiteEventStore(state / "gateway-events.db")) as store:
        (entry,) = store.list_entries()
        assert entry.event.metadata["capture_id"] == first["capture_id"]
        metadata = entry.event.metadata["capture_metadata"]["committed_record_metadata"]
        assert metadata["memory_available_mib"] is None
        assert metadata["temperature_status"] == "unsupported"
    assert SyncQueue(state / "gateway-sync.db").status().queue_depth == 1
