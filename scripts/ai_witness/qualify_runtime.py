"""Single synthetic Sable SDK inference, signed locally without application changes."""

from __future__ import annotations

import argparse
import hashlib
import json
import secrets
from datetime import UTC, datetime
from pathlib import Path
from types import ModuleType
from typing import Any

from ets.ai_witness import (
    AIWitnessLedger,
    DigestRef,
    LoopEvent,
    ModelIdentity,
    ObservationSummary,
    SignedWitnessRecord,
    WitnessEventKind,
    assess_loop,
)
from ets.core.api import canonical_sha256

# EchoMedia-ContentEngine 4099f55c, sable_chat_sdk/runtime.py. No application initialization.
SDK_HASH = "06a1977f848c935ddb63d108c6bad9106c5efebbb04cac6d781c937dc6a187bd"
SOURCES = {
    "runtime-reported": "runtime",
    "operator-configured": "configuration",
    "unverified": "unavailable",
}


def load_runtime(path: Path) -> ModuleType:
    source = path.read_bytes().replace(b"\r\n", b"\n")
    if hashlib.sha256(source).hexdigest() != SDK_HASH:
        raise ValueError("unreviewed SDK revision")
    module = ModuleType("qualification_runtime")
    exec(compile(source, "runtime.py", "exec", dont_inherit=True), module.__dict__)
    return module


def identify(runtime: Any) -> ModelIdentity:
    return ModelIdentity(
        provider=runtime.provider, model=runtime.model, revision=runtime.model_revision
    )


def qualify(sdk: ModuleType) -> dict[str, Any]:
    settings = sdk.Settings.load()
    if not settings:
        raise ValueError("no configured model")
    before = sdk.probe(settings)
    session = secrets.token_hex(16)
    ledger = AIWitnessLedger(
        witness_id="aiw:runtime-probe",
        signing_key_id="ephemeral-test",
        private_key_hex=secrets.token_hex(32),
    )
    records: list[SignedWitnessRecord] = []
    adapter = canonical_sha256(
        {"sdk": SDK_HASH, "provider": settings.provider, "runtime_version": before.runtime_version}
    )

    def emit(kind: WitnessEventKind, **fields: Any) -> None:
        now = datetime.now(UTC)
        event = LoopEvent(
            witness_id=ledger.witness_id,
            session_id=session,
            event_id=f"{session}-{len(records)}",
            sequence=len(records),
            kind=kind,
            workload_ref="ets:synthetic-runtime",
            adapter_digest=adapter,
            occurred_at=now,
            observed_at=now,
            **fields,
        )
        records.append(ledger.record(event))

    emit(WitnessEventKind.SESSION_START)
    msgs = sdk.messages("Reply with only the supplied token.", {"token": "ETS_OK"})
    body = sdk.payload(settings, msgs)
    ollama = settings.provider == "ollama"
    if ollama:
        body["think"] = False
    context = dict(invocation_id_digest=secrets.token_hex(32), attempt=1)
    emit(
        WitnessEventKind.MODEL_REQUEST,
        model=identify(before),
        invocation=dict(context, revision_source=SOURCES[before.revision_source]),
        input_digests=(DigestRef(digest=canonical_sha256(body)),),
    )

    # Only the synthetic visible answer may enter the digest. Never hash the response envelope.
    result: tuple[DigestRef, ...] = ()
    outcome = "error"
    coverage = "gap"
    after = None
    try:
        reply = sdk.request(settings, "/api/chat" if ollama else "/v1/chat/completions", body)
        if reply.get("model") != settings.model:
            raise ValueError("unmatched model")
        if ollama:
            if reply.get("done") is not True:
                raise ValueError("partial output")
            msg = reply["message"]
        else:
            if len(reply["choices"]) != 1 or reply["choices"][0]["finish_reason"] != "stop":
                raise ValueError("partial or ambiguous output")
            msg = reply["choices"][0]["message"]
        if msg.get("tool_calls") or msg["content"].strip() != "ETS_OK":
            raise ValueError("response outside synthetic protocol")
        result = (DigestRef(digest=canonical_sha256(msg["content"])),)
        outcome = "success"
        after = sdk.probe(settings)
        if after == before:
            coverage = "observed"
    except TimeoutError:
        if not result:
            outcome = "timeout"
    except (
        OSError,
        RuntimeError,
        ValueError,
        TypeError,
        KeyError,
        IndexError,
        AttributeError,
        sdk.HTTPException,
    ):
        # Never echo provider payloads, credentials or diagnostic text.
        pass
    identity = (
        identify(after) if after else ModelIdentity(provider=before.provider, model=before.model)
    )
    transition = (
        "version_change"
        if (
            before.model_revision
            and identity.revision
            and before.model_revision != identity.revision
        )
        else None
    )
    source = SOURCES[after.revision_source] if after else "unavailable"
    emit(
        WitnessEventKind.MODEL_RESPONSE,
        model=identity,
        parent_event_id=records[1].event.event_id,
        invocation=dict(context, revision_source=source, outcome=outcome, transition=transition),
        output_digests=result,
    )
    emit(
        WitnessEventKind.SESSION_END,
        summary=ObservationSummary.model_validate(
            dict(coverage=coverage, attempts=1, retrievals=0, tools=0, decisions=0)
        ),
    )
    check = assess_loop(records, ledger.public_key_hex)
    return {
        "scope": "synthetic-loopback",
        "custody": "ephemeral-software",
        "sdk_sha256": SDK_HASH,
        "public_key_hex": ledger.public_key_hex,
        "records": [r.model_dump(mode="json") for r in records],
        "assessment": check.model_dump(mode="json"),
        "fully_versioned": check.fully_versioned,
        "outcome": outcome,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sdk-runtime", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    try:
        sdk = load_runtime(args.sdk_runtime)
        with args.out.open("x", encoding="utf-8") as f:
            report = qualify(sdk)
            json.dump(report, f, indent=2)
    except Exception:
        print(
            "BLOCKED: check reviewed SDK, new output path, configured endpoint and model inventory"
        )
        return 2
    print(
        report["outcome"],
        report["assessment"]["execution"],
        "fully_versioned=",
        report["fully_versioned"],
    )
    return 0 if report["fully_versioned"] and report["outcome"] == "success" else 1


if __name__ == "__main__":
    raise SystemExit(main())
