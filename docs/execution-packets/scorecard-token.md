# Packet: create SCORECARD_REPO_TOKEN (2 repos)

Clears: Scorecard reds in szl-openshell-receipts and szl-runbook-catalog. Both repos currently have zero Actions secrets; the reusable Scorecard gate fails closed without the reader token (the github.token fallback cannot satisfy the Scorecard GraphQL client on private repos).

What the workflow reads (scorecard.yml private-reader job): one GraphQL query for repository -> commit at SHA -> history, associatedPullRequests (labels, reviews), and issues. The token therefore needs read-only contents, issues and pull requests.

Steps:

1. GitHub -> Settings -> Developer settings -> Personal access tokens -> Fine-grained tokens -> Generate new token.
2. Repository access: Only select repositories: szl-holdings/szl-openshell-receipts and szl-holdings/szl-runbook-catalog.
3. Permissions: Contents Read-only, Issues Read-only, Pull requests Read-only (Metadata Read-only is mandatory and preselected).
4. Expiry: shortest that covers the weekly Scorecard cadence (30 to 60 days suggested).
5. Generate, copy the value once.
6. In szl-openshell-receipts: Settings -> Secrets and variables -> Actions -> New repository secret -> Name: SCORECARD_REPO_TOKEN -> paste value -> Add secret.
7. Repeat in szl-runbook-catalog.
8. Delete any local copy of the token value.

Paste back (never the token value): confirmation that SCORECARD_REPO_TOKEN exists in each repo (secret list page), plus the PAT expiration date.

After that: the seat dispatches fresh Scorecard runs in both repos and verifies green same-lap.
