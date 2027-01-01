"""Strict AI Witness evidence contracts."""

from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum
from typing import Annotated, Literal, Self

from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

_P256_ORDER = int(
    "FFFFFFFF00000000FFFFFFFFFFFFFFFFBCE6FAADA7179E84F3B9CAC2FC632551",
    16,
)


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)


class WitnessEventKind(StrEnum):
    SESSION_START = "session_start"
    MODEL_REQUEST = "model_request"
    RETRIEVAL = "retrieval"
    TOOL_CALL = "tool_call"
    MODEL_RESPONSE = "model_response"
    HUMAN_DECISION = "human_decision"
    ACTION_RESULT = "action_result"
    SESSION_END = "session_end"


class ClockQuality(StrEnum):
    SYNCHRONIZED = "synchronized"
    ESTIMATED = "estimated"
    DEGRADED = "degraded"
    UNKNOWN = "unknown"


class ToolDisposition(StrEnum):
    PROPOSED = "proposed"
    ALLOWED = "allowed"
    DENIED = "denied"
    EXECUTED = "executed"
    FAILED = "failed"


class HumanDecisionValue(StrEnum):
    APPROVED = "approved"
    DENIED = "denied"
    MODIFIED = "modified"


class SigningAlgorithm(StrEnum):
    ED25519 = "ed25519"
    ECDSA_P256_SHA256 = "ecdsa-p256-sha256"


class DigestRef(StrictModel):
    algorithm: Literal["sha256"] = "sha256"
    digest: str = Field(min_length=64, max_length=64)
    byte_length: int | None = Field(default=None, ge=0)
    media_type: str | None = Field(default=None, max_length=128)
    source_ref: str | None = Field(default=None, max_length=256)

    @field_validator("digest")
    @classmethod
    def validate_digest(cls, value: str) -> str:
        try:
            raw = bytes.fromhex(value)
        except ValueError as exc:
            raise ValueError("digest must be hexadecimal") from exc
        if len(raw) != 32:
            raise ValueError("digest must be a 32-byte SHA-256 value")
        return value.lower()


class ModelIdentity(StrictModel):
    provider: str = Field(min_length=1, max_length=128)
    model: str = Field(min_length=1, max_length=256)
    revision: str | None = Field(default=None, max_length=256)
    deployment_ref: str | None = Field(default=None, max_length=256)


class GenerationParameters(StrictModel):
    temperature: float | None = Field(default=None, ge=0.0, le=2.0)
    top_p: float | None = Field(default=None, ge=0.0, le=1.0)
    seed: int | None = None
    max_output_tokens: int | None = Field(default=None, ge=1, le=1_000_000)


