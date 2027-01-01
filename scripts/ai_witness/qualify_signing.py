"""Windows TPM signing probe and independent verifier for a fresh ETS challenge."""

from __future__ import annotations

import argparse
import hashlib
import os
import re
import secrets
import subprocess
from datetime import UTC, datetime
from pathlib import Path

from ets.ai_witness import (
    AIWitnessEvent,
    AIWitnessLedger,
    DigestRef,
    SignedWitnessRecord,
    SigningAlgorithm,
    TPM2ToolsECDSASigner,
    WitnessEventKind,
    WitnessSigner,
)

WORKLOAD = "ets:qualification:windows-cng-p256"
WITNESS = "aiw:windows-signing-probe"


class WindowsRunner:
    """Use the ETS digest runner protocol with the Windows Platform Crypto Provider."""

    def __init__(self, point: str):
        if not re.fullmatch(r"04[0-9a-f]{128}", point):
            raise ValueError("enrolled P-256 point required")
        self.point = point

    def sign_digest(
        self, *, executable: str, key_context: str, digest: bytes, timeout_seconds: float
    ) -> bytes:
        if len(digest) != 32:
            raise ValueError("expected SHA-256")
        command = [
            executable,
            "-NoProfile",
            "-NonInteractive",
            "-File",
            str(Path(__file__).with_name("Sign-WitnessDigest.ps1")),
            "-Digest",
            digest.hex(),
            "-PublicPoint",
            self.point,
        ]
        result = subprocess.run(
            command, timeout=timeout_seconds, check=True, capture_output=True, shell=False
        )
        return bytes.fromhex(result.stdout.decode("ascii").strip())


def nonce_hash(nonce: str) -> str:
    if not re.fullmatch(r"[0-9a-f]{64}", nonce):
        raise ValueError("fresh 32-byte challenge required")
    return hashlib.sha256(bytes.fromhex(nonce)).hexdigest()


def issue(signer: WitnessSigner, nonce: str) -> SignedWitnessRecord:
    ledger = AIWitnessLedger(witness_id=WITNESS, signer=signer)
    now = datetime.now(UTC)
    return ledger.record(
        AIWitnessEvent(
            witness_id=WITNESS,
            workload_ref=WORKLOAD,
            session_id=secrets.token_hex(16),
            sequence=0,
            event_id=secrets.token_hex(16),
            kind=WitnessEventKind.ACTION_RESULT,
            occurred_at=now,
            observed_at=now,
            input_digests=(DigestRef(digest=nonce_hash(nonce)),),
        )
    )


def verify(record: SignedWitnessRecord, point: str, nonce: str) -> bool:
    return (
        record.schema_version == "ets.ai-witness.record.v2"
        and record.signing_algorithm is SigningAlgorithm.ECDSA_P256_SHA256
        and type(record.event) is AIWitnessEvent
        and record.event.kind is WitnessEventKind.ACTION_RESULT
        and record.event.witness_id == WITNESS
        and record.event.workload_ref == WORKLOAD
        and record.event.input_digests == (DigestRef(digest=nonce_hash(nonce)),)
        and AIWitnessLedger.verify_chain([record], point)
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["challenge", "sign", "verify"])
    parser.add_argument("--challenge", type=Path, required=True)
    parser.add_argument("--record", type=Path)
    args = parser.parse_args()
    try:
        if args.action == "challenge":
            with args.challenge.open("x", encoding="ascii") as out:
                out.write(secrets.token_hex(32))
            print("Fresh challenge created. Retain the original on the verifier.")
            return 0
        if not args.record:
            raise ValueError("missing record")
        nonce = args.challenge.read_text(encoding="ascii").strip()
        nonce_hash(nonce)
        point = os.environ["ETS_WITNESS_PUBLIC_KEY_HEX"].lower()
        runner = WindowsRunner(point)
        if args.action == "sign":
            if (
                os.name != "nt"
                or not os.environ.get("ETS_WITNESS_KEY_NAME")
                or args.record.exists()
            ):
                raise ValueError("not ready")
            signer = TPM2ToolsECDSASigner(
                key_id="enrolled-qualification-key",
                key_context="windows-user",
                public_key_hex=point,
                runner=runner,
                executable="pwsh",
                timeout_seconds=30,
            )
            record = issue(signer, nonce)
            if not verify(record, point, nonce):
                raise ValueError("local verification failed")
            with args.record.open("x", encoding="utf-8") as out:
                out.write(record.model_dump_json())
            print("Local signature verified. Independent verification pending.")
            return 0
        record = SignedWitnessRecord.model_validate_json(args.record.read_bytes())
        if not verify(record, point, nonce):
            raise ValueError("invalid challenge response")
        # Consume the verifier challenge exactly once after successful verification.
        with args.challenge.with_suffix(args.challenge.suffix + ".used").open("x") as used:
            used.write(record.record_digest)
        print("Verified signature and challenge. Key residency and platform attestation separate.")
        return 0
    except Exception:
        print("BLOCKED: check fresh challenge, Windows TPM, enrolled key, public point and paths")
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
