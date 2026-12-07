# szl-gov PyPI release admission (source-owned, OIDC only)

**Current disposition (2026-12-07): PUBLICATION_VERIFIED; PROVENANCE_RECONCILIATION OPEN.**

A fresh public readback on 2026-12-07 returned HTTP 200 for
`https://pypi.org/project/szl-gov/` and `https://pypi.org/pypi/szl-gov/json`.
PyPI serves `szl-gov==0.1.0), and the GitHub repository has the exact
`v0.1.0` tag. The package therefore exists publicly and its release version
matches the source tag. This supersedes the 2026-11-17 404/publication-hold
observation.

The current readback verified:

- wheel SHA256:
  `8007ff5cf6965e796f747c32955cd67955aff97f63c94c49a2e3258d36989de0`
- sdist SHA256:
  `4f1f42096e4ce4253428eaac0bce4a9cd5abe8a6269b21edc8d0fdef484cc993`
- PyPI project URLs point to `szl-holdings/szl-gov` and `https://a-11-oy.com`.
- The wheel metadata reports version `0.1.0`, top-level project identity
  `szl-gov`, and the expected repository URL.

**Open:** this readback does not by itself prove which Trusted Publisher
configuration uploaded the files, nor does it prove PEP 740 provenance for
this release. Keep those as explicit follow-up checks.

## One release path

- Canonical Python source: `szl-holdings/szl-gov` protected `main`.
- Package: `szl-gov`; released version `0.1.0`; top-level import
  `szl_gov`; source URL bound to the GitHub repository in `pyproject.toml`.
- The [workflow](../.github/workflows/publish-pypi.yml) builds both sdist and
  wheel, checks metadata with Twine, enforces tag-to-version exactness, rejects
  duplicate PyPI versions, validates the complete wheel's top-level import in
  an isolated virtualenv, emits a release-gate receipt, and uses only
  **PyPI Trusted Publishing** (GitHub OIDC with limited `id-token: write`).
- The [release gate](../.github/scripts/szl_pypi_release_gate.py) is the
  byte-identical, versioned SZL publisher copied from the source-owned
  `szl-holdings/szl-receipt` lane. It uses no API key.

The `v0.1.0` tag exists and the public artifacts are present. No API token
or private key was accessed or published during this reconciliation.

## Provenance follow-up

1. Read back the PyPI project metadata and file attestations for `0.1.0`.
2. Confirm the PyPI Trusted Publisher is bound to
   `szl-holdings/szl-gov`, workflow `publish-pypi.yml`, and environment
   `pypi`; record the exact configuration as a receipt.
3. Compare the two PyPI file hashes above with the tag build artifacts and
   release-gate receipt from the `v0.1.0` workflow.
4. Verify the installed import in an isolated environment and record
   `PUBLICATION_VERIFIED` plus `PROVENANCE_VERIFIED` only after all matches.
5. If any attestation or source hash differs, open a scoped remediation PR;
   never overwrite the existing PyPI version.

## Scope and claims

A public PyPI project and a matching GitHub tag do not by themselves prove
Trusted Publisher configuration, PEP 740 provenance, Hugging Face deployment,
Cloudflare monetization, or academic peer review. Keep each claim tied to its
own public readback and receipt.

Upstream canonical publisher: [szl-receipt release workflow](https://github.com/szl-holdings/szl-receipt/blob/main/.github/workflows/publish-pypi.yml).
