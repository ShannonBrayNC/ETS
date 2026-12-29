# Orchard evidence review for the proposed FSU pilot

Seven students can run this 45–60 minute exercise on paper after an authorized HTB assignment. Orchard is an invented simulator. No HTB data, content, integrations, accounts or student identifiers are involved.

## Print for students

Print seven single-sided sets. Fold the checks behind each packet before distribution. Everyone reviews all three cases and submits one worksheet.

- [Packet A](Packet-A.pdf)
- [Packet B](Packet-B.pdf)
- [Packet C](Packet-C.pdf)
- [Student worksheet](Student-Worksheet.pdf)

## Faculty preparation

[Instructor answer key and 10-point rubric](Instructor-Key.pdf). This repository is public. Distribute only the four student files. Use the activity for practice, not a secure exam.

## Optional offline demonstration

Before class, use the ETS environment described in the repository's CONTRIBUTING.md. From the repository root with ETS dependencies installed, run the following offline.

```shell
python -m docs.classroom.fsu.check_packets
```

The script reads records.json. It pins the classroom public key by SHA-256 fingerprint, verifies Ed25519 signatures on the 32 raw bytes of each receipt digest with the cryptography library, then uses ETS verify_event_hash on each presented event. No private key is included. The key represents a fictional issuer only. Trust in the printed teaching materials and script is assumed.

Each content_hash refers to the UTF-8 string Orchard/ followed by the run ID without a newline. The event digest also covers metadata, including action. B3 was changed from pending to accepted after signing. All eight receipt signatures should verify, with seven event matches and one deliberate B3 mismatch. A mismatch is a demonstration result, not a script failure. An invalid signature or key stops the demonstration. Compare the printed prefixes with the full digests if desired.

These checks do not establish completeness, authorization outside the scenario, identity, independent truth or log inclusion. Students apply the printed rule separately. Keep the answer key and these notes out of the initial student handout.
