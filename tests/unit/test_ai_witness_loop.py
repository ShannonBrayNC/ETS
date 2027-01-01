"""Synthetic adapter observations. No network calls or hardware custody claims."""

import hashlib
import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from ets.ai_witness import (
    AIWitnessEvent,
    AIWitnessLedger,
    DigestRef,
    EncryptedWitnessQueue,
    HumanDecisionValue,
    HumanOversight,
    LoopEvent,
    ModelIdentity,
    RuntimeAdapterIdentity,
    RuntimeAuthMethod,
    SignedWitnessRecord,
    SoftwareECDSAP256Signer,
    ToolDisposition,
    ToolObservation,
    WitnessEventKind,
    WitnessValidationError,
    assess_loop,
    observe,
)
from ets.core.api import canonical_sha256

NOW = datetime(2026, 12, 31, 12, tzinfo=UTC)
ADAPTER = RuntimeAdapterIdentity(
    adapter_id="fixture",
    adapter_version="1",
    provider="local",
    workload_ref="svc:test",
    authenticated=True,
    auth_method=RuntimeAuthMethod.LOCAL_SOCKET,
    peer_identity="private-peer",
    tenant_id="t",
    workspace_id="w",
)
MODEL = ModelIdentity(provider="local", model="alpha", revision="rev-1", deployment_ref="d1")
OTHER = ModelIdentity(provider="local", model="beta", revision="rev-2", deployment_ref="d2")
Event = dict[str, Any]


def digest(value: str) -> DigestRef:
    return DigestRef(digest=hashlib.sha256(value.encode()).hexdigest())


def event(name: str, kind: WitnessEventKind, parent: str | None = None, **kw: object) -> Event:
    return dict(event_id=name, kind=kind, parent_event_id=parent, **kw)


def end(**counts: object) -> Event:
    summary = dict(coverage="observed", attempts=1, tools=0, decisions=0, retrievals=0)
    return event("end", WitnessEventKind.SESSION_END, summary=summary | counts)


START = event("start", WitnessEventKind.SESSION_START)


def pair(
    name: str = "a",
    attempt: int = 1,
    parent: str | None = None,
    model: ModelIdentity = MODEL,
    outcome: str = "success",
    source: str = "runtime",
) -> tuple[Event, Event]:
    call = dict(invocation_id_digest=digest(name).digest, attempt=attempt, revision_source=source)
    uid = f"{name}{attempt}"
    return (
        event(
            uid,
            WitnessEventKind.MODEL_REQUEST,
            parent,
            invocation=call,
            model=model,
            input_digests=(digest("private prompt"),),
        ),
        event(
            uid + "r",
            WitnessEventKind.MODEL_RESPONSE,
            uid,
            invocation=dict(call, outcome=outcome),
            model=model,
            output_digests=(digest("private output"),) if outcome == "success" else (),
        ),
    )


def sign(*events: Event, p256: bool = False) -> tuple[list[SignedWitnessRecord], str]:
    ledger = (
        AIWitnessLedger(
            witness_id="w",
            signer=SoftwareECDSAP256Signer(key_id="test", private_scalar_hex="12" * 32),
        )
        if p256
        else AIWitnessLedger(witness_id="w", signing_key_id="test", private_key_hex="23" * 32)
    )
    chain = [
        observe(
            ledger, ADAPTER, session_id="s", sequence=i, occurred_at=NOW, observed_at=NOW, **fields
        )
        for i, fields in enumerate(events)
    ]
    return chain, ledger.public_key_hex


def tool_flow() -> list[Event]:
    req, res = pair()
    call_digest = digest("private call id")
    res["invocation"]["tool_call_ids"] = (call_digest.digest,)
    proposal = ToolObservation(
        tool_name="lookup",
        tool_version="v1",
        call_id_digest=call_digest,
        arguments_digest=digest("private args"),
        disposition=ToolDisposition.PROPOSED,
        requested_scopes=("read",),
        authorization_policy_ref="policy-1",
    )
    human = HumanOversight(
        reviewer_ref="reviewer-7",
        decision=HumanDecisionValue.APPROVED,
        reason_digest=digest("private review"),
    )
    return [
        START,
        req,
        event("rag", WitnessEventKind.RETRIEVAL, "a1", retrieval_digests=(digest("private doc"),)),
        res,
        event("p", WitnessEventKind.TOOL_CALL, "a1r", tool=proposal, requires_approval=True),
        event("h", WitnessEventKind.HUMAN_DECISION, "p", human_oversight=human),
        event(
            "allow",
            WitnessEventKind.TOOL_CALL,
            "p",
            tool=proposal.model_copy(update={"disposition": ToolDisposition.ALLOWED}),
        ),
        event(
            "done",
            WitnessEventKind.ACTION_RESULT,
            "p",
            tool=proposal.model_copy(
                update={
                    "disposition": ToolDisposition.EXECUTED,
                    "result_digest": digest("private result"),
                }
            ),
        ),
        end(tools=1, decisions=1, retrievals=1),
    ]


