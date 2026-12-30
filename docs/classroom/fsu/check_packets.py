"""Run with Python from the repository root after installing ETS."""
import hashlib
import json
from pathlib import Path

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

from ets.verifier import verify_event_hash

PIN = "48fa6f6c37f736934aa3806e511a2069edf1244d2e60eaed2ed98e5ccb6cc147"


def main():
    records = json.loads(Path(__file__).with_name("records.json").read_text())
    raw = bytes.fromhex(records["public_key"])
    if hashlib.sha256(raw).hexdigest() != PIN:
        raise ValueError("Unexpected classroom key")
    key = Ed25519PublicKey.from_public_bytes(raw)
    for case in "ABC":
        for row in records["cases"][case]:
            event = row["event"]
            digest = row["receipt"]
            key.verify(bytes.fromhex(row["signature"]), bytes.fromhex(digest))
            check = verify_event_hash(event, digest)
            print(case, event["event_id"], "signature OK",
                  "ETS match" if check.valid else "ETS MISMATCH")
    print("Check required events and claim support separately.")


if __name__ == "__main__":
    main()
