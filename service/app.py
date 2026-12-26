"""verify-service - production wiring for the SZL receipt verifier.

Back end: FastAPI, loopback by default, no key storage, no egress.
Core: algorithm-agile DSSE verification (G1) over Ed25519 and P-256 (G2),
with explicit canonicalisation and fail-closed defaults.

Endpoints:
  GET  /healthz    liveness, allowlist, canons, version
  GET  /           the verifier page (single file, no build step)
  POST /v1/verify  {"envelope": {...}, "public_key_pem": "...", "keyid": "optional"}

Nothing is persisted. The public key is used for one verification and dropped.
"""
from __future__ import annotations

import base64
import hashlib
import json
import os

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec, ed25519
from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse

VERSION = "1.0.0"
ESTATE_MEDIA = "application/vnd.in-toto+json"
ALLOWED = {"ed25519": "ed25519", "ecdsa-p256-sha256": "p256", "es256": "p256", "p256": "p256"}
CANONS = {"dsse-pae-v1", "jcs-rfc8785-v1"}
DEFAULT_CANON = "dsse-pae-v1"
MAX_ENVELOPE = 262144
MAX_KEY = 8192
ACCEPT, REJECT, ACCEPT_UNKNOWN = 0, 1, 2


def pae(payload_type: bytes, payload: bytes) -> bytes:
    return b"DSSEv1 %d %s %d %s" % (len(payload_type), payload_type, len(payload), payload)


def jcs(value):
    """RFC 8785 subset. Floats are refused rather than approximated."""
    if value is True:
        return "true"
    if value is False:
        return "false"
    if value is None:
        return "null"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        raise ValueError("UNSUPPORTED_TYPE:float")
    if isinstance(value, str):
        return json.dumps(value, ensure_ascii=False)
    if isinstance(value, list):
        return "[" + ",".join(jcs(item) for item in value) + "]"
    if isinstance(value, dict):
        items = sorted(value.items(), key=lambda kv: kv[0].encode("utf-16-be"))
        return "{" + ",".join(json.dumps(k, ensure_ascii=False) + ":" + jcs(v)
                              for k, v in items) + "}"
    raise ValueError("UNSUPPORTED_TYPE:" + type(value).__name__)

def b64d(text: str) -> bytes:
    return base64.b64decode(text + "=" * (-len(text) % 4))


def key_family(pk) -> str:
    if isinstance(pk, ed25519.Ed25519PublicKey):
        return "ed25519"
    if isinstance(pk, ec.EllipticCurvePublicKey):
        return "p256" if pk.curve.name == "secp256r1" else "ec:" + pk.curve.name
    return type(pk).__name__


def key_fingerprint(pk) -> str:
    der = pk.public_bytes(serialization.Encoding.DER,
                          serialization.PublicFormat.SubjectPublicKeyInfo)
    return hashlib.sha256(der).hexdigest()


