"""Portable harness checks, with no hardware assertions."""

import json
from http.client import HTTPException
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from ets.ai_witness import SignedWitnessRecord, SoftwareECDSAP256Signer, assess_loop
from scripts.ai_witness.qualify_runtime import load_runtime, qualify
from scripts.ai_witness.qualify_signing import WindowsRunner, issue, verify


def runtime(provider: str = "ollama", revision: str = "a" * 64) -> Mock:
    sdk = Mock()
    sdk.HTTPException = HTTPException
    sdk.Settings.load.return_value = SimpleNamespace(provider=provider, model="fixture")
    sdk.probe.return_value = SimpleNamespace(
        provider=provider,
        model="fixture",
        model_revision=revision,
        runtime_version="test",
        revision_source="runtime-reported" if provider == "ollama" else "operator-configured",
    )
    sdk.payload.return_value = {"model": "fixture", "messages": ["input-canary"]}
    msg = {"content": "ETS_OK", "auxiliary": "envelope-canary"}
    sdk.request.return_value = {
        "model": "fixture",
        "done": True,
        "message": msg,
        "choices": [{"message": msg, "finish_reason": "stop"}],
    }
    return sdk


@pytest.mark.parametrize("provider", ["ollama", "llamacpp"])
def test_runtime_minimized_envelope_and_provenance(provider: str) -> None:
    sdk = runtime(provider)
    result = qualify(sdk)
    wire = json.dumps(result)
    assert "canary" not in wire and "ETS_OK" not in wire
    assert sdk.request.call_count == 1 and sdk.probe.call_count == 2
    records = [SignedWitnessRecord.model_validate_json(json.dumps(r)) for r in result["records"]]
    report = assess_loop(records, result["public_key_hex"])
    assert report.execution == "complete" and result["outcome"] == "success"
    assert report.fully_versioned is (provider == "ollama")


@pytest.mark.parametrize("error", [TimeoutError, HTTPException, ValueError])
def test_runtime_failure_is_signed_without_raw_exception(error: type[Exception]) -> None:
    sdk = runtime()
    sdk.request.side_effect = error("sensitive diagnostic")
    result = qualify(sdk)
    assert result["assessment"]["execution"] == "incomplete"
    assert result["outcome"] == ("timeout" if error is TimeoutError else "error")
    assert "sensitive" not in json.dumps(result)


def test_postflight_model_change_blocks_pass() -> None:
    sdk = runtime()
    sdk.probe.side_effect = [sdk.probe.return_value, runtime(revision="b" * 64).probe.return_value]
    report = qualify(sdk)
    assert report["assessment"]["changed_model_sequences"] == [2]
    assert not report["fully_versioned"]


@pytest.mark.parametrize(
    "changes",
    [
        {"model": "wrong"},
        {"done": False},
        {"message": {"content": "unapproved"}},
        {"message": {"content": "ETS_OK", "tool_calls": [1]}},
    ],
)
def test_unmatched_or_unexpected_reply(changes: dict[str, object]) -> None:
    sdk = runtime()
    sdk.request.return_value.update(changes)
    report = qualify(sdk)
    assert report["outcome"] == "error" and not report["fully_versioned"]


def test_no_loading_unreviewed_runtime(tmp_path: Path) -> None:
    path = tmp_path / "runtime.py"
    path.write_text("raise AssertionError()")
    with pytest.raises(ValueError, match="unreviewed"):
        load_runtime(path)


def test_challenge_signature_replay_and_binding() -> None:
    signer = SoftwareECDSAP256Signer(key_id="software-test", private_scalar_hex="12" * 32)
    other = SoftwareECDSAP256Signer(key_id="other", private_scalar_hex="23" * 32)
    nonce = "ab" * 32
    record = issue(signer, nonce)
    assert verify(record, signer.public_key_hex, nonce)
    assert not verify(record, other.public_key_hex, nonce)
    assert not verify(record, signer.public_key_hex, "00" * 32)
    assert not verify(
        record.model_copy(update={"signature_hex": "00" * 64}), signer.public_key_hex, nonce
    )
    with pytest.raises(ValueError):
        issue(signer, "short")
    with pytest.raises(ValueError):
        WindowsRunner("not-a-public-point")