def test_original_wire_signatures_verify_without_upgrade() -> None:
    # Signed before the change with the pinned bf672d1 ledger and software keys.
    path = Path(__file__).parent / "fixtures" / "ai_witness_legacy.json"
    for key, payload in json.loads(path.read_text()):
        record = SignedWitnessRecord.model_validate_json(json.dumps(payload))
        assert record.model_dump(mode="json") == payload
        assert AIWitnessLedger.verify_record(record, key)
        assert assess_loop([record], key).execution == "unassessed"


@pytest.mark.parametrize("p256", [False, True])
def test_signed_projection_and_encrypted_replay(tmp_path: Path, p256: bool) -> None:
    chain, key = sign(*tool_flow(), p256=p256)
    with EncryptedWitnessQueue(tmp_path / "q", key_material_hex="33" * 32, key_id="q") as queue:
        for record in chain:
            queue.enqueue(record)
            projection = AIWitnessLedger.to_evidence_event(record, tenant_id="t", workspace_id="w")
            assert projection.content_hash == record.record_digest
            assert projection.metadata["ai_witness"]["event"] == record.event.model_dump(
                mode="json"
            )
            assert "private" not in projection.model_dump_json()
        replay = queue.peek(limit=20)
    assert tuple(chain) == replay
    report = assess_loop(
        replay, key, trusted_adapters=frozenset({canonical_sha256(ADAPTER.model_dump(mode="json"))})
    )
    assert report.fully_versioned and not report.issues
    assert "untrusted_adapter" in assess_loop(replay, key, trusted_adapters=frozenset()).issues


def test_interleaving_requires_attempt_and_parent_not_position() -> None:
    a, ar = pair()
    b, br = pair("b", model=OTHER)
    assert assess_loop(*sign(START, a, b, br, ar, end(attempts=2))).fully_versioned
    ar["parent_event_id"] = "b1"
    report = assess_loop(*sign(START, a, b, br, ar, end(attempts=2)))
    assert report.integrity and "response_mismatch" in report.issues


def test_retry_and_model_switch_after_timeout() -> None:
    events = [
        START,
        *pair(outcome="timeout"),
        *pair(attempt=2, parent="a1r", model=OTHER),
        end(attempts=2),
    ]
    report = assess_loop(*sign(*events))
    assert report.fully_versioned and report.attempts == 2 and report.retries == 1
    assert report.changed_model_sequences == (3,)


@pytest.mark.parametrize(
    ("outcome", "attempt", "parent"),
    [
        ("success", 2, "a1r"),
        ("error", 3, "a1r"),
        ("error", 2, "a1"),
        ("cancelled", 2, "a1r"),
    ],
)
def test_invalid_retries(outcome: str, attempt: int, parent: str) -> None:
    chain = sign(
        START, *pair(outcome=outcome), *pair(attempt=attempt, parent=parent), end(attempts=2)
    )
    assert "invalid_retry" in assess_loop(*chain).issues


def test_changed_response_requires_disclosure() -> None:
    req, res = pair()
    res["model"] = MODEL.model_copy(update={"revision": "rev-2"})
    assert "model_transition_mismatch" in assess_loop(*sign(START, req, res, end())).issues
    res["invocation"]["transition"] = "version_change"
    report = assess_loop(*sign(START, req, res, end()))
    assert report.fully_versioned and report.changed_model_sequences == (2,)


@pytest.mark.parametrize("source", ["configuration", "unavailable"])
def test_unverified_revision_cannot_qualify(source: str) -> None:
    model = MODEL if source == "configuration" else ModelIdentity(provider="local", model="alpha")
    report = assess_loop(*sign(START, *pair(model=model, source=source), end()))
    assert report.execution == "complete" and not report.fully_versioned
    assert (report.configured_revisions or report.unavailable_revisions) == (1, 2)


@pytest.mark.parametrize(
    ("revision", "source"),
    [
        (None, "runtime"),
        ("latest", "provider"),
        (" ", "provider"),
        ("v1", "unavailable"),
        ("v1", None),
    ],
)
def test_invalid_version_claims(revision: str | None, source: str | None) -> None:
    req, _ = pair(model=ModelIdentity(provider="local", model="m", revision=revision))
    req["invocation"]["revision_source"] = source
    with pytest.raises(WitnessValidationError):
        sign(START, req)


