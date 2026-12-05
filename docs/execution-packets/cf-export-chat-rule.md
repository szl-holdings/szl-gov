# Packet: Cloudflare monetization rules export + chat rule decision

Clears: the szl-gov scheduled workflow "x402 public route policy witness" (run 47325184098, red since Dec 4). Root cause (OUV2-P15): the committed catalog snapshot as_of 2026-11-13 exceeds the freshness window, and the /v1/chat/ route 404s live (edge drift vs a catalog that still lists it).

## A) Fresh rules export (unblocks a same-lap PR)

1. Cloudflare dashboard -> the a-11-oy.com zone -> the monetization gateway rules. The 2026-11-13 snapshot came from a Cloudflare API readback; an API GET of the rules or a dashboard export both work.
2. Save the raw JSON export to a scratch path outside all repos (for example C:/SZL/exports/).
3. Paste back: export filename, rule count, SHA-256 of the file, and the header/first key only. Never paste raw export contents into chat. If the file must reach the seat, hand it over via the device rail.
4. The seat then runs the repo pipeline (tools/pricing_catalog.py redact -> check -> generate), updates catalog.yaml as_of plus the snapshot, and opens a propose-only PR the same lap.

## B) Chat rule decision (one line)

The /v1/chat/ rule exists in the catalog ($0.02 USDC, Doctrine chat, any a-11-oy.com host) but the live route 404s. Choose one:

- RE-ENABLE: restore the /v1/chat/ route at the edge; the seat verifies the 402 challenge and the witness.
- REMOVED: confirm the route is deliberately gone; the seat prepares the catalog update PR that drops it.

Paste back for A: filename, rule count, sha256, header row. For B: RE-ENABLE or REMOVED (+ one sentence why).
