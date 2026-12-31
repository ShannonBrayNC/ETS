# Windows system-state capture and replay

Run with Python 3.12 or newer, ETS installed, and PowerShell 7 available as
`pwsh.exe`. Collect from a Windows account with read access to the local CIM
performance counters. The collector invokes only the named performance classes.

```powershell
python -m ets.gateway.windows_system_state capture surface-state.json --samples 3
python -m ets.gateway.windows_system_state replay surface-state.json --state-dir surface-gateway
python -m ets.gateway.windows_system_state replay surface-state.json --state-dir surface-gateway
```

`capture` creates a new file and refuses to overwrite an existing stream. Each
sample records its UTC observation time, total CPU percent and available
physical memory in MiB. A missing, inaccessible, or timed-out counter is saved
as JSON null. Temperature is unsupported in this version and is marked as
such in Gateway event metadata. The stream contains a random delivery ID and
does not capture account names, host identifiers, process lists or user activity.

`replay` uses Gateway's normal local SQLite event store and durable sync queue.
Use a dedicated local state directory for this collector. The first submission
returns committed receipts. An unchanged subsequent submission to the same
directory returns duplicate receipts with identical capture IDs, event IDs,
content hashes and log indexes. A changed metric under the same delivery ID
and ordinal produces a conflict. If a run is interrupted, retry the original
stream against the same directory. Keep the original file to preserve delivery
identity. Capture a new stream to start a new delivery.

The replay command does not start a relay or send data over the network.
`sync_queued` means the local queue has the record.