@pytest.mark.parametrize(
    ("index", "issue"),
    [
        (0, "invalid_start"),
        (1, "response_mismatch"),
        (2, "count_mismatch"),
        (3, "missing_response"),
        (4, "missing_proposal"),
        (5, "missing_approval"),
        (6, "unauthorized_result"),
        (7, "open_tool"),
        (8, "missing_end"),
    ],
)
def test_signed_omissions_even_when_resequenced(index: int, issue: str) -> None:
    events = tool_flow()
    del events[index]
    report = assess_loop(*sign(*events))
    assert report.integrity and report.execution == "incomplete" and issue in report.issues


@pytest.mark.parametrize("decision", [HumanDecisionValue.DENIED, HumanDecisionValue.MODIFIED])
def test_no_execution_after_rejection_or_modification(decision: HumanDecisionValue) -> None:
    events = tool_flow()
    events[5]["human_oversight"] = HumanOversight(reviewer_ref="human", decision=decision)
    assert "missing_approval" in assess_loop(*sign(*events)).issues
    events[6]["tool"] = events[6]["tool"].model_copy(update={"disposition": ToolDisposition.DENIED})
    del events[7]
    assert assess_loop(*sign(*events)).fully_versioned


def test_policy_may_require_human_even_when_source_does_not() -> None:
    events = tool_flow()
    events[4]["requires_approval"] = False
    del events[5]
    events[-1] = end(tools=1, retrievals=1)
    chain = sign(*events)
    assert assess_loop(*chain).fully_versioned
    assert "missing_approval" in assess_loop(*chain, require_approval=True).issues


@pytest.mark.parametrize("field", ["arguments_digest", "call_id_digest"])
def test_approval_cannot_be_transferred(field: str) -> None:
    events = tool_flow()
    events[7]["tool"] = events[7]["tool"].model_copy(update={field: digest("different")})
    assert "tool_binding_mismatch" in assess_loop(*sign(*events)).issues


@pytest.mark.parametrize("coverage", ["unknown", "gap"])
def test_source_gap_overrides_valid_signature(coverage: str) -> None:
    report = assess_loop(*sign(START, *pair(), end(coverage=coverage)))
    assert report.integrity and report.issues == ("coverage_" + coverage,)


def test_truncation_deletion_reordering_replay_wrong_key_and_tampering() -> None:
    records, key = sign(*tool_flow())
    assert assess_loop(records[:-1], key).issues == ("missing_end",)
    for bad in ([], records[:1] + records[2:], records[::-1], records + records):
        assert not assess_loop(bad, key).integrity
    assert not assess_loop(records, "00" * 32).integrity
    mutations: list[tuple[int, Event]] = [
        (1, {"model": OTHER}),
        (3, {"parent_event_id": "other"}),
        (4, {"requires_approval": False}),
        (8, {"adapter_digest": "0" * 64}),
    ]
    for i, changes in mutations:
        bad_record = records[i].model_copy(
            update={"event": records[i].event.model_copy(update=changes)}
        )
        assert not assess_loop([*records[:i], bad_record, *records[i + 1 :]], key).integrity
    forged = records[-1].model_copy(update={"signature_hex": "00" * 64})
    assert not assess_loop([*records[:-1], forged], key).integrity


@pytest.mark.parametrize(
    "field",
    [
        "prompt",
        "output",
        "reasoning",
        "chain_of_thought",
        "tool_arguments",
        "tool_result",
        "messages",
        "content_capture",
        "adapter_digest",
    ],
)
def test_no_raw_fields_or_diagnostic_echo(field: str) -> None:
    req, _ = pair()
    with pytest.raises(WitnessValidationError) as error:
        sign(START, req | {field: "private sentinel"})
    assert "private sentinel" not in str(error.value)


def test_nested_extras_and_wrong_provider_rejected() -> None:
    records, _ = sign(START, *pair(), end())
    data = records[1].event.model_dump()
    data["invocation"]["reasoning"] = "private"
    with pytest.raises(ValidationError):
        LoopEvent.model_validate(data)
    with pytest.raises(WitnessValidationError):
        sign(START, *pair(model=ModelIdentity(provider="other", model="m", revision="1")))


def test_newly_resolved_revision_is_not_a_model_change() -> None:
    req, res = pair()
    req["model"] = MODEL.model_copy(update={"revision": None})
    req["invocation"]["revision_source"] = "unavailable"
    report = assess_loop(*sign(START, req, res, end()))
    assert report.execution == "complete" and not report.changed_model_sequences
    assert report.unavailable_revisions == (1,)