def verify_envelope(env, pem_text, expect_keyid=None):
    result = {
        "verdict": "REJECT", "reason": None, "payloadType": None, "canon": None,
        "alg": None, "alg_source": None, "keyid": None, "key_fp": None,
        "predicateType": None,
    }

    def reject(reason):
        result["reason"] = reason
        return REJECT, result

    if not isinstance(env, dict):
        return reject("ENVELOPE_NOT_OBJECT")
    sigs = env.get("signatures")
    if not isinstance(sigs, list) or not sigs:
        return reject("NO_SIGNATURE")
    payload_type = env.get("payloadType")
    if not isinstance(payload_type, str) or not payload_type:
        return reject("MISSING_PAYLOAD_TYPE")
    result["payloadType"] = payload_type
    try:
        payload = b64d(env.get("payload") or "")
    except Exception:
        return reject("BAD_PAYLOAD_ENCODING")
    canon = env.get("canon") or sigs[0].get("canon") or DEFAULT_CANON
    result["canon"] = canon
    if canon not in CANONS:
        return reject("UNSUPPORTED_CANON")
    if canon == "jcs-rfc8785-v1":
        try:
            msg = jcs(json.loads(payload)).encode()
        except ValueError as err:
            return reject(str(err))
    else:
        msg = pae(payload_type.encode(), payload)
    try:
        pk = serialization.load_pem_public_key(pem_text.encode())
    except Exception:
        return reject("UNREADABLE_PUBLIC_KEY")
    fam = key_family(pk)
    result["key_fp"] = key_fingerprint(pk)

    declared = {(s.get("alg") or s.get("algorithm") or "").strip().lower() for s in sigs}
    if len(declared) > 1:
        return reject("AMBIGUOUS_ALG")
    alg = declared.pop()
    if not alg:
        if payload_type != ESTATE_MEDIA:
            return reject("MISSING_ALG")
        if fam not in ("ed25519", "p256"):
            return reject("MISSING_ALG")
        want, source = fam, "inferred-from-key"
    else:
        if alg not in ALLOWED:
            return reject("UNSUPPORTED_ALG")
        want, source = ALLOWED[alg], "declared"
    result["alg"] = alg or want
    result["alg_source"] = source
    if want != fam:
        return reject("TYPE_MISMATCH:declared=%s,key=%s" % (want, fam))
    keyid = sigs[0].get("keyid")
    result["keyid"] = keyid
    if expect_keyid is not None and keyid != expect_keyid:
        return reject("KEYID_MISMATCH")
    for index, sig in enumerate(sigs):
        try:
            raw = b64d(sig.get("sig") or "")
        except Exception:
            return reject("BAD_SIGNATURE_ENCODING")
        try:
            if fam == "ed25519":
                pk.verify(raw, msg)
            else:
                pk.verify(raw, msg, ec.ECDSA(hashes.SHA256()))
        except InvalidSignature:
            return reject("SIGNATURE_INVALID" if index == 0 else "SIGNATURE_INVALID:%d" % index)
        except Exception as err:
            return reject("SIGNATURE_UNVERIFIABLE:" + type(err).__name__)
    try:
        statement = json.loads(payload)
    except ValueError:
        statement = None
    if isinstance(statement, dict):
        result["predicateType"] = statement.get("predicateType")
    if payload_type != ESTATE_MEDIA:
        result["verdict"] = "ACCEPT_UNKNOWN_PREDICATE"
        result["reason"] = "signature valid; predicate semantics not asserted by this build"
        return ACCEPT_UNKNOWN, result
    if not isinstance(statement, dict) or not isinstance(statement.get("predicate"), dict):
        return reject("NOT_A_STATEMENT")
    result["verdict"] = "ACCEPT"
    result["reason"] = "OK"
    return ACCEPT, result

app = FastAPI(title="SZL receipt verifier", version=VERSION)
STATIC = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static")


@app.get("/healthz")
def healthz():
    return {"ok": True, "version": VERSION, "algs": sorted(ALLOWED),
            "canons": sorted(CANONS), "estate_media_type": ESTATE_MEDIA,
            "persistence": "none", "egress": "none"}


@app.get("/")
def index():
    return FileResponse(os.path.join(STATIC, "index.html"), media_type="text/html")


@app.post("/v1/verify")
async def verify(request: Request):
    raw = await request.body()
    if len(raw) > MAX_ENVELOPE + MAX_KEY + 1024:
        return JSONResponse(status_code=413,
                            content={"verdict": "REJECT", "reason": "BODY_TOO_LARGE"})
    try:
        body = json.loads(raw or b"{}")
    except ValueError:
        return JSONResponse(status_code=400,
                            content={"verdict": "REJECT", "reason": "BODY_NOT_JSON"})
    env = body.get("envelope")
    if isinstance(env, str):
        try:
            env = json.loads(env)
        except ValueError:
            return JSONResponse(status_code=400,
                                content={"verdict": "REJECT", "reason": "ENVELOPE_NOT_JSON"})
    pem = body.get("public_key_pem") or body.get("public_key") or ""
    if not isinstance(pem, str) or not pem.strip():
        return JSONResponse(status_code=400,
                            content={"verdict": "REJECT", "reason": "MISSING_PUBLIC_KEY"})
    if len(pem) > MAX_KEY:
        return JSONResponse(status_code=413,
                            content={"verdict": "REJECT", "reason": "KEY_TOO_LARGE"})
    code, result = verify_envelope(env, pem, body.get("keyid"))
    status = 200 if code != REJECT else 422
    return JSONResponse(status_code=status, content={"http": status, **result})


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host=os.environ.get("SZL_BIND", "127.0.0.1"),
                port=int(os.environ.get("SZL_PORT", "8787")))
