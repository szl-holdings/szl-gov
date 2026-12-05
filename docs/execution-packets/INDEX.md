# Owner execution packets (OUV2-P19)

One packet per open owner gate. Each packet lists the exact action, the guard it clears, and the paste-back evidence the CTO seat verifies same-lap. Ordered by deadline and dependency.

Order:

1. nyl-fingerprints.md — hard deadline Wed Dec 9
2. scorecard-token.md — clears Scorecard reds in 2 repos
3. merge-4174.md — clears a11oy-net hf-inventory-refresh daily failures
4. merge-20.md — szl-billing governed x402 middleware
5. cf-export-chat-rule.md — clears the szl-gov x402 witness red
6. stripe-live-prices.md — depends on price card approval
7. qlora-attestation.md — provenance attestation for 2 HF models

Reply format (chat, one line per packet):

    PACKET <name>: DONE/BLOCKED + evidence

Never paste token values, secret keys, or raw export contents into chat. Every packet lists exactly what to paste back instead.
