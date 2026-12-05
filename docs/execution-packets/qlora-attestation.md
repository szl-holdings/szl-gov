# Packet: qlora provenance attestation

Evidence (OUV2-P19, public API only):

- SZLHOLDINGS/szl-qlora-smoke-7b-v1: 401 Unauthorized on direct fetch (private now). It appeared in the public author listing on 2026-12-04 (it tripped the same a11oy guard) and is absent from today's unauthenticated listing (91 models).
- SZLHOLDINGS/szl-train-puzzles-7b-v1: public, created 2026-12-04T04:41:32Z, lastModified 2026-12-04T16:39:04Z, license apache-2.0, base Qwen/Qwen2.5-7B-Instruct (finetune), 0 downloads at observation.

Requested attestation (fill in, mark UNKNOWN where evidence is missing, do not invent):

- Both models were created by me or authorized automation: YES/NO
- The szl-qlora-smoke-7b-v1 visibility change to private was intentional: YES/NO
- Base model: Qwen/Qwen2.5-7B-Instruct (confirmed from public tags)
- Dataset/version or hash: <value or UNKNOWN>
- Adapter commit/hash: <value or UNKNOWN>
- Training config: <value or UNKNOWN>
- Code commit: <value or UNKNOWN>
- Evaluation artifact: <value or UNKNOWN>
- Signed/dated: <name, date>

Paste back: the completed attestation. The seat files it with the PR #4174 merge evidence.
