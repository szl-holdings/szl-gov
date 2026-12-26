# verify-service

Loopback receipt verifier. Front end and back end in one process.

  pip install -r requirements.txt
  python -m uvicorn app:app --host 127.0.0.1 --port 8901

Endpoints
  GET  /healthz    liveness, algorithm allowlist, canonicalisation modes
  GET  /           the verifier page, no build step
  POST /v1/verify  {"envelope": {...}, "public_key_pem": "...", "keyid": "optional"}

Properties
  no key storage, no persistence, no egress
  algorithm must be declared and must match the key type; no fallback attempt
  canonicalisation is explicit (dsse-pae-v1 or jcs-rfc8785-v1); unknown is refused
  legacy envelopes without alg are accepted only for application/vnd.in-toto+json
  and are reported as alg_source=inferred-from-key
