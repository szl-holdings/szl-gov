"""Portable conformance run against a live verify-service.

Generates throwaway keys, signs one in-toto statement two ways, and asserts the
service verdicts. No estate key, no network beyond 127.0.0.1, no test fixtures.
Usage: python conformance.py [base_url]
"""
import base64
import json
import sys
import urllib.error
import urllib.request

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec, ed25519

BASE = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8901"
MEDIA = "application/vnd.in-toto+json"
PRED = "https://szl.dev/GovernedAction/v1"


def pae(ptype, payload):
    return b"DSSEv1 %d %s %d %s" % (len(ptype), ptype, len(payload), payload)


def b64e(raw):
    return base64.b64encode(raw).decode().rstrip("=")


def post(envelope, pem, keyid=None, alg=None):
    body = {"envelope": envelope, "public_key_pem": pem}
    if keyid:
        body["keyid"] = keyid
    if alg:
        body["alg"] = alg
    req = urllib.request.Request(BASE + "/v1/verify", data=json.dumps(body).encode(),
                                 headers={"content-type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            return resp.status, json.loads(resp.read())
    except urllib.error.HTTPError as err:
        return err.code, json.loads(err.read())


statement = {"_type": "https://in-toto.io/Statement/v1",
             "subject": [{"name": "szl", "digest": {"sha256": "0" * 64}}],
             "predicateType": PRED,
             "predicate": {"action": "ci.conformance", "truth_state": "OBSERVED",
                           "completeness": "COMPLETE", "evidence": []}}
payload = json.dumps(statement, sort_keys=True).encode()
msg = pae(MEDIA.encode(), payload)


def pem_of(key):
    return key.public_key().public_bytes(serialization.Encoding.PEM,
                                         serialization.PublicFormat.SubjectPublicKeyInfo).decode()


def envelope(sig, keyid, alg=None):
    entry = {"keyid": keyid, "sig": b64e(sig)}
    if alg:
        entry["alg"] = alg
    return {"payloadType": MEDIA, "payload": b64e(payload), "signatures": [entry]}


ed_key = ed25519.Ed25519PrivateKey.generate()
ed_pem = pem_of(ed_key)
ed_sig = ed_key.sign(msg)
ed_env = envelope(ed_sig, "conformance-ed25519")

p256_key = ec.generate_private_key(ec.SECP256R1())
p256_pem = pem_of(p256_key)
p256_sig = p256_key.sign(msg, ec.ECDSA(hashes.SHA256()))
p256_env = envelope(p256_sig, "conformance-p256")

cases = [
    ("ed25519 accept", ed_env, ed_pem, 200, None),
    ("p256 accept", p256_env, p256_pem, 200, None),
    ("ed envelope / p256 key", ed_env, p256_pem, 422, "SIGNATURE_INVALID"),
    ("p256 envelope / ed key", p256_env, ed_pem, 422, "SIGNATURE_INVALID"),
    ("declared alg mismatch", envelope(ed_sig, "conformance-ed25519", "es256"), ed_pem, 422,
     "TYPE_MISMATCH:declared=p256,key=ed25519"),
    ("tampered payload", {"payloadType": MEDIA, "payload": b64e(payload + b" "),
                          "signatures": [{"keyid": "conformance-ed25519", "sig": b64e(ed_sig)}]},
     ed_pem, 422, "SIGNATURE_INVALID"),
    ("unreadable key", ed_env, "--not-a-key--", 422, "UNREADABLE_PUBLIC_KEY"),
    ("missing key", ed_env, None, 400, "MISSING_PUBLIC_KEY"),
]

fails = 0
for case in cases:
    label, env, pem, want_status, want_code = case[:5]
    want_alg = case[5] if len(case) > 5 else None
    body = dict(env)
    status, resp = post(body, pem, alg=want_alg) if pem is not None else post(body, "")
    got_code = resp.get("reason") if isinstance(resp, dict) else None
    ok = status == want_status and (want_code is None or got_code == want_code)
    if not ok:
        fails += 1
    print("%-24s want %s/%-18s got %s/%-18s %s" % (
        label, want_status, want_code or "-", status, got_code or "-", "PASS" if ok else "FAIL"))

print("\n%d/%d cases pass" % (len(cases) - fails, len(cases)))
sys.exit(1 if fails else 0)
