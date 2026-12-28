#!/usr/bin/env python3
"""test_receipt.py — contract tests for the receipt stack.

Runs under plain python3 (no pytest required) OR pytest. Every test maps to an
attack or invariant from the 10-round thread. A PASS here is proof, not prose.

  python3 tools/test_receipt.py        # standalone
  pytest   tools/test_receipt.py       # if pytest available
"""
from __future__ import annotations

import base64
import json
import pathlib
import sys

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec

sys.path.insert(0, str(pathlib.Path(__file__).parent))
if __package__:  # installed wheel: sibling modules live inside the szl_gov package
    from . import receipt as R
else:
    import receipt as R

PASS, FAIL = 0, 1
_results = []


def check(name, fn):
    global PASS
    try:
        fn()
        _results.append((PASS, name))
    except Exception as e:
        _results.append((FAIL, f"{name}: {type(e).__name__} {e}"))


# ---------------------------------------------------------------- helpers

def _action(**kw):
    base = dict(action="t", actor="qa@szl.dev", scope="test",
                truth_state="VERIFIED",
                evidence=[R.EvidenceItem(kind="api_response", ref="x", required=True)])
    base.update(kw)
    return R.GovernedAction(**base)


def _signed(action=None):
    sk, pk = R.generate_keypair()
    a = action or _action()
    stmt = R.build_statement(a, source_rev="test")
    return R.sign_statement(stmt, sk), pk, a


# ---------------------------------------------------------------- tests

def t_sign_verify_roundtrip():
    env, pk, a = _signed()
    out = R.dsse_verify(env, pk)
    assert out["predicateType"] == R.PREDICATE_TYPE

def t_tamper_byte_flip_rejected():
    env, pk, a = _signed()
    body = bytearray(base64.b64decode(env["payload"]))
    body[10] ^= 0x01
    env["payload"] = base64.b64encode(bytes(body)).decode()
    try:
        R.dsse_verify(env, pk)
        raise AssertionError("tampered payload was accepted")
    except ValueError:
        pass

def t_wrong_key_rejected():
    env, pk, a = _signed()
    _, pk2 = R.generate_keypair()
    try:
        R.dsse_verify(env, pk2)
        raise AssertionError("wrong key verified")
    except ValueError:
        pass

def t_wrong_payload_type_rejected():
    # signature-confusion attack: re-present the body under a different payloadType
    env, pk, a = _signed()
    env2 = dict(env, payloadType="text/plain")
    try:
        R.dsse_verify(env2, pk)
        raise AssertionError("payload-type confusion accepted")
    except ValueError:
        pass

def t_missing_evidence_is_INCOMPLETE_not_PASS():
    a = _action(evidence=[R.EvidenceItem(kind="human_attestation", ref="", required=True)])
    assert a.completeness == "INCOMPLETE"

def t_empty_evidence_is_INCOMPLETE():
    a = _action(evidence=[])
    assert a.completeness == "INCOMPLETE"

def t_public_claim_without_evidence_demotes_to_UNKNOWN():
    a = _action(truth_state="VERIFIED",
                evidence=[R.EvidenceItem(kind="human_attestation", ref="", required=True)])
    a.public_claim_check()
    assert a.truth_state == "UNKNOWN", f"demotion failed, got {a.truth_state}"

def t_service_account_structurally_forbidden():
    try:
        _action(is_service_account=True)
        raise AssertionError("is_service_account=True did not raise")
    except ValueError:
        pass

def t_service_account_claim_cannot_enter_a_signed_receipt():
    # The Art.12 attack: present a machine action as a human one. Enforced:
    # the schema refuses is_service_account=True, and a signed receipt cannot
    # be edited afterwards to claim it or a different actor.
    # NOT enforced (open gap): the predicate records no auth method, so an
    # API-key actor presenting a human-looking identity is not detected here.
    # (This test used to assert a tautology on keys nothing sets.)
    import dataclasses
    names = {f.name for f in dataclasses.fields(R.GovernedAction)}
    claimed = {k: v for k, v in _action().to_dict().items() if k in names}
    claimed["is_service_account"] = True
    try:
        R.GovernedAction(**claimed)
        raise AssertionError("predicate claiming is_service_account=True was accepted")
    except ValueError:
        pass
    env, pk, _ = _signed()
    statement = json.loads(base64.b64decode(env["payload"]))
    for name, value in (("is_service_account", True), ("actor", "svc-deploy@internal")):
        forged = json.loads(json.dumps(statement))
        forged["predicate"][name] = value
        body = json.dumps(forged, sort_keys=True, separators=(",", ":")).encode()
        try:
            R.dsse_verify(dict(env, payload=base64.b64encode(body).decode()), pk)
            raise AssertionError(f"receipt edited to claim {name}={value!r} still verified")
        except ValueError:
            pass

def t_invalid_truth_state_rejected():
    try:
        _action(truth_state="PASS")
        raise AssertionError("non-canon truth state accepted")
    except ValueError:
        pass