def test_failed_action_followed_by_new_inference() -> None:
    events = tool_flow()
    events[7]["tool"] = events[7]["tool"].model_copy(
        update={"disposition": ToolDisposition.FAILED, "result_digest": None}
    )
    events[-1:] = [
        *pair("b", parent="done", model=OTHER),
        end(attempts=2, retrievals=1, tools=1, decisions=1),
    ]
    report = assess_loop(*sign(*events))
    assert report.fully_versioned and report.changed_model_sequences == (8,)


def test_consumed_tool_id_cannot_be_declared_again() -> None:
    events = tool_flow()
    req, res = pair("b", parent="done")
    res["invocation"]["tool_call_ids"] = events[3]["invocation"]["tool_call_ids"]
    events[-1:] = [req, res, end(attempts=2, tools=1, retrievals=1, decisions=1)]
    assert "duplicate_tool_id" in assess_loop(*sign(*events)).issues


def test_duplicate_attempt_and_duplicate_response_are_independent_errors() -> None:
    req, res = pair()
    report = assess_loop(
        *sign(
            START,
            req,
            res,
            req | {"event_id": "again"},
            res | {"event_id": "reply", "parent_event_id": "again"},
            end(),
        )
    )
    assert report.issues == ("duplicate_attempt", "duplicate_response")


def test_source_counts_detect_entire_missing_attempt_and_invalid_boundaries() -> None:
    assert assess_loop(*sign(START, *pair(), end(attempts=2))).issues == ("count_mismatch",)
    report = assess_loop(*sign(START, end(), *pair(), end() | {"event_id": "another"}))
    assert report.issues == ("premature_end",)
    assert assess_loop(*sign(START, end(attempts=0))).issues == ("no_requests",)


def test_cross_proposal_approval_is_not_authority() -> None:
    events = tool_flow()
    events[5]["parent_event_id"] = "a1r"
    assert "missing_approval" in assess_loop(*sign(*events)).issues


def test_signed_workload_change_fails_reconciliation() -> None:
    records, _ = sign(START, *pair(), end())
    ledger = AIWitnessLedger(witness_id="w", signing_key_id="test", private_key_hex="34" * 32)
    changed = [
        ledger.record(
            r.event if i != 2 else r.event.model_copy(update={"workload_ref": "different"})
        )
        for i, r in enumerate(records)
    ]
    assert assess_loop(changed, ledger.public_key_hex).issues == ("scope_mismatch",)


def test_unvalidated_copy_cannot_bypass_revision_check() -> None:
    records, _ = sign(START, *pair(), end())
    ledger = AIWitnessLedger(witness_id="w", signing_key_id="test", private_key_hex="34" * 32)
    ledger.record(records[0].event)
    with pytest.raises(ValidationError):
        ledger.record(
            records[1].event.model_copy(
                update={"model": MODEL.model_copy(update={"revision": None})}
            )
        )


def test_mixed_versions_verify_without_completeness_claim() -> None:

    chain, _ = sign(START, *pair(), end())
    ledger = AIWitnessLedger(witness_id="w", signing_key_id="test", private_key_hex="34" * 32)
    old = AIWitnessEvent(
        witness_id="w",
        workload_ref="svc:test",
        session_id="s",
        event_id="start",
        kind=WitnessEventKind.SESSION_START,
        sequence=0,
        occurred_at=NOW,
        observed_at=NOW,
    )
    mixed = [ledger.record(old), *(ledger.record(r.event) for r in chain[1:])]
    report = assess_loop(mixed, ledger.public_key_hex)
    assert report.integrity and report.execution == "unassessed" and not report.fully_versioned


def test_response_digest_rules_and_legacy_defaults() -> None:

    records, _ = sign(START, *pair(), end())
    response = records[2].event.model_dump(
        exclude={
            "schema_version",
            "adapter_digest",
            "parent_event_id",
            "invocation",
            "requires_approval",
            "summary",
        }
    )
    assert AIWitnessEvent.model_validate(response).schema_version.endswith(".v1")
    with pytest.raises(ValidationError):
        AIWitnessEvent.model_validate(response | {"output_digests": ()})
    req, res = pair()
    with pytest.raises(WitnessValidationError):
        sign(START, req, res | {"output_digests": ()})
    _, error = pair(outcome="error")
    with pytest.raises(WitnessValidationError):
        sign(START, req, error | {"output_digests": res["output_digests"]})