class ToolObservation(StrictModel):
    tool_name: str = Field(min_length=1, max_length=256)
    tool_version: str | None = Field(default=None, max_length=128)
    call_id_digest: DigestRef
    arguments_digest: DigestRef
    result_digest: DigestRef | None = None
    requested_scopes: tuple[str, ...] = Field(default=(), max_length=64)
    authorization_policy_ref: str | None = Field(default=None, max_length=512)
    disposition: ToolDisposition

    @field_validator("requested_scopes")
    @classmethod
    def validate_scopes(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if any(not item or len(item) > 256 for item in value):
            raise ValueError("tool scopes must contain 1-256 characters")
        if len(set(value)) != len(value):
            raise ValueError("tool scopes must be unique")
        return value


class HumanOversight(StrictModel):
    reviewer_ref: str = Field(min_length=1, max_length=512)
    decision: HumanDecisionValue
    reason_digest: DigestRef | None = None
    policy_ref: str | None = Field(default=None, max_length=512)


class _WitnessFields(StrictModel):
    schema_version: str
    witness_id: str = Field(min_length=1, max_length=128)
    session_id: str = Field(min_length=1, max_length=64)
    event_id: str = Field(min_length=1, max_length=64)
    sequence: int = Field(ge=0)
    kind: WitnessEventKind
    workload_ref: str = Field(min_length=1, max_length=512)
    occurred_at: datetime
    observed_at: datetime
    clock_quality: ClockQuality = ClockQuality.UNKNOWN
    trace_id: str | None = Field(default=None, min_length=32, max_length=32)
    span_id: str | None = Field(default=None, min_length=16, max_length=16)
    model: ModelIdentity | None = None
    parameters: GenerationParameters | None = None
    system_instruction_digest: DigestRef | None = None
    input_digests: tuple[DigestRef, ...] = Field(default=(), max_length=16)
    retrieval_digests: tuple[DigestRef, ...] = Field(default=(), max_length=32)
    output_digests: tuple[DigestRef, ...] = Field(default=(), max_length=16)
    tool: ToolObservation | None = None
    human_oversight: HumanOversight | None = None
    policy_refs: tuple[str, ...] = Field(default=(), max_length=64)
    content_capture: Literal["digest_only"] = "digest_only"

    @field_validator("occurred_at", "observed_at")
    @classmethod
    def normalize_time(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("AI Witness timestamps must be timezone-aware")
        return value.astimezone(UTC)

    @field_validator("trace_id", "span_id")
    @classmethod
    def validate_hex_identifier(cls, value: str | None) -> str | None:
        if value is None:
            return None
        try:
            bytes.fromhex(value)
        except ValueError as exc:
            raise ValueError("trace/span identifiers must be hexadecimal") from exc
        return value.lower()

    @field_validator("policy_refs")
    @classmethod
    def validate_policy_refs(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if any(not item or len(item) > 512 for item in value):
            raise ValueError("policy refs must contain 1-512 characters")
        if len(set(value)) != len(value):
            raise ValueError("policy refs must be unique")
        return value

    @model_validator(mode="after")
    def validate_kind_specific_context(self) -> Self:
        if self.kind in {WitnessEventKind.MODEL_REQUEST, WitnessEventKind.MODEL_RESPONSE}:
            if self.model is None:
                raise ValueError("model_request/model_response require model identity")
        if self.kind is WitnessEventKind.MODEL_REQUEST and not self.input_digests:
            raise ValueError("model_request requires at least one input digest")
        if self.kind is WitnessEventKind.RETRIEVAL and not self.retrieval_digests:
            raise ValueError("retrieval requires at least one retrieval digest")
        if self.kind is WitnessEventKind.TOOL_CALL and self.tool is None:
            raise ValueError("tool_call requires tool observation")
        if self.kind is WitnessEventKind.HUMAN_DECISION and self.human_oversight is None:
            raise ValueError("human_decision requires human oversight")
        return self


class AIWitnessEvent(_WitnessFields):
    schema_version: Literal["ets.ai-witness.event.v1"] = "ets.ai-witness.event.v1"

    @model_validator(mode="after")
    def require_response_digest(self) -> AIWitnessEvent:
        if self.kind is WitnessEventKind.MODEL_RESPONSE and not self.output_digests:
            raise ValueError("model_response requires at least one output digest")
        return self


SHA256Hex = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]


class Invocation(StrictModel):
    """One side of an inference attempt. The response identifies the observed model."""

    invocation_id_digest: SHA256Hex
    attempt: int = Field(ge=1, le=1_000_000)
    revision_source: Literal["provider", "runtime", "configuration", "unavailable"]
    outcome: Literal["success", "error", "timeout", "cancelled"] | None = None
    transition: Literal["alias_resolution", "fallback", "version_change"] | None = None
    tool_call_ids: tuple[SHA256Hex, ...] = Field(default=(), max_length=64)

    @model_validator(mode="after")
    def check_response(self) -> Invocation:
        if self.tool_call_ids and self.outcome != "success":
            raise ValueError("only successful responses may propose tools")
        if len(set(self.tool_call_ids)) != len(self.tool_call_ids):
            raise ValueError("duplicate tool call digest")
        if self.transition and self.outcome is None:
            raise ValueError("model transition belongs on the response")
        return self


class ObservationSummary(StrictModel):
    """Adapter declaration from independent source counters at session close."""

    coverage: Literal["observed", "gap", "unknown"]
    attempts: int = Field(ge=0)
    retrievals: int = Field(ge=0)
    tools: int = Field(ge=0)
    decisions: int = Field(ge=0)


class LoopEvent(_WitnessFields):
    """Versioned observation. Parent references are session-local event IDs."""

    schema_version: Literal["ets.ai-witness.event.v2"] = "ets.ai-witness.event.v2"
    adapter_digest: SHA256Hex
    parent_event_id: str | None = Field(default=None, min_length=1, max_length=64)
    invocation: Invocation | None = None
    requires_approval: bool | None = None
    summary: ObservationSummary | None = None

    @model_validator(mode="after")
    def check_loop_context(self) -> LoopEvent:
        kind = self.kind
        request = kind is WitnessEventKind.MODEL_REQUEST
        response = kind is WitnessEventKind.MODEL_RESPONSE
        boundary = kind in (WitnessEventKind.SESSION_START, WitnessEventKind.SESSION_END)
        if boundary and self.parent_event_id is not None:
            raise ValueError("session boundaries cannot have a parent")
        if not boundary and not request and not self.parent_event_id:
            raise ValueError("loop event requires a parent")
        if (self.summary is not None) != (kind is WitnessEventKind.SESSION_END):
            raise ValueError("only session_end requires a summary")
        if (self.invocation is not None) != (request or response):
            raise ValueError("invocation required exclusively on model events")
        if self.invocation is not None:
            if (self.invocation.outcome is not None) != response:
                raise ValueError("response requires an outcome, request forbids it")
            if (
                self.model is None
                or not self.model.provider.strip()
                or not self.model.model.strip()
            ):
                raise ValueError("provider and model must be nonblank")
            revision = self.model.revision
            if revision is not None and revision.strip().lower() in {
                "",
                "unknown",
                "latest",
                "unavailable",
                "n/a",
                "unspecified",
            }:
                raise ValueError("use unavailable instead of a revision placeholder")
            if (revision is None) != (self.invocation.revision_source == "unavailable"):
                raise ValueError("revision and source disagree")
        elif self.model is not None:
            raise ValueError("model identity requires invocation context")
        if not request and (
            self.input_digests or self.parameters or self.system_instruction_digest
        ):
            raise ValueError("request fields on non-request")
        if bool(self.output_digests) != bool(
            self.invocation and self.invocation.outcome == "success"
        ):
            raise ValueError("only successful responses require output digests")
        if self.retrieval_digests and kind is not WitnessEventKind.RETRIEVAL:
            raise ValueError("retrieval requires a separate observation")
        if (self.human_oversight is not None) != (kind is WitnessEventKind.HUMAN_DECISION):
            raise ValueError("oversight belongs on human_decision")
        action = kind is WitnessEventKind.ACTION_RESULT
        if (self.tool is not None) != (action or kind is WitnessEventKind.TOOL_CALL):
            raise ValueError("tool context required on tool_call and action_result only")
        proposal = self.tool is not None and self.tool.disposition is ToolDisposition.PROPOSED
        if (self.requires_approval is not None) != proposal:
            raise ValueError("proposal must explicitly declare approval policy")
        if self.tool:
            terminal = self.tool.disposition in (ToolDisposition.EXECUTED, ToolDisposition.FAILED)
            if terminal != action or (not action and self.tool.result_digest is not None):
                raise ValueError("execution and results belong on action_result")
            if self.tool.disposition is ToolDisposition.EXECUTED and not self.tool.result_digest:
                raise ValueError("executed action requires a result digest")
        return self


WitnessEvent = AIWitnessEvent | LoopEvent


class SignedWitnessRecord(StrictModel):
    schema_version: Literal[
        "ets.ai-witness.record.v1",
        "ets.ai-witness.record.v2",
    ] = "ets.ai-witness.record.v1"
    event: WitnessEvent
    previous_record_digest: str | None = Field(default=None, min_length=64, max_length=64)
    record_digest: str = Field(min_length=64, max_length=64)
    signing_algorithm: SigningAlgorithm = SigningAlgorithm.ED25519
    signing_key_id: str = Field(min_length=1, max_length=256)
    signature_hex: str = Field(min_length=16, max_length=160)

    @field_validator("previous_record_digest", "record_digest")
    @classmethod
    def validate_record_digest(cls, value: str | None) -> str | None:
        if value is None:
            return None
        try:
            raw = bytes.fromhex(value)
        except ValueError as exc:
            raise ValueError("record digest must be hexadecimal") from exc
        if len(raw) != 32:
            raise ValueError("record digest must be 32 bytes")
        return value.lower()

    @field_validator("signature_hex")
    @classmethod
    def validate_signature_hex(cls, value: str) -> str:
        try:
            bytes.fromhex(value)
        except ValueError as exc:
            raise ValueError("signature must be hexadecimal") from exc
        return value.lower()

    @model_validator(mode="after")
    def validate_signature_contract(self) -> SignedWitnessRecord:
        raw = bytes.fromhex(self.signature_hex)
        if self.schema_version == "ets.ai-witness.record.v1":
            if self.signing_algorithm is not SigningAlgorithm.ED25519:
                raise ValueError("v1 Witness records require Ed25519")
            if len(raw) != 64:
                raise ValueError("Ed25519 signature must be 64 bytes")
            return self

        if self.signing_algorithm is SigningAlgorithm.ED25519:
            if len(raw) != 64:
                raise ValueError("Ed25519 signature must be 64 bytes")
            return self

        try:
            r, s = decode_dss_signature(raw)
        except ValueError as exc:
            raise ValueError("ECDSA P-256 signature must use DER encoding") from exc
        if not 1 <= r < _P256_ORDER or not 1 <= s < _P256_ORDER:
            raise ValueError("ECDSA P-256 signature scalar is out of range")
        if s > _P256_ORDER // 2:
            raise ValueError("ECDSA P-256 signature must use canonical low-S form")
        return self