def t_invalid_side_effect_rejected():
    try:
        _action(side_effect_class="Y O L O")
        raise AssertionError("non-canon side effect accepted")
    except ValueError:
        pass

def t_none_renders_UNKNOWN():
    sys.path.insert(0, str(pathlib.Path(__file__).parent))
    import yamlite
    assert yamlite.scalar(None) == "UNKNOWN"
    assert "value: UNKNOWN" in yamlite.dump({"value": None})

def t_optional_evidence_absent_keeps_COMPLETE():
    a = _action(evidence=[R.EvidenceItem(kind="api_response", ref="x", required=True),
                          R.EvidenceItem(kind="screenshot", ref="", required=False)])
    assert a.completeness == "COMPLETE"

def t_receipt_file_verifies_offline():
    root = pathlib.Path(__file__).resolve().parent.parent
    env = json.loads((root / "receipts" / "audit-receipt-2026-08-30.dsse.json").read_text())
    pk = R.load_public((root / "keys" / "szl-audit-ed25519.pub.pem").read_text())
    out = R.dsse_verify(env, pk)
    assert out["predicate"]["action"] == "full_estate_audit"
    assert out["predicate"]["completeness"] == "INCOMPLETE"  # honest non-PASS

def t_self_audit_receipt_is_DEGRADED_not_VERIFIED():
    root = pathlib.Path(__file__).resolve().parent.parent
    env = json.loads((root / "receipts" / "audit-receipt-2026-08-30.dsse.json").read_text())
    pk = R.load_public((root / "keys" / "szl-audit-ed25519.pub.pem").read_text())
    pred = R.dsse_verify(env, pk)["predicate"]
    assert pred["truth_state"] == "DEGRADED"
    assert len(pred["limitations"]) >= 4


# ---- co-signatures and key/alg binding. Keys below are throwaway, made per test.

def _ec_signed(curve, body_env):
    """(signature entry labelled P-256, public key) over body_env, by a fresh key on `curve`."""
    sk = ec.generate_private_key(curve)
    sig = sk.sign(_pae_of(body_env), ec.ECDSA(hashes.SHA256()))
    return {"keyid": R.key_id(sk.public_key()), "alg": "ecdsa-p256-sha256",
            "sig": base64.b64encode(sig).decode()}, sk.public_key()

def _pae_of(env):
    return R._pae(env["payloadType"].encode(), base64.b64decode(env["payload"]))

def _cosigned():
    """One statement signed by two Ed25519 keys, plus both public keys."""
    (sk1, pk1), (sk2, pk2) = R.generate_keypair(), R.generate_keypair()
    stmt = R.build_statement(_action(), source_rev="test")
    env = R.sign_statement(stmt, sk1)
    env["signatures"] += R.sign_statement(stmt, sk2)["signatures"]
    return env, pk1, pk2

def _refused(env, pk, reason=""):
    try:
        R.dsse_verify(env, pk)
    except (ValueError, KeyError, TypeError, AttributeError) as e:  # what every caller handles
        assert reason in str(e), f"expected {reason!r}, got {e!r}"
        return
    raise AssertionError("envelope was accepted")

def _with(env, *sigs):
    return dict(env, signatures=list(sigs))

def _broken(sig, **kw):
    raw = bytearray(base64.b64decode(sig["sig"]))
    raw[0] ^= 0x01
    return dict(sig, sig=base64.b64encode(bytes(raw)).decode(), **kw)

def _unlabelled(sig):
    return {k: v for k, v in sig.items() if k != "keyid"}

def t_cosigned_receipt_verifies_with_either_key():
    env, pk1, pk2 = _cosigned()
    for order in (env["signatures"], env["signatures"][::-1]):
        for pk in (pk1, pk2):
            assert R.dsse_verify(_with(env, *order), pk)["predicateType"] == R.PREDICATE_TYPE
            by_key = {s["keyid"]: s["result"] for s in R.LAST_VERIFICATION["signatures"]}
            own_result = by_key.pop(R.key_id(pk))
            assert own_result == "VALID"
            assert list(by_key.values()) == ["SKIPPED_KEYID_MISMATCH"]  # reported, never counted

def t_cosigned_receipt_refused_for_a_third_key():
    env, _, _ = _cosigned()
    _refused(env, R.generate_keypair()[1], "REFUSED_KEYID_MISMATCH")

def t_signature_claiming_the_supplied_key_must_verify():
    env, pk1, _ = _cosigned()
    own, other = env["signatures"]
    _refused(_with(env, _broken(own), other), pk1, "signature_invalid")
    _refused(_with(env, own, _broken(own)), pk1, "signature_invalid")
    _refused(_with(env, own, dict(other, keyid=own["keyid"])), pk1, "signature_invalid")
    legacy = dict(_broken(own), keyid=R.legacy_key_id(pk1))
    _refused(_with(env, own, legacy), pk1, "signature_invalid")

def t_unlabelled_failing_signature_still_refuses():
    # Without a keyid it cannot be attributed to another signer, so it fails closed.
    env, pk1, _ = _cosigned()
    own, other = env["signatures"]
    _refused(_with(env, own, _unlabelled(other)), pk1, "signature_invalid")
    _refused(_with(env, own, dict(other, keyid="")), pk1, "signature_invalid")
    _refused(_with(env, own, dict(other, keyid=5)), pk1, "signature_refused")

