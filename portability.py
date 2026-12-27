"""FA4/TK portability carrier for szl-gov (estate truth layer).

What this module is
--------------------
A recorded-receipt chain (CHAIN_KIND "szl-gov/portability-chain/v1") over
RECORDED kernel receipt runs (RUN_SCHEMA "szl.gov.receipt-run/v1"). A run
executes an op sequence against the estate kernel (tools/receipt.py: the
GovernedAction/v1 predicate, the in-toto Statement v1 envelope and DSSE
sign/verify) and records whatever the kernel honestly produces. Every
verdict is parity-computed by replay, never asserted.

Honesty laws enforced here (mirrors the landed szl-data-core carrier):
  - missing evidence => INCOMPLETE, never PASS (kernel law, preserved);
  - a public VERIFIED claim with incomplete evidence demotes to UNKNOWN
    (kernel Zero-Bandaid Law, preserved);
  - signature proves integrity + origin, NOT truth of claims (kernel law);
  - every fail-closed verdict (SIGNATURE_INVALID, RUN_REFUSED ...) is
    recorded as exactly that: valid recorded evidence, never coerced;
  - runs are deterministic given (ops, key): replaying a record with its
    recorded key reproduces the report byte-exactly (Ed25519 signatures
    are deterministic);
  - the ONLY projection omissions are the kernel's wall-clock timestamp
    and uuid run_id from build_statement (VOLATILE_FIELDS, disclosed);
    everything else in the recorded report is kernel output verbatim;
  - the Ed25519 key used by a run is TEST-ONLY, generated in-run, and its
    private half is recorded inside the report so that replay parity is
    honest and reproducible. It authorizes nothing. It is not an estate
    signing key. Disclosed per the test-only-key precedent;
  - this module never signs anything itself: the chain signature line is
    UNSIGNED_HONEST and anything else fails closed;
  - PRODUCTION_ADMISSION is NOT_EVALUATED by this module;
  - Lambda = Conjecture 1, untouched;
  - no receipt authorizes trust, admission, or promotion. Readback is
    mandatory before any downstream claim.

Doctrine: fail closed. readback before any downstream claim.

Do NOT copy this pattern into a system that claims truth. It only proves
that a recorded run happened the way it was recorded, fail closed, and
that a file claiming otherwise will not verify (MEASURED != PASS).
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import pathlib
import shutil
import sys
import tempfile

__all__ = [
    "CHAIN_KIND",
    "RUN_SCHEMA",
    "GENESIS",
    "SYNTH_SPEC_FLAGS",
    "OPS",
    "VOLATILE_FIELDS",
    "ChainError",
    "canonical",
    "sha256_hex",
    "sha256_str",
    "normalize_relpath",
    "run_report",
    "make_record",
    "record_id",
    "replay_record",
    "build_chain",
    "verify_receipts",
    "synth",
    "build_synth_rundir",
    "probe_engines",
    "probe_machine",
]

# The kernel lives in tools/ (installed wheel name: szl_gov). Same import
# convention as the repo's own tests: path-insert the tools directory.
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent / "tools"))
import receipt as R  # noqa: E402  (kernel, deliberately after path insert)

CHAIN_KIND = "szl-gov/portability-chain/v1"
RUN_SCHEMA = "szl.gov.receipt-run/v1"
GENESIS = "0" * 64

OPS = (
    "governed_action",
    "sign_predicate",
    "verify_envelope",
    "statement_shape",
    "claim_check",
)

# The only kernel nondeterminism, omitted from every projection, disclosed.
VOLATILE_FIELDS = ("timestamp", "run_id")

_UNSIGNED_HONEST = "UNSIGNED_HONEST: this module never signs; anything else fails closed"

SYNTH_SPEC_FLAGS = ("clean_run", "refused_run", "empty_run", "mismatch_run", "multi_run")


class ChainError(Exception):
    """Fail-closed structural error with a stable code."""


def canonical(obj) -> bytes:
    """Deterministic JSON encoding: sorted keys, tight separators, no NaN."""
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False).encode("utf-8")


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_str(text: str) -> str:
    return sha256_hex(text.encode("utf-8"))


def _no_duplicate_keys(pairs):
    seen = set()
    for key, _ in pairs:
        if key in seen:
            raise ChainError("STRICT_LOAD:DUPLICATE_KEY:" + key)
        seen.add(key)
    return dict(pairs)


def _refuse_constant(value: str):
    raise ChainError("STRICT_LOAD:NON_FINITE:" + value)


def strict_loads(text: str):
    """JSON load refusing duplicate keys, NaN and Infinity. Fail-closed."""
    try:
        return json.loads(text, object_pairs_hook=_no_duplicate_keys, parse_constant=_refuse_constant)
    except ChainError:
        raise
    except (ValueError, TypeError) as exc:
        raise ChainError("STRICT_LOAD:MALFORMED:" + type(exc).__name__) from exc


def normalize_relpath(relpath) -> str:
    """Fail-closed relative path policy: posix, no drive, no traversal."""
    if not isinstance(relpath, str) or not relpath:
        raise ChainError("RELPATH_MALFORMED:empty")
    if "\\" in relpath:
        raise ChainError("RELPATH_MALFORMED:backslash")
    if relpath.startswith("/"):
        raise ChainError("RELPATH_MALFORMED:absolute")
    if ":" in relpath:
        raise ChainError("RELPATH_MALFORMED:drive")
    if "//" in relpath:
        raise ChainError("RELPATH_MALFORMED:double_slash")
    parts = [p for p in relpath.split("/") if p not in ("", ".")]
    if any(p == ".." for p in parts):
        raise ChainError("RELPATH_MALFORMED:traversal")
    if not parts:
        raise ChainError("RELPATH_MALFORMED:empty")
    return "/".join(parts)


# ---------------------------------------------------------------- op specs

# attr name -> (required, checker). Checkers raise ChainError on violation.
def _is_str(v):
    if not isinstance(v, str) or not v:
        raise ChainError("OP_ATTRS_MALFORMED:not_a_nonempty_string")


def _is_str_or_empty(v):
    if not isinstance(v, str):
        raise ChainError("OP_ATTRS_MALFORMED:not_a_string")


def _is_bool(v):
    if not isinstance(v, bool):
        raise ChainError("OP_ATTRS_MALFORMED:not_a_bool")


def _is_list(v):
    if not isinstance(v, list):
        raise ChainError("OP_ATTRS_MALFORMED:not_a_list")


def _is_dict(v):
    if not isinstance(v, dict):
        raise ChainError("OP_ATTRS_MALFORMED:not_a_dict")


_EVIDENCE_KEYS = ("kind", "ref", "sha256", "required")


def _check_evidence_item(item):
    if not isinstance(item, dict):
        raise ChainError("OP_ATTRS_MALFORMED:evidence_not_a_dict")
    unknown = set(item) - set(_EVIDENCE_KEYS)
    if unknown:
        raise ChainError("OP_ATTRS_UNKNOWN:" + sorted(unknown)[0])
    _is_str(item.get("kind"))
    _is_str_or_empty(item.get("ref", ""))
    if "sha256" in item and item["sha256"] is not None:
        _is_str_or_empty(item["sha256"])
        if item["sha256"]:
            if len(item["sha256"]) != 64 or any(c not in "0123456789abcdef" for c in item["sha256"]):
                raise ChainError("OP_ATTRS_MALFORMED:sha256_not_hex64")
    if "required" in item:
        _is_bool(item["required"])


_OP_SPECS = {
    "governed_action": (
        {"action": _is_str, "actor": _is_str, "scope": _is_str, "truth_state": _is_str},
        {"side_effect_class": _is_str, "limitations": _is_list, "context": _is_dict,
         "is_service_account": _is_bool, "evidence": _is_list},
    ),
    "sign_predicate": ({}, {}),
    "verify_envelope": ({}, {"tamper": _is_str}),
    "statement_shape": ({"source_revision": _is_str}, {"tool_version": _is_str}),
    "claim_check": ({}, {}),
}

_TAMPER_MODES = ("none", "payload", "sig", "swap_key")


def _validate_ops(ops, where: str) -> list:
    """Structural + per-op spec validation. Fail-closed, before any kernel call."""
    if not isinstance(ops, list):
        raise ChainError(where + ":OPS_MALFORMED:not_a_list")
    for entry in ops:
        if not (isinstance(entry, list) and len(entry) == 2):
            raise ChainError(where + ":OPS_ENTRY_MALFORMED")
        op, attrs = entry
        if not isinstance(op, str):
            raise ChainError(where + ":OPS_ENTRY_MALFORMED:op_not_a_string")
        if op not in _OP_SPECS:
            raise ChainError(where + ":OP_UNKNOWN:" + op)
        if not isinstance(attrs, dict):
            raise ChainError(where + ":OPS_ATTRS_MALFORMED:" + op)
        required, optional = _OP_SPECS[op]
        for key in required:
            if key not in attrs:
                raise ChainError(where + ":OP_ATTRS_MISSING:" + op + ":" + key)
        unknown = set(attrs) - set(required) - set(optional)
        if unknown:
            raise ChainError(where + ":OP_ATTRS_UNKNOWN:" + op + ":" + sorted(unknown)[0])
        for key, checker in {**required, **optional}.items():
            if key in attrs:
                try:
                    checker(attrs[key])
                except ChainError as exc:
                    raise ChainError(where + ":OP_ATTRS_MALFORMED:" + op + ":" + key + ":" + exc.args[0].split(":")[-1]) from None
        if op == "governed_action":
            if "evidence" in attrs:
                _is_list(attrs["evidence"])
                for item in attrs["evidence"]:
                    try:
                        _check_evidence_item(item)
                    except ChainError as exc:
                        raise ChainError(where + ":" + exc.args[0] + ":" + op + ":evidence") from None
        if op == "verify_envelope":
            tamper = attrs.get("tamper", "none")
            if tamper not in _TAMPER_MODES:
                raise ChainError(where + ":OP_TAMPER_MALFORMED:" + str(tamper))
    return ops


# ---------------------------------------------------------------- the run


def _apply_tamper(env: dict, mode: str, wrong_pem: str):
    """Return (envelope, public_pem_to_verify_with) for a tamper mode."""
    if mode == "none":
        return env, None
    if mode == "payload":
        body = base64.b64decode(env["payload"]) + b" "
        return {**env, "payload": base64.b64encode(body).decode()}, None
    if mode == "sig":
        sig = env["signatures"][0]["sig"]
        # Replace the first base64 char with one that is guaranteed to differ,
        # so the decoded signature bytes always change (a same-char swap would
        # be a no-op tamper 1/64 of the time on fresh keys; flaky and dishonest).
        new_first = "A" if sig[0] != "A" else "B"
        flipped = new_first + sig[1:]
        return {**env, "signatures": [{**env["signatures"][0], "sig": flipped}]}, None
    if mode == "swap_key":
        return env, wrong_pem
    raise ChainError("RUN:OP_TAMPER_MALFORMED:" + str(mode))


def run_report(ops, private_pem=None):
    """RUN the szl-gov kernel over an op sequence and return its report.

    The report is whatever the kernel honestly produces: a MEASURED run
    (per-op projections of kernel output) or a RUN_REFUSED refusal recorded
    verbatim (kernel error type + message + results measured before the
    refusal). Nothing is coerced, summarized, or upgraded.

    The Ed25519 key is TEST-ONLY: generated in-run when not supplied (or
    loaded from the recorded PEM when replaying) and recorded inside the
    report so replay parity is honest and byte-exact. It authorizes
    nothing and is not an estate signing key.
    """
    ops = _validate_ops(ops, "RUN")
    if private_pem is not None:
        if not isinstance(private_pem, str):
            raise ChainError("RUN:KEY_MALFORMED:not_a_string")
        sk = R.load_private(private_pem)
    else:
        sk, _pk = R.generate_keypair()
        private_pem = R.private_key_pem(sk)
    pk = sk.public_key()
    public_pem = R.public_key_pem(pk)
    keyid = R.key_id(pk)
    wrong_sk, wrong_pk = R.generate_keypair()
    wrong_pem = R.public_key_pem(wrong_pk)

    results = []
    refusal = None
    action_obj = None
    action_dict = None
    envelope = None

    try:
        for op, attrs in ops:
            if op == "governed_action":
                action_obj = R.GovernedAction(
                    action=attrs["action"],
                    actor=attrs["actor"],
                    scope=attrs["scope"],
                    truth_state=attrs["truth_state"],
                    side_effect_class=attrs.get("side_effect_class", "READ_ONLY"),
                    evidence=list(attrs.get("evidence", [])),
                    limitations=list(attrs.get("limitations", [])),
                    context=dict(attrs.get("context", {})),
                    is_service_account=attrs.get("is_service_account", False),
                )
                action_dict = action_obj.to_dict()
                result = dict(action_dict)
            elif op == "sign_predicate":
                if action_dict is None:
                    raise ChainError("RUN:OPS_SEQUENCE_MALFORMED:no_action")
                envelope = R.dsse_sign(action_dict, sk)
                sig_entry = envelope["signatures"][0]
                result = {
                    "payloadType": envelope["payloadType"],
                    "payload": envelope["payload"],
                    "keyid": sig_entry["keyid"],
                    "sig": sig_entry["sig"],
                    "payload_sha256": sha256_hex(base64.b64decode(envelope["payload"])),
                }
            elif op == "verify_envelope":
                if envelope is None:
                    raise ChainError("RUN:OPS_SEQUENCE_MALFORMED:no_envelope")
                tampered, pem_override = _apply_tamper(envelope, attrs.get("tamper", "none"), wrong_pem)
                verify_pk = R.load_public(pem_override) if pem_override is not None else pk
                try:
                    payload = R.dsse_verify(tampered, verify_pk)
                    result = {"verified": True, "payload_sha256": sha256_hex(canonical(payload))}
                except (ValueError, KeyError, TypeError, AttributeError) as exc:
                    # Kernel verdict, recorded verbatim: signature proves
                    # integrity, never truth. Invalid is a valid verdict.
                    result = {"verified": False, "reason": "SIGNATURE_INVALID", "kernel_error": type(exc).__name__}
            elif op == "statement_shape":
                if action_obj is None:
                    raise ChainError("RUN:OPS_SEQUENCE_MALFORMED:no_action")
                statement = R.build_statement(action_obj, attrs["source_revision"], attrs.get("tool_version", "0.1.0"))
                predicate = statement["predicate"]
                result = {
                    "_type": statement["_type"],
                    "subject_name": statement["subject"][0]["name"],
                    "subject_sha256": statement["subject"][0]["digest"]["sha256"],
                    "predicateType": statement["predicateType"],
                    "truth_state": predicate["truth_state"],
                    "completeness": predicate["completeness"],
                    "source_revision": predicate["source_revision"],
                    "tool": predicate["tool"],
                }
            else:  # claim_check
                if action_obj is None:
                    raise ChainError("RUN:OPS_SEQUENCE_MALFORMED:no_action")
                before = action_obj.truth_state
                action_obj.public_claim_check()
                result = {
                    "truth_state": action_obj.truth_state,
                    "completeness": action_obj.completeness,
                    "demoted_now": before == "VERIFIED" and action_obj.truth_state == "UNKNOWN",
                }
            results.append(result)
    except ChainError:
        raise
    except (ValueError, TypeError, KeyError) as exc:
        refusal = {"error": type(exc).__name__, "detail": str(exc)}

    stats = {
        "ops": len(ops),
        "results": len(results),
        "envelopes": sum(1 for r in results if isinstance(r, dict) and "sig" in r),
        "verified": sum(1 for r in results if isinstance(r, dict) and r.get("verified") is True),
        "invalid": sum(1 for r in results if isinstance(r, dict) and r.get("verified") is False),
    }
    report = {
        "schema": RUN_SCHEMA,
        "state": "RUN_REFUSED" if refusal is not None else "MEASURED",
        "results": results,
        "stats": stats,
        "key": {
            "keyid": keyid,
            "public_pem": public_pem,
            "private_pem": private_pem,
            "disclosure": "TEST_ONLY_EPHEMERAL_ED25519_RECORDED_FOR_REPLAY_PARITY: authorizes nothing",
        },
    }
    if refusal is not None:
        report["error"] = refusal["error"]
        report["detail"] = refusal["detail"]
    return report


# ---------------------------------------------------------------- records


def _validate_record_shape(record, where: str) -> dict:
    if not isinstance(record, dict):
        raise ChainError(where + ":RECORD_MALFORMED")
    for field in ("relpath", "ops", "recorded_report"):
        if field not in record:
            raise ChainError(where + ":RECORD_MISSING_FIELD:" + field)
    normalize_relpath(record["relpath"])
    _validate_ops(record["ops"], where)
    if not isinstance(record["recorded_report"], dict):
        raise ChainError(where + ":RECORD_REPORT_MALFORMED")
    return record


def make_record(relpath, ops):
    """Run the kernel and wrap the report in a record."""
    relpath = normalize_relpath(relpath)
    _validate_ops(ops, "MAKE")
    return {"relpath": relpath, "ops": ops, "recorded_report": run_report(ops)}


def record_hash_fields():
    return ("self_hash", "input_hash")


def record_id(record) -> str:
    """Deterministic id: sha256 over the canonical record without its hashes."""
    core = {k: v for k, v in record.items() if k not in record_hash_fields()}
    return sha256_hex(canonical(core))


def replay_record(record):
    """Re-run the recorded ops with the recorded key; return the replay report."""
    _validate_record_shape(record, "REPLAY")
    pem = record["recorded_report"].get("key", {}).get("private_pem")
    if not isinstance(pem, str) or not pem:
        raise ChainError("REPLAY:KEY_MISSING")
    return run_report(record["ops"], pem)


def build_chain(records, spec=None):
    """Hash-link records into a chain. genesis -> r0 -> r1 ... (fail-closed)."""
    if not isinstance(records, list) or not records:
        raise ChainError("BUILD:RECORDS_MALFORMED:not_a_nonempty_list")
    chain_records = []
    prev = GENESIS
    seen = set()
    for record in records:
        _validate_record_shape(record, "BUILD")
        relpath = normalize_relpath(record["relpath"])
        if relpath in seen:
            raise ChainError("BUILD:DUPLICATE_RELPATH:" + relpath)
        seen.add(relpath)
        entry = {"relpath": relpath, "ops": record["ops"], "recorded_report": record["recorded_report"]}
        if "signature" in record:
            entry["signature"] = record["signature"]
        entry["input_hash"] = prev
        entry["self_hash"] = record_id(entry)
        chain_records.append(entry)
        prev = entry["self_hash"]
    return {
        "chain_kind": CHAIN_KIND,
        "genesis": GENESIS,
        "signature": _UNSIGNED_HONEST,
        "spec_flags": sorted(set(spec or [])),
        "records": chain_records,
        "production_admission": "NOT_EVALUATED",
        "lambda": "Conjecture 1 untouched",
    }


def verify_receipts(chain) -> dict:
    """Fail-closed, probe-free verification: re-render, re-run, compare."""
    reasons = []
    checks = []
    if not isinstance(chain, dict):
        return {"decision": "REJECTED", "reasons": ["CHAIN_MALFORMED"], "checks": [], "verified_count": 0}
    if chain.get("chain_kind") != CHAIN_KIND:
        reasons.append("CHAIN_KIND_MISMATCH")
    if chain.get("genesis") != GENESIS:
        reasons.append("GENESIS_MISMATCH")
    if chain.get("signature") != _UNSIGNED_HONEST:
        reasons.append("SIGNATURE_NOT_UNSIGNED_HONEST")
    records = chain.get("records")
    if not isinstance(records, list) or not records:
        reasons.append("RECORDS_MALFORMED")
        records = []
    prev = GENESIS
    seen = set()
    verified = 0
    for record in records:
        where = "VERIFY"
        try:
            _validate_record_shape(record, where)
        except ChainError as exc:
            reasons.append(str(exc))
            checks.append({"relpath": None, "ok": False, "check": "shape", "detail": str(exc)})
            continue
        relpath = normalize_relpath(record["relpath"])
        signature = record.get("signature")
        if signature is not None and signature != _UNSIGNED_HONEST:
            reasons.append("SIGNATURE_NOT_UNSIGNED_HONEST:" + relpath)
            checks.append({"relpath": relpath, "ok": False, "check": "signature", "detail": "SIGNATURE_NOT_UNSIGNED_HONEST"})
            continue
        if relpath in seen:
            reasons.append("DUPLICATE_RELPATH:" + relpath)
            checks.append({"relpath": relpath, "ok": False, "check": "duplicate", "detail": "DUPLICATE_RELPATH"})
            continue
        seen.add(relpath)
        core = {k: v for k, v in record.items() if k not in record_hash_fields()}
        recomputed = sha256_hex(canonical(core))
        if recomputed != record.get("self_hash"):
            reasons.append("SELF_HASH_MISMATCH:" + relpath)
            checks.append({"relpath": relpath, "ok": False, "check": "self_hash", "detail": "SELF_HASH_MISMATCH"})
            continue
        if record.get("input_hash") != prev:
            if record.get("input_hash") is None:
                reasons.append("INPUT_ORPHAN:" + relpath)
            else:
                reasons.append("INPUT_HASH_MISMATCH:" + relpath)
            checks.append({"relpath": relpath, "ok": False, "check": "input_hash", "detail": "INPUT_MISMATCH"})
            continue
        replay = None
        try:
            replay = replay_record(record)
        except (ChainError, ValueError, TypeError) as exc:
            reasons.append("REPLAY_FAILED:" + relpath + ":" + type(exc).__name__)
            checks.append({"relpath": relpath, "ok": False, "check": "replay", "detail": "REPLAY_FAILED"})
            continue
        if canonical(replay) != canonical(record["recorded_report"]):
            reasons.append("PARITY_FAIL:" + relpath)
            checks.append({"relpath": relpath, "ok": False, "check": "parity", "detail": "PARITY_FAIL"})
            continue
        checks.append({"relpath": relpath, "ok": True, "check": "all", "detail": "MEASURED_REPLAYED_EXACT"})
        verified += 1
        prev = record["self_hash"]
    decision = "VERIFIED" if not reasons and verified == len(records) and records else "REJECTED"
    return {
        "decision": decision,
        "reasons": reasons,
        "checks": checks,
        "verified_count": verified,
        "chain_kind": CHAIN_KIND,
        "readback": "mandatory before any downstream claim",
    }


# ---------------------------------------------------------------- synth fixtures


def _demo_action_attrs(truth_state="VERIFIED", complete=True):
    evidence = [{"kind": "api_response", "ref": "out/journey.json", "sha256": "0" * 64, "required": True}]
    if not complete:
        evidence = [{"kind": "human_attestation", "ref": "", "required": True}]
    return {
        "action": "estate_route_probe",
        "actor": "stephenlutar2-hash",
        "scope": "a-11-oy.com/readyz",
        "truth_state": truth_state,
        "evidence": evidence,
        "limitations": ["probe observes one route, not the estate"],
    }


def synth(spec):
    """Deterministic offline fixtures. spec keys: SYNTH_SPEC_FLAGS."""
    if not isinstance(spec, dict):
        raise ChainError("SYNTH:SPEC_MALFORMED:not_a_dict")
    unknown = set(spec) - set(SYNTH_SPEC_FLAGS)
    if unknown:
        raise ChainError("SYNTH:SPEC_UNKNOWN:" + sorted(unknown)[0])
    for flag, value in spec.items():
        if not isinstance(value, bool):
            raise ChainError("SYNTH:SPEC_MALFORMED:" + flag + ":not_a_bool")
    selected = [flag for flag in SYNTH_SPEC_FLAGS if spec.get(flag)]

    records = []
    notes = []
    if "clean_run" in selected:
        ops = [
            ["governed_action", _demo_action_attrs()],
            ["sign_predicate", {}],
            ["verify_envelope", {"tamper": "none"}],
            ["statement_shape", {"source_revision": "4cc3429e9c8277b07798b0997b732a4dec2c3e84"}],
            ["claim_check", {}],
        ]
        records.append(make_record("runs/clean/run.json", ops))
        notes.append("clean_run: MEASURED, verified envelope, claim check")
    if "refused_run" in selected:
        ops = [["governed_action", {**_demo_action_attrs(), "truth_state": "BOGUS_STATE"}]]
        records.append(make_record("runs/refused/run.json", ops))
        notes.append("refused_run: kernel ValueError recorded verbatim as RUN_REFUSED")
    if "empty_run" in selected:
        records.append(make_record("runs/empty/run.json", []))
        notes.append("empty_run: MEASURED, zero results")
    if "mismatch_run" in selected:
        ops = [
            ["governed_action", _demo_action_attrs(truth_state="UNKNOWN")],
            ["sign_predicate", {}],
            ["verify_envelope", {"tamper": "sig"}],
        ]
        records.append(make_record("runs/mismatch/run.json", ops))
        notes.append("mismatch_run: SIGNATURE_INVALID is a valid recorded verdict")
    if "multi_run" in selected:
        ops = [["governed_action", _demo_action_attrs(truth_state="DEGRADED", complete=False)]]
        records.append(make_record("runs/multi/one.json", ops))
        ops = [["governed_action", _demo_action_attrs(truth_state="VERIFIED")], ["claim_check", {}]]
        records.append(make_record("runs/multi/two.json", ops))
        notes.append("multi_run: two records chained in one bundle")
    return records, notes


def build_synth_rundir(root, spec):
    """Write the synth records as JSON files under root/runs/."""
    root = pathlib.Path(root)
    records, notes = synth(spec)
    written = []
    for record in records:
        target = root / record["relpath"]
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(canonical(record))
        written.append(str(target))
    (root / "notes.json").write_bytes(canonical({"notes": notes}))
    return written, notes


# ---------------------------------------------------------------- probes


def probe_engines() -> dict:
    """c1-c10: honest, offline, descriptive probes. Never gates anything."""
    probes = []

    def measure(pid, fn):
        try:
            ok, detail = fn()
        except Exception as exc:  # noqa: BLE001 - probe must never crash the bundle
            ok, detail = False, "EXC:" + type(exc).__name__
        probes.append({"probe": pid, "ok": bool(ok), "detail": str(detail)})

    def _c1():
        ops = [["governed_action", _demo_action_attrs()], ["sign_predicate", {}], ["claim_check", {}]]
        pem = run_report(ops)["key"]["private_pem"]
        one = run_report(ops, pem)
        two = run_report(ops, pem)
        return canonical(one) == canonical(two), "run_determinism_with_recorded_key"

    def _c2():
        ops = [["governed_action", _demo_action_attrs()], ["sign_predicate", {}]]
        rep = run_report(ops)
        action = rep["results"][0]
        signed = rep["results"][1]
        return (
            base64.b64decode(signed["payload"]) == canonical(action)
            and signed["payload_sha256"] == sha256_hex(canonical(action))
        ), "payload_is_canonical_json_of_predicate"

    def _c3():
        rep = run_report([])
        return (
            rep["state"] == "MEASURED"
            and rep["results"] == []
            and rep["stats"] == {"ops": 0, "results": 0, "envelopes": 0, "verified": 0, "invalid": 0}
        ), "empty_run_measured_zero"

    def _c4():
        ops = [["governed_action", _demo_action_attrs()], ["sign_predicate", {}]]
        rep = run_report(ops)
        # Check the current and legacy identifiers independently of each other.
        pk = R.load_public(rep["key"]["public_pem"])
        spki = pk.public_bytes(
            R.serialization.Encoding.DER, R.serialization.PublicFormat.SubjectPublicKeyInfo
        )
        raw = pk.public_bytes(R.serialization.Encoding.Raw, R.serialization.PublicFormat.Raw)
        return (
            rep["key"]["keyid"] == sha256_hex(spki)[:16]
            and R.legacy_key_id(pk) == sha256_hex(raw)[:16]
        ), "keyid_idiom_kernel_exact"

    def _c5():
        tmp = tempfile.mkdtemp(prefix="szl-gov-c5-")
        try:
            spec = {"clean_run": True, "refused_run": False, "empty_run": False, "mismatch_run": False, "multi_run": False}
            records, _ = synth(spec)
            chain = build_chain(records, spec)
            verdict = verify_receipts(chain)
            ok_before = verdict["decision"] == "VERIFIED"
            chain["records"][0]["recorded_report"]["stats"]["ops"] = 99  # in-process tamper probe, disclosed
            verdict2 = verify_receipts(chain)
            return ok_before and verdict2["decision"] == "REJECTED", "tampered_chain_fails_closed"
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def _c6():
        ops = [["governed_action", _demo_action_attrs()], ["statement_shape", {"source_revision": "deadbeef" * 8}]]
        rep = run_report(ops)
        flat = canonical(rep).decode("utf-8")
        omitted = all(field not in rep["results"][1] for field in VOLATILE_FIELDS)
        return omitted and "timestamp" not in flat and "run_id" not in flat, "projection_omits_wall_clock"

    def _c7():
        refused = []
        for bad in (
            [["gelu", {}]],
            [["governed_action", "attrs-not-a-dict"]],
            [["governed_action", {"action": "a", "actor": "b", "scope": "s"}]],
            [["sign_predicate", {}]],
            [["verify_envelope", {"tamper": "bogus"}]],
            [["statement_shape", {"source_revision": "r", "extra": 1}]],
        ):
            try:
                run_report(bad)
            except ChainError:
                refused.append(len(refused))
        return len(refused) == 6, "spec_guards_fail_closed"

    def _c8():
        ops = [["governed_action", _demo_action_attrs()], ["sign_predicate", {}]]
        one = run_report(ops)
        two = run_report(ops)
        payload_equal = one["results"][1]["payload_sha256"] == two["results"][1]["payload_sha256"]
        keys_differ = one["key"]["keyid"] != two["key"]["keyid"]
        return payload_equal and keys_differ, "fresh_keys_independent_payload_stable"

    def _c9():
        doc = __doc__ or ""
        return "fail closed" in doc and "readback" in doc, "doctrine_header_honesty"

    def _c10():
        surface = ("generate_keypair", "dsse_sign", "dsse_verify", "build_statement", "GovernedAction")
        complete = all(callable(getattr(R, name, None)) for name in surface)
        rep = run_report(
            [["governed_action", _demo_action_attrs()], ["sign_predicate", {}], ["verify_envelope", {"tamper": "none"}]]
        )
        return (
            complete
            and rep["state"] == "MEASURED"
            and rep["results"][2]["verified"] is True
            and rep["key"]["keyid"] == rep["results"][1]["keyid"]
        ), "kernel_surface_complete"

    measure("c1_run_determinism", _c1)
    measure("c2_payload_canonical", _c2)
    measure("c3_empty_run_measured_zero", _c3)
    measure("c4_keyid_idiom", _c4)
    measure("c5_tampered_chain_fails_closed", _c5)
    measure("c6_projection_omits_wall_clock", _c6)
    measure("c7_spec_guards_fail_closed", _c7)
    measure("c8_fresh_keys_independent", _c8)
    measure("c9_doctrine_header_honesty", _c9)
    measure("c10_kernel_surface_complete", _c10)

    return {
        "probes": probes,
        "n_total": len(probes),
        "n_ok": sum(1 for p in probes if p["ok"]),
        "all_ok": all(p["ok"] for p in probes),
    }


def probe_machine() -> dict:
    """Descriptive environment probe. Never gates, never signs."""
    return {
        "cpu": os.cpu_count() if os.cpu_count() else "UNAVAILABLE",
        "ram": "UNAVAILABLE",
        "disclosure": "descriptive only; never gates any verdict",
    }


if __name__ == "__main__":
    print(probe_machine())
