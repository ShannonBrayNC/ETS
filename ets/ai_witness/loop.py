"""Attest adapter observations and reconcile only the observable session lifecycle."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from typing import Literal

from ets.ai_witness.appliance import RuntimeAdapterIdentity
from ets.ai_witness.models import (
    HumanDecisionValue,
    LoopEvent,
    ModelIdentity,
    SignedWitnessRecord,
    StrictModel,
    ToolDisposition,
    ToolObservation,
    WitnessEventKind,
)
from ets.ai_witness.service import AIWitnessLedger, WitnessValidationError
from ets.core.api import canonical_sha256


def observe(
    ledger: AIWitnessLedger, adapter: RuntimeAdapterIdentity, **fields: object
) -> SignedWitnessRecord:
    """Native callback boundary for minimized metadata and precomputed digests."""
    adapter = RuntimeAdapterIdentity.model_validate(adapter.model_dump())
    if fields.keys() & {"witness_id", "workload_ref", "adapter_digest"}:
        raise WitnessValidationError("adapter and witness binding cannot be overridden")
    try:
        event = LoopEvent.model_validate(
            dict(
                fields,
                witness_id=ledger.witness_id,
                workload_ref=adapter.workload_ref,
                adapter_digest=canonical_sha256(adapter.model_dump(mode="json")),
            )
        )
    except ValueError:
        # Do not surface Pydantic's input values to callback logs.
        raise WitnessValidationError("invalid minimized loop observation") from None
    if event.model and event.model.provider != adapter.provider:
        raise WitnessValidationError("adapter provider mismatch")
    return ledger.record(event)


class LoopAssessment(StrictModel):
    """Structural completeness and model provenance are independent of business success."""

    integrity: bool
    execution: Literal["invalid", "unassessed", "incomplete", "complete"]
    issues: tuple[str, ...] = ()
    attempts: int = 0
    retries: int = 0
    changed_model_sequences: tuple[int, ...] = ()
    unavailable_revisions: tuple[int, ...] = ()
    configured_revisions: tuple[int, ...] = ()

    @property
    def fully_versioned(self) -> bool:
        return (
            self.execution == "complete"
            and not self.unavailable_revisions
            and not self.configured_revisions
        )


@dataclass
class _Tool:
    proposal: ToolObservation
    approval_required: bool
    decision: HumanDecisionValue | None = None
    allowed: bool = False
    closed: bool = False


def _model_changed(before: ModelIdentity, after: ModelIdentity) -> bool:
    # Learning a previously unavailable revision is not proof of a switch.
    return (
        (before.provider, before.model) != (after.provider, after.model)
        or (
            before.revision is not None
            and after.revision is not None
            and before.revision != after.revision
        )
        or (
            before.deployment_ref is not None
            and after.deployment_ref is not None
            and before.deployment_ref != after.deployment_ref
        )
    )


class _Session:
    def __init__(self, require_approval: bool) -> None:
        self.require_approval = require_approval
        self.issues: set[str] = set()
        self.events: dict[str, LoopEvent] = {}
        self.requests: dict[tuple[str, int], LoopEvent] = {}
        self.responses: dict[tuple[str, int], LoopEvent] = {}
        self.expected_tools: dict[str, str] = {}
        self.proposed_ids: set[str] = set()
        self.tools: dict[str, _Tool] = {}
        self.retrievals = self.decisions = self.retries = 0
        self.changes: list[int] = []
        self.unavailable: list[int] = []
        self.configured: list[int] = []

    def accept(self, event: LoopEvent) -> None:
        parent = self.events.get(event.parent_event_id or "")
        if event.parent_event_id and parent is None:
            self.issues.add("missing_parent")
        if event.invocation:
            self._model(event, parent)
        elif event.kind is WitnessEventKind.RETRIEVAL:
            self.retrievals += 1
            if not parent or not parent.invocation or parent.kind != WitnessEventKind.MODEL_REQUEST:
                self.issues.add("orphan_retrieval")
            elif (
                parent.invocation.invocation_id_digest,
                parent.invocation.attempt,
            ) in self.responses:
                self.issues.add("late_retrieval")
        elif event.tool or event.human_oversight:
            self._tool(event)
        self.events[event.event_id] = event

    def _model(self, event: LoopEvent, parent: LoopEvent | None) -> None:
        call = event.invocation
        assert call and event.model
        key = (call.invocation_id_digest, call.attempt)
        if call.revision_source == "unavailable":
            self.unavailable.append(event.sequence)
        elif call.revision_source == "configuration":
            self.configured.append(event.sequence)

        if event.kind is WitnessEventKind.MODEL_REQUEST:
            if key in self.requests:
                self.issues.add("duplicate_attempt")
            self.requests[key] = event
            if call.attempt > 1:
                self.retries += 1
                prior = self.responses.get((key[0], key[1] - 1))
                if (
                    not prior
                    or prior is not parent
                    or not prior.invocation
                    or (prior.invocation.outcome not in ("error", "timeout"))
                ):
                    self.issues.add("invalid_retry")
                elif prior.model and _model_changed(prior.model, event.model):
                    self.changes.append(event.sequence)
            elif parent:
                if parent.kind is WitnessEventKind.ACTION_RESULT:
                    proposal = self.events.get(parent.parent_event_id or "")
                    parent = self.events.get(proposal.parent_event_id or "") if proposal else None
                if not parent or parent.kind is not WitnessEventKind.MODEL_RESPONSE:
                    self.issues.add("invalid_request_parent")
                elif parent.model and _model_changed(parent.model, event.model):
                    self.changes.append(event.sequence)
            return

        request = self.requests.get(key)
        if key in self.responses:
            self.issues.add("duplicate_response")
        if not request or request is not parent:
            self.issues.add("response_mismatch")
        else:
            assert request.model
            changed = _model_changed(request.model, event.model)
            if changed:
                self.changes.append(event.sequence)
            if changed != bool(call.transition):
                self.issues.add("model_transition_mismatch")
        self.responses[key] = event
        for digest in call.tool_call_ids:
            if digest in self.expected_tools:
                self.issues.add("duplicate_tool_id")
            self.expected_tools[digest] = event.event_id

    def _tool(self, event: LoopEvent) -> None:
        tool = event.tool
        parent_id = event.parent_event_id or ""
        if tool and tool.disposition is ToolDisposition.PROPOSED:
            digest = tool.call_id_digest.digest
            if self.expected_tools.get(digest) != parent_id or digest in self.proposed_ids:
                self.issues.add("unexpected_tool")
            self.proposed_ids.add(digest)
            self.tools[event.event_id] = _Tool(
                tool, self.require_approval or bool(event.requires_approval)
            )
            return
        state = self.tools.get(parent_id)
        if not state or state.closed:
            self.issues.add("orphan_or_closed_tool")
            return
        if event.human_oversight:
            self.decisions += 1
            if state.allowed or state.decision is not None:
                self.issues.add("duplicate_or_late_decision")
            state.decision = event.human_oversight.decision
            return
        assert tool
        excluded = {"disposition", "result_digest"}
        if tool.model_dump(exclude=excluded) != state.proposal.model_dump(exclude=excluded):
            self.issues.add("tool_binding_mismatch")
        if tool.disposition is ToolDisposition.DENIED:
            if state.allowed:
                self.issues.add("conflicting_authorization")
            state.closed = True
        elif tool.disposition is ToolDisposition.ALLOWED:
            if state.allowed:
                self.issues.add("duplicate_authorization")
            if (state.approval_required or state.decision) and (
                state.decision is not HumanDecisionValue.APPROVED
            ):
                self.issues.add("missing_approval")
            state.allowed = True
        else:
            if not state.allowed:
                self.issues.add("unauthorized_result")
            state.closed = True

    def finish(self, last: LoopEvent) -> LoopAssessment:
        if not self.requests:
            self.issues.add("no_requests")
        if self.requests.keys() - self.responses.keys():
            self.issues.add("missing_response")
        if self.expected_tools.keys() - self.proposed_ids:
            self.issues.add("missing_proposal")
        if any(not state.closed for state in self.tools.values()):
            self.issues.add("open_tool")
        summary = last.summary
        if summary:
            if summary.coverage != "observed":
                self.issues.add("coverage_" + summary.coverage)
            if (summary.attempts, summary.retrievals, summary.tools, summary.decisions) != (
                len(self.requests),
                self.retrievals,
                len(self.tools),
                self.decisions,
            ):
                self.issues.add("count_mismatch")
        else:
            self.issues.add("missing_end")
        return LoopAssessment(
            integrity=True,
            execution="incomplete" if self.issues else "complete",
            issues=tuple(sorted(self.issues)),
            attempts=len(self.requests),
            retries=self.retries,
            changed_model_sequences=tuple(self.changes),
            unavailable_revisions=tuple(self.unavailable),
            configured_revisions=tuple(self.configured),
        )


def assess_loop(
    records: Iterable[SignedWitnessRecord],
    public_key_hex: str,
    *,
    require_approval: bool = False,
    trusted_adapters: frozenset[str] | None = None,
) -> LoopAssessment:
    """Verify first. Neither successful signatures nor matched counts prove unseen activity."""
    invalid = LoopAssessment(integrity=False, execution="invalid", issues=("invalid_chain",))
    try:
        chain = tuple(SignedWitnessRecord.model_validate(r.model_dump()) for r in records)
        if not AIWitnessLedger.verify_chain(chain, public_key_hex):
            return invalid
    except (ValueError, TypeError, AttributeError):
        return invalid

    events = [r.event for r in chain if isinstance(r.event, LoopEvent)]
    if len(events) != len(chain):
        return LoopAssessment(integrity=True, execution="unassessed", issues=("legacy_event",))

    first = chain[0]
    session = _Session(require_approval)
    for record, event in zip(chain, events, strict=True):
        if (
            event.witness_id != first.event.witness_id
            or event.workload_ref != first.event.workload_ref
            or record.signing_key_id != first.signing_key_id
        ):
            session.issues.add("scope_mismatch")
        if trusted_adapters is not None and event.adapter_digest not in trusted_adapters:
            session.issues.add("untrusted_adapter")
        if (event.sequence == 0) != (event.kind is WitnessEventKind.SESSION_START):
            session.issues.add("invalid_start")
        if event.kind is WitnessEventKind.SESSION_END and event is not events[-1]:
            session.issues.add("premature_end")
        session.accept(event)
    return session.finish(events[-1])
