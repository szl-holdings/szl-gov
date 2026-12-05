# Packet: NYL fingerprints (DEADLINE Wed Dec 9)

Hard deadline: complete before Wednesday, December 9. If this cannot be done by Dec 8, reply BLOCKED with the blocker so the seat can escalate.

Context: the david-leads repo (David Abraham, NYL financial professional). The codebase carries fingerprint fields: signing_key_fingerprint (64-hex, validated in app/domain/source_policy.py, carried through app/domain/source_admission.py), plus identifier/candidate fingerprints in app/evidence_constellation.py.

Owner action:

1. Confirm the exact fingerprint set required for the NYL deliverable (signing key fingerprint and/or evidence constellation fingerprints).
2. Record each fingerprint value (64-hex) with its capture timestamp.
3. If a signing key must be generated, record the key fingerprint at creation.

Paste back: fingerprint values (they are public-safe digests, not keys), what each identifies, and capture timestamps.

If the required scope differs from the above, reply with one line describing the actual required artifact and the seat re-issues the packet.