def t_empty_keyid_means_no_keyid():
    # DSSE keyid is an optional hint; common Go signers write it as "".
    env, pk, _ = _signed()
    sig = env["signatures"][0]
    R.dsse_verify(_with(env, _unlabelled(sig)), pk)
    R.dsse_verify(_with(env, dict(sig, keyid="")), pk)

def t_mislabelled_signature_alone_is_refused():
    env, pk, _ = _signed()
    _refused(_with(env, dict(env["signatures"][0], keyid="0" * 16)), pk, "REFUSED_KEYID_MISMATCH")

def t_unknown_alg_refused_unless_it_names_another_key():
    env, pk, _ = _signed()
    own = env["signatures"][0]
    _refused(_with(env, dict(own, alg="rsa")), pk, "REFUSED_UNKNOWN_ALG")
    _refused(_with(env, own, dict(own, alg="rsa")), pk, "REFUSED_UNKNOWN_ALG")
    _refused(_with(env, own, _unlabelled(dict(own, alg="rsa"))), pk, "REFUSED_UNKNOWN_ALG")
    R.dsse_verify(_with(env, own, dict(own, alg="rsa", keyid="0" * 16)), pk)

def t_p256_signature_verifies():
    env, _, _ = _signed()
    sig, pk = _ec_signed(ec.SECP256R1(), env)
    assert R.dsse_verify(_with(env, sig), pk)["predicateType"] == R.PREDICATE_TYPE
    _refused(_with(env, _broken(sig)), pk, "signature_invalid")

def t_other_curves_refused_under_the_p256_label():
    env, _, _ = _signed()
    for curve in (ec.SECP384R1(), ec.SECP521R1(), ec.SECP256K1()):
        sig, pk = _ec_signed(curve, env)
        _refused(_with(env, sig), pk, "REFUSED_KEY_ALG_MISMATCH")
        _refused(_with(env, _unlabelled(sig)), pk, "nothing verified")

def t_mixed_family_cosignature_verifies_with_either_key():
    env, pk, _ = _signed()
    sig, ec_pk = _ec_signed(ec.SECP256R1(), env)
    env["signatures"].append(sig)
    for key in (pk, ec_pk):
        R.dsse_verify(env, key)
        assert sorted(s["result"] for s in R.LAST_VERIFICATION["signatures"]) == ["SKIPPED_NO_KEY", "VALID"]

def t_supplied_keyid_with_the_other_family_alg_refused():
    env, pk, _ = _signed()
    own = env["signatures"][0]
    _refused(_with(env, own, dict(own, alg="ecdsa-p256-sha256")), pk, "REFUSED_KEY_ALG_MISMATCH")

def t_legacy_signature_without_alg():
    env, pk, _ = _signed()
    sig = {"keyid": R.legacy_key_id(pk), "sig": env["signatures"][0]["sig"]}
    R.dsse_verify(_with(env, sig), pk)
    assert R.LAST_VERIFICATION["legacy_mode"] is True
    ec_sig, ec_pk = _ec_signed(ec.SECP256R1(), env)
    del ec_sig["alg"]                                      # no alg means ed25519, never P-256
    _refused(_with(env, ec_sig), ec_pk)
    # another signer's legacy entry does not make this verification a legacy one
    R.dsse_verify(_with(env, env["signatures"][0], dict(sig, keyid="0" * 16)), pk)
    assert R.LAST_VERIFICATION["legacy_mode"] is False

def t_duplicate_signature_counts_one_key():
    env, pk, _ = _signed()
    own = env["signatures"][0]
    R.dsse_verify(_with(env, own, own, dict(own, keyid=R.legacy_key_id(pk))), pk)
    assert R.LAST_VERIFICATION["verified_count"] == 1

def t_missing_or_malformed_signatures_refused_without_stale_result():
    good, pk, _ = _signed()
    bare = {k: v for k, v in good.items() if k != "signatures"}
    for env in (bare, *(dict(bare, signatures=s) for s in ([], None, 5, "sig", {"keyid": "x"}, [None], ["x"], [{}]))):
        R.dsse_verify(good, pk)
        _refused(env, pk)
        assert not R.LAST_VERIFICATION.get("verified_count"), f"stale success after {env.get('signatures')!r}"


ALL = [v for k, v in sorted(globals().items()) if k.startswith("t_")]


def main():
    for fn in ALL:
        check(fn.__name__, fn)
    fails = [r for r in _results if r[0] == FAIL]
    for ok, name in _results:
        print(("PASS" if ok == PASS else "FAIL"), name)
    print(f"\n{len(_results) - len(fails)}/{len(_results)} contract tests passing")
    return 0 if not fails else 1


# pytest shim: expose as test_ functions
for _fn in ALL:
    globals()["test_" + _fn.__name__[2:]] = _fn

if __name__ == "__main__":
    raise SystemExit(main())
