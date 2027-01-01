# AI Witness worker checks before deployment

Run in isolated ETS checkouts with the existing Python 3.12+ environment and
project dependencies. Use the repository root as the working directory. None of
these commands enrolls a device, provisions a key, updates an application, or
starts an inference server. Keep the test output outside the checkout.

## T430 local inference

The runtime probe uses the reviewed
[SDK module](https://github.com/ShannonBrayNC/EchoMedia-ContentEngine/blob/4099f55c730a5b86991e22c486f06ae1f2f3408f/sable_chat_sdk/runtime.py)
from a separate local checkout. Its SHA-256 is pinned after CRLF normalization.
Check the existing Sable worker configuration before running. The SDK uses
`SABLE_CHAT_PROVIDER`, `SABLE_CHAT_MODEL` (or the legacy Ollama setting),
`SABLE_CHAT_PORT` and `SABLE_CHAT_TIMEOUT`. It uses the existing API credential
when configured. Do not print secrets. Use only an operator-confirmed local model
and loopback endpoint. Check for a free inference slot first.

From a connected worker with the ContentEngine checkout path in `CONTENT_ENGINE`:

```bash
umask 077
out="$(mktemp -d)"
python -m scripts.ai_witness.qualify_runtime \
  --sdk-runtime "$CONTENT_ENGINE/sable_chat_sdk/runtime.py" \
  --out "$out/runtime.json"
```

This makes one synthetic, non-streaming request using the SDK's real loopback
transport, probes the model before and after, and signs the request, response
and boundaries with a disposable software key. A normal response must name
the configured model and return only the expected token. Use only the
allowlisted visible content. No message text, provider envelopes, credentials
or internal reasoning belong in the report. The probe has no tool execution
path. It does not instrument unrelated applications or existing sessions.

Exit 0 requires success, reconciled execution and runtime revision evidence.
Exit 1 includes unavailable or configured-only revisions, errors, alias mismatch,
drift and incomplete capture. Exit 2 indicates a blocked prerequisite. Discard
any empty or partial output and use a new path on retry. Ollama inventory is a
runtime declaration. A llama.cpp file hash from configuration alone cannot
qualify the loaded bytes. The ephemeral key cannot establish machine identity.
Retain the worker's authenticated job receipt separately.

## Lenovo Windows signing and independent verification

Use an existing **user-scoped, signing-only, nonexportable ECDSA P-256**
qualification key in Microsoft Platform Crypto Provider on the enrolled Lenovo.
The verifier and signer must have the independently enrolled public point in
`ETS_WITNESS_PUBLIC_KEY_HEX` (uncompressed SEC1 hex beginning with 04). The
Lenovo also needs its existing `ETS_WITNESS_KEY_NAME` and PowerShell 7.2+ with
access to Get-Tpm and CIM. Never substitute another key or auto-provision one.

On an independent verifier, generate a fresh challenge in a new private folder.
Retain the original and send only a copy to the Lenovo via the authenticated
worker channel. Each command below assumes that the indicated file is in the
current working directory. Absolute paths are also supported.

```bash
python -m scripts.ai_witness.qualify_signing challenge --challenge challenge.hex
```

On the Lenovo, use the existing enrollment to sign the challenge-bound ETS
record. The helper checks the manufacturer, TPM readiness and key properties,
compares the pinned public point and invokes SignHash inside the provider.

```powershell
python -m scripts.ai_witness.qualify_signing sign --challenge challenge.hex --record answer.json
```

Return only the signed answer to the verifier. Use the original challenge,
the verifier's independent public point and a protected single-use workspace.

```bash
python -m scripts.ai_witness.qualify_signing verify --challenge challenge.hex --record answer.json
```

A successful verification creates an exclusive `.used` marker next to the
challenge and records the verified digest. Preserve that marker. Reusing
copies or deleting state defeats local replay tracking. A matching signature
establishes possession of the enrolled key. Require the enrollment's independent
hardware-custody evidence before claiming TPM residency. These checks do not
perform a PCR quote, boot appraisal or full appliance qualification. See the
[appliance runbook](../../docs/test/ETS_AI_WITNESS_HARDWARE_QUALIFICATION_RUNBOOK.md).
For a Linux Lenovo, use the existing TPM2 tools signer and approved device
profile. Do not run the Windows helper or assume a TPM context handle.
