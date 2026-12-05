# Packet: Stripe live prices

Status: BLOCKED on price card approval. pricing/price-table.yaml in szl-gov is still status DRAFT, approval: not-approved, values_approved: false (as_of 2026-11-19, qori_price_card_draft_2026-11-19). No Stripe write should happen before the card is approved.

Steps:

1. Approve the price card: either state approval in chat (the seat prepares the PR flipping the approval fields) or edit pricing/price-table.yaml yourself.
2. Stripe Dashboard -> Products -> Prices, switch to Live mode.
3. Create the prices per the approved card (Lite 0.30 / 0.03 / 3.00 USD per 1M uncached/cached/output tokens; minimum per call 0.002 USD; credit packs 10, 50, 200 USD; live floor stays 0.02 USD per call). Do not change any existing price.
4. Copy the new price IDs.

Paste back (no secret keys ever): price IDs, amounts, currencies, intervals, product mapping.

After that: the seat reconciles the price IDs against pricing/generated/stripe-lookup-keys.json and opens a propose-only PR if the lookup keys need updating.
