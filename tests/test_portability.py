"""FA4/TK portability tests for szl-gov (dual-mode: pytest and python -B).

Same doctrine as the landed szl-data-core carrier suite: every fail-closed
verdict is asserted as exactly that (a verdict, not an error to hide), every
determinism claim is measured, and nothing here upgrades a MEASURED run
into a PASS. Kernel import follows the repo's own tests convention.
"""
import base64
import contextlib
import hashlib
import json
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import portability as P  # noqa: E402


# ---------------------------------------------------------------- helpers


class _Caught:
    def __init__(self):
        self.value = ""

    def __str__(self):
        return self.value


@contextlib.contextmanager
def _raises(exc_type):
    holder = _Caught()
    try:
        yield holder
        raise AssertionError("expected " + exc_type.__name__ + " not raised")
    except exc_type as exc:
        holder.value = str(exc)


def _demo_action(truth_state="VERIFIED", complete=True):
    return {
        "action": "estate_route_probe",
        "actor": "stephenlutar2-hash",
        "scope": "a-11-oy.com/readyz",
        "truth_state": truth_state,
        "evidence": [
            {"kind": "api_response", "ref": "out/journey.json", "sha256": "0" * 64, "required": True}
            if complete
            else {"kind": "human_attestation", "ref": "", "required": True}
        ],
        "limitations": ["probe observes one route, not the estate"],
    }


def _demo_ops(truth_state="VERIFIED", complete=True):
    return [
        ["governed_action", _demo_action(truth_state, complete)],
        ["sign_predicate", {}],
        ["verify_envelope", {"tamper": "none"}],
        ["statement_shape", {"source_revision": "4cc3429e9c8277b07798b0997b732a4dec2c3e84"}],
        ["claim_check", {}],
    ]


def _one_run():
    return P.run_report(_demo_ops())


# ---------------------------------------------------------------- header / doctrine


def test_chain_kind():
    assert P.CHAIN_KIND == "szl-gov/portability-chain/v1"


def test_run_schema():
    assert P.RUN_SCHEMA == "szl.gov.receipt-run/v1"


def test_genesis_is_hex64_zero():
    assert P.GENESIS == "0" * 64
    assert len(P.GENESIS) == 64


def test_volatile_fields_disclosed():
    assert P.VOLATILE_FIELDS == ("timestamp", "run_id")


def test_unsigned_honest_line():
    chain = P.build_chain([P.make_record("runs/x/run.json", _demo_ops())], {})
    assert chain["signature"].startswith("UNSIGNED_HONEST")


def test_production_admission_not_evaluated():
    chain = P.build_chain([P.make_record("runs/x/run.json", _demo_ops())], {})
    assert chain["production_admission"] == "NOT_EVALUATED"


def test_lambda_conjecture_untouched():
    chain = P.build_chain([P.make_record("runs/x/run.json", _demo_ops())], {})
    assert chain["lambda"] == "Conjecture 1 untouched"


def test_ops_surface():
    assert P.OPS == (
        "governed_action", "sign_predicate", "verify_envelope", "statement_shape", "claim_check",
    )


# ---------------------------------------------------------------- canonical / strict load


def test_canonical_sorted_tight():
    assert P.canonical({"b": 1, "a": 2}) == b'{"a":2,"b":1}'


def test_canonical_refuses_nan():
    with _raises(ValueError):
        P.canonical({"a": float("nan")})


def test_sha256_str():
    assert P.sha256_str("") == hashlib.sha256(b"").hexdigest()


def test_strict_load_valid():
    assert P.strict_loads('{"a": 1}') == {"a": 1}


def test_strict_load_garbage():
    with _raises(P.ChainError) as caught:
        P.strict_loads("not json at all")
    assert "STRICT_LOAD:MALFORMED" in str(caught)


def test_strict_load_duplicate_key():
    with _raises(P.ChainError) as caught:
        P.strict_loads('{"a": 1, "a": 2}')
    assert "DUPLICATE_KEY" in str(caught)


def test_strict_load_nan_refused():
    with _raises(P.ChainError) as caught:
        P.strict_loads('{"a": NaN}')
    assert "NON_FINITE" in str(caught)


def test_strict_load_infinity_refused():
    with _raises(P.ChainError) as caught:
        P.strict_loads('{"a": Infinity}')
    assert "NON_FINITE" in str(caught)


# ---------------------------------------------------------------- relpath policy


def test_relpath_normalized():
    assert P.normalize_relpath("./runs/x/run.json") == "runs/x/run.json"


def test_relpath_empty_refused():
    with _raises(P.ChainError) as caught:
        P.normalize_relpath("")
    assert "RELPATH_MALFORMED:empty" in str(caught)


def test_relpath_absolute_refused():
    with _raises(P.ChainError) as caught:
        P.normalize_relpath("/etc/passwd")
    assert "absolute" in str(caught)


def test_relpath_backslash_refused():
    with _raises(P.ChainError) as caught:
        P.normalize_relpath("runs\\x")
    assert "backslash" in str(caught)


def test_relpath_drive_refused():
    with _raises(P.ChainError) as caught:
        P.normalize_relpath("C:/x")
    assert "drive" in str(caught)


def test_relpath_traversal_refused():
    with _raises(P.ChainError) as caught:
        P.normalize_relpath("runs/../x")
    assert "traversal" in str(caught)


def test_relpath_double_slash_refused():
    with _raises(P.ChainError) as caught:
        P.normalize_relpath("runs//x")
    assert "double_slash" in str(caught)


# ---------------------------------------------------------------- op spec guards (fail closed before any kernel call)


def test_unknown_op_fails_closed():
    with _raises(P.ChainError) as caught:
        P.run_report([["gelu", {}]])
    assert "OP_UNKNOWN:gelu" in str(caught)


def test_ops_not_a_list_fails_closed():
    with _raises(P.ChainError) as caught:
        P.run_report("not-a-list")
    assert "OPS_MALFORMED" in str(caught)


def test_ops_entry_malformed():
    with _raises(P.ChainError) as caught:
        P.run_report([["governed_action"]])
    assert "OPS_ENTRY_MALFORMED" in str(caught)


def test_ops_attrs_not_dict_fails_closed():
    with _raises(P.ChainError) as caught:
        P.run_report([["governed_action", "attrs-not-a-dict"]])
    assert "OPS_ATTRS_MALFORMED" in str(caught)


def test_op_attrs_missing():
    with _raises(P.ChainError) as caught:
        P.run_report([["governed_action", {"action": "a", "actor": "b", "scope": "s"}]])
    assert "OP_ATTRS_MISSING:governed_action:truth_state" in str(caught)


def test_op_attrs_unknown():
    with _raises(P.ChainError) as caught:
        P.run_report([["statement_shape", {"source_revision": "r", "extra": 1}]])
    assert "OP_ATTRS_UNKNOWN:statement_shape:extra" in str(caught)


def test_op_attrs_malformed_types():
    with _raises(P.ChainError) as caught:
        P.run_report([["governed_action", {"action": 5, "actor": "b", "scope": "s", "truth_state": "VERIFIED"}]])
    assert "OP_ATTRS_MALFORMED:governed_action:action" in str(caught)


def test_evidence_not_a_list_refused():
    with _raises(P.ChainError) as caught:
        P.run_report([["governed_action", {**_demo_action(), "evidence": "nope"}]])
    assert "OP_ATTRS_MALFORMED:governed_action:evidence" in str(caught)


def test_evidence_item_unknown_key_refused():
    bad = {**_demo_action(), "evidence": [{"kind": "k", "ref": "r", "bogus": 1}]}
    with _raises(P.ChainError) as caught:
        P.run_report([["governed_action", bad]])
    assert "OP_ATTRS_UNKNOWN" in str(caught)


def test_evidence_sha256_not_hex64_refused():
    bad = {**_demo_action(), "evidence": [{"kind": "k", "ref": "r", "sha256": "zz"}]}
    with _raises(P.ChainError) as caught:
        P.run_report([["governed_action", bad]])
    assert "sha256_not_hex64" in str(caught)
    assert "governed_action:evidence" in str(caught)


def test_tamper_mode_malformed_refused():
    with _raises(P.ChainError) as caught:
        P.run_report([["governed_action", _demo_action()], ["sign_predicate", {}], ["verify_envelope", {"tamper": "bogus"}]])
    assert "OP_TAMPER_MALFORMED:bogus" in str(caught)


def test_key_malformed_refused():
    with _raises(P.ChainError) as caught:
        P.run_report([["claim_check", {}]], private_pem=123)
    assert "KEY_MALFORMED" in str(caught)


# ---------------------------------------------------------------- sequence guards


def test_sign_without_action_fails_closed():
    with _raises(P.ChainError) as caught:
        P.run_report([["sign_predicate", {}]])
    assert "OPS_SEQUENCE_MALFORMED:no_action" in str(caught)


def test_verify_without_envelope_fails_closed():
    with _raises(P.ChainError) as caught:
        P.run_report([["governed_action", _demo_action()], ["verify_envelope", {"tamper": "none"}]])
    assert "OPS_SEQUENCE_MALFORMED:no_envelope" in str(caught)


def test_statement_without_action_fails_closed():
    with _raises(P.ChainError) as caught:
        P.run_report([["statement_shape", {"source_revision": "r"}]])
    assert "OPS_SEQUENCE_MALFORMED:no_action" in str(caught)


def test_claim_check_without_action_fails_closed():
    with _raises(P.ChainError) as caught:
        P.run_report([["claim_check", {}]])
    assert "OPS_SEQUENCE_MALFORMED:no_action" in str(caught)


# ---------------------------------------------------------------- governed_action semantics


def test_action_measured_shape():
    rep = P.run_report([["governed_action", _demo_action()]])
    result = rep["results"][0]
    assert rep["state"] == "MEASURED"
    assert result["completeness"] == "COMPLETE"
    assert result["truth_state"] == "VERIFIED"
    assert result["_schema"] == "https://szl.dev/GovernedAction/v1"


def test_action_incomplete_evidence():
    rep = P.run_report([["governed_action", _demo_action(complete=False)]])
    assert rep["results"][0]["completeness"] == "INCOMPLETE"


def test_verified_incomplete_demotes_unknown():
    rep = P.run_report([["governed_action", _demo_action(truth_state="VERIFIED", complete=False)]])
    result = rep["results"][0]
    assert result["completeness"] == "INCOMPLETE"
    assert result["truth_state"] == "UNKNOWN"  # kernel Zero-Bandaid Law, preserved verbatim


def test_unknown_state_stays_unknown():
    rep = P.run_report([["governed_action", _demo_action(truth_state="UNKNOWN")]])
    assert rep["results"][0]["truth_state"] == "UNKNOWN"


def test_unknown_truth_state_refused_honestly():
    rep = P.run_report([["governed_action", _demo_action(truth_state="BOGUS_STATE")]])
    assert rep["state"] == "RUN_REFUSED"
    assert rep["error"] == "ValueError"
    assert "unknown truth_state" in rep["detail"]
    assert rep["results"] == []


def test_bad_side_effect_class_refused():
    bad = {**_demo_action(), "side_effect_class": "REWRITES_HISTORY"}
    rep = P.run_report([["governed_action", bad]])
    assert rep["state"] == "RUN_REFUSED"
    assert rep["error"] == "ValueError"


def test_service_account_true_refused():
    bad = {**_demo_action(), "is_service_account": True}
    rep = P.run_report([["governed_action", bad]])
    assert rep["state"] == "RUN_REFUSED"
    assert "structurally forbidden" in rep["detail"]


def test_service_account_structurally_false():
    rep = P.run_report([["governed_action", _demo_action()]])
    assert rep["results"][0]["is_service_account"] is False


def test_limitations_context_roundtrip():
    attrs = {**_demo_action(), "context": {"ntp_synced": True}, "limitations": ["one", "two"]}
    rep = P.run_report([["governed_action", attrs]])
    result = rep["results"][0]
    assert result["context"] == {"ntp_synced": True}
    assert result["limitations"] == ["one", "two"]


def test_evidence_sha256_roundtrip():
    rep = P.run_report([["governed_action", _demo_action()]])
    assert rep["results"][0]["evidence"][0]["sha256"] == "0" * 64


def test_degraded_state_recorded():
    rep = P.run_report([["governed_action", _demo_action(truth_state="DEGRADED", complete=False)]])
    assert rep["results"][0]["truth_state"] == "DEGRADED"


def test_refused_run_keeps_earlier_results():
    ops = [["governed_action", _demo_action()], ["sign_predicate", {}],
           ["governed_action", _demo_action(truth_state="NOPE")]]
    rep = P.run_report(ops)
    assert rep["state"] == "RUN_REFUSED"
    assert len(rep["results"]) == 2
    assert rep["stats"]["results"] == 2


# ---------------------------------------------------------------- sign / verify


def test_sign_envelope_shape():
    rep = P.run_report([["governed_action", _demo_action()], ["sign_predicate", {}]])
    signed = rep["results"][1]
    assert signed["payloadType"] == "application/vnd.in-toto+json"
    assert signed["keyid"] == rep["key"]["keyid"]
    assert len(signed["sig"]) > 0


def test_sign_payload_is_canonical_action():
    rep = P.run_report([["governed_action", _demo_action()], ["sign_predicate", {}]])
    action, signed = rep["results"][0], rep["results"][1]
    assert base64.b64decode(signed["payload"]) == P.canonical(action)
    assert signed["payload_sha256"] == P.sha256_hex(P.canonical(action))


def test_verify_none_verified_true():
    rep = P.run_report(_demo_ops()[:3])
    assert rep["results"][2] == {"verified": True, "payload_sha256": P.sha256_hex(P.canonical(rep["results"][0]))}


def test_verify_payload_tamper_invalid():
    rep = P.run_report([["governed_action", _demo_action()], ["sign_predicate", {}],
                        ["verify_envelope", {"tamper": "payload"}]])
    assert rep["results"][2]["verified"] is False
    assert rep["results"][2]["reason"] == "SIGNATURE_INVALID"


def test_verify_sig_tamper_invalid():
    rep = P.run_report([["governed_action", _demo_action()], ["sign_predicate", {}],
                        ["verify_envelope", {"tamper": "sig"}]])
    assert rep["results"][2]["verified"] is False


def test_verify_swap_key_invalid():
    rep = P.run_report([["governed_action", _demo_action()], ["sign_predicate", {}],
                        ["verify_envelope", {"tamper": "swap_key"}]])
    assert rep["results"][2]["verified"] is False
    assert rep["results"][2]["reason"] == "SIGNATURE_INVALID"


def test_verify_uses_last_envelope():
    ops = [
        ["governed_action", _demo_action()],
        ["sign_predicate", {}],
        ["governed_action", _demo_action(truth_state="DEGRADED", complete=False)],
        ["sign_predicate", {}],
        ["verify_envelope", {"tamper": "none"}],
    ]
    rep = P.run_report(ops)
    assert rep["results"][4]["payload_sha256"] == P.sha256_hex(P.canonical(rep["results"][2]))


def test_invalid_is_valid_evidence():
    rep = P.run_report([["governed_action", _demo_action()], ["sign_predicate", {}],
                        ["verify_envelope", {"tamper": "sig"}]])
    assert rep["state"] == "MEASURED"  # an invalid signature is a recorded verdict, not a refusal
    assert rep["stats"]["invalid"] == 1


# ---------------------------------------------------------------- statement_shape


def test_statement_shape_fields():
    rep = P.run_report([["governed_action", _demo_action()],
                        ["statement_shape", {"source_revision": "abc123"}]])
    result = rep["results"][1]
    assert result["_type"] == "https://in-toto.io/Statement/v1"
    assert result["predicateType"] == "https://szl.dev/GovernedAction/v1"
    assert result["subject_name"] == "szl-audit/a-11-oy.com/readyz"
    assert result["source_revision"] == "abc123"
    assert result["tool"] == {"name": "szl-gov", "version": "0.1.0"}


def test_statement_omits_volatile():
    rep = P.run_report([["governed_action", _demo_action()],
                        ["statement_shape", {"source_revision": "abc123"}]])
    result = rep["results"][1]
    assert "timestamp" not in result
    assert "run_id" not in result


def test_statement_subject_digest_idiom():
    rep = P.run_report([["governed_action", _demo_action()],
                        ["statement_shape", {"source_revision": "abc123"}]])
    action, statement = rep["results"][0], rep["results"][1]
    # Kernel idiom: default-separator sorted JSON of the predicate (not canonical-tight).
    expected = hashlib.sha256(json.dumps(action, sort_keys=True).encode()).hexdigest()
    assert statement["subject_sha256"] == expected


def test_statement_deterministic_with_key():
    ops = [["governed_action", _demo_action()], ["statement_shape", {"source_revision": "abc123"}]]
    pem = P.run_report(ops)["key"]["private_pem"]
    assert P.canonical(P.run_report(ops, pem)) == P.canonical(P.run_report(ops, pem))


# ---------------------------------------------------------------- claim_check


def test_claim_check_idempotent():
    rep = P.run_report(_demo_ops())
    claim = rep["results"][4]
    assert claim["truth_state"] == rep["results"][0]["truth_state"]
    assert claim["completeness"] == "COMPLETE"
    assert claim["demoted_now"] is False


# ---------------------------------------------------------------- run determinism / stats / key


def test_run_determinism_same_key():
    ops = _demo_ops()
    pem = P.run_report(ops)["key"]["private_pem"]
    assert P.canonical(P.run_report(ops, pem)) == P.canonical(P.run_report(ops, pem))


def test_run_report_carries_no_wall_clock():
    rep = P.run_report(_demo_ops())
    flat = P.canonical(rep).decode("utf-8")
    assert "timestamp" not in flat
    assert "run_id" not in flat


def test_empty_run_measured_zero():
    rep = P.run_report([])
    assert rep["state"] == "MEASURED"
    assert rep["results"] == []
    assert rep["stats"] == {"ops": 0, "results": 0, "envelopes": 0, "verified": 0, "invalid": 0}


def test_stats_counts():
    rep = P.run_report(_demo_ops())
    assert rep["stats"] == {"ops": 5, "results": 5, "envelopes": 1, "verified": 1, "invalid": 0}


def test_fresh_key_same_payload_different_sig():
    ops = [["governed_action", _demo_action()], ["sign_predicate", {}]]
    one, two = P.run_report(ops), P.run_report(ops)
    assert one["results"][1]["payload_sha256"] == two["results"][1]["payload_sha256"]
    assert one["results"][1]["sig"] != two["results"][1]["sig"]
    assert one["key"]["keyid"] != two["key"]["keyid"]


def test_key_recorded_with_disclosure():
    rep = P.run_report([["governed_action", _demo_action()]])
    assert "TEST_ONLY_EPHEMERAL_ED25519" in rep["key"]["disclosure"]
    assert rep["key"]["private_pem"].startswith("-----BEGIN")
    assert rep["key"]["public_pem"].startswith("-----BEGIN")


# ---------------------------------------------------------------- records


def test_make_record_shape():
    record = P.make_record("runs/x/run.json", _demo_ops())
    assert record["relpath"] == "runs/x/run.json"
    assert record["ops"] == _demo_ops()
    assert record["recorded_report"]["schema"] == P.RUN_SCHEMA


def test_record_id_deterministic():
    record = P.make_record("runs/x/run.json", _demo_ops())
    assert P.record_id(record) == P.record_id(record)


def test_replay_parity_clean():
    record = P.make_record("runs/x/run.json", _demo_ops())
    replay = P.replay_record(record)
    assert P.canonical(replay) == P.canonical(record["recorded_report"])


def test_replay_parity_fails_on_tampered_report():
    record = P.make_record("runs/x/run.json", _demo_ops())
    record["recorded_report"]["stats"]["ops"] = 99
    replay = P.replay_record(record)
    assert P.canonical(replay) != P.canonical(record["recorded_report"])


def test_replay_missing_key_refused():
    record = P.make_record("runs/x/run.json", _demo_ops())
    del record["recorded_report"]["key"]
    with _raises(P.ChainError) as caught:
        P.replay_record(record)
    assert "REPLAY:KEY_MISSING" in str(caught)


# ---------------------------------------------------------------- chain


def test_build_chain_links_genesis_first():
    chain = P.build_chain([P.make_record("runs/x/run.json", _demo_ops())], {})
    assert chain["records"][0]["input_hash"] == P.GENESIS
    assert chain["records"][0]["self_hash"] == P.record_id(chain["records"][0])


def test_verify_clean_chain_verified():
    chain = P.build_chain([P.make_record("runs/a/run.json", _demo_ops()),
                           P.make_record("runs/b/run.json", [["governed_action", _demo_action()]])], {})
    verdict = P.verify_receipts(chain)
    assert verdict["decision"] == "VERIFIED"
    assert verdict["verified_count"] == 2
    assert verdict["reasons"] == []


def test_self_hash_tamper_rejected():
    chain = P.build_chain([P.make_record("runs/x/run.json", _demo_ops())], {})
    chain["records"][0]["self_hash"] = "f" * 64
    verdict = P.verify_receipts(chain)
    assert verdict["decision"] == "REJECTED"
    assert any("SELF_HASH_MISMATCH" in r for r in verdict["reasons"])


def test_input_hash_tamper_rejected():
    chain = P.build_chain([P.make_record("runs/a/run.json", _demo_ops()),
                           P.make_record("runs/b/run.json", [["governed_action", _demo_action()]])], {})
    chain["records"][1]["input_hash"] = "e" * 64
    verdict = P.verify_receipts(chain)
    assert verdict["decision"] == "REJECTED"
    assert any("INPUT_HASH_MISMATCH" in r for r in verdict["reasons"])


def test_input_orphan_rejected():
    chain = P.build_chain([P.make_record("runs/x/run.json", _demo_ops())], {})
    chain["records"][0]["input_hash"] = None
    verdict = P.verify_receipts(chain)
    assert any("INPUT_ORPHAN" in r for r in verdict["reasons"])


def test_duplicate_relpath_rejected():
    records = [P.make_record("runs/x/run.json", _demo_ops()),
               P.make_record("runs/x/run.json", [["governed_action", _demo_action()]])]
    with _raises(P.ChainError) as caught:
        P.build_chain(records, {})
    assert "DUPLICATE_RELPATH" in str(caught)


def test_signature_material_rejected():
    record = P.make_record("runs/x/run.json", _demo_ops())
    record["signature"] = "KMS_SIGNED_BY_SOMEONE"
    chain = P.build_chain([record], {})
    verdict = P.verify_receipts(chain)
    assert verdict["decision"] == "REJECTED"
    assert any("SIGNATURE_NOT_UNSIGNED_HONEST" in r for r in verdict["reasons"])


def test_chain_kind_mismatch_rejected():
    chain = P.build_chain([P.make_record("runs/x/run.json", _demo_ops())], {})
    chain["chain_kind"] = "somebody/elses-chain/v1"
    verdict = P.verify_receipts(chain)
    assert any("CHAIN_KIND_MISMATCH" in r for r in verdict["reasons"])


def test_genesis_mismatch_rejected():
    chain = P.build_chain([P.make_record("runs/x/run.json", _demo_ops())], {})
    chain["genesis"] = "1" * 64
    verdict = P.verify_receipts(chain)
    assert any("GENESIS_MISMATCH" in r for r in verdict["reasons"])


def test_parity_fail_with_matching_hashes_rejected():
    chain = P.build_chain([P.make_record("runs/x/run.json", _demo_ops())], {})
    chain["records"][0]["recorded_report"]["stats"]["ops"] = 99  # tamper + recompute the hash to match
    chain["records"][0]["self_hash"] = P.record_id(chain["records"][0])
    verdict = P.verify_receipts(chain)
    assert verdict["decision"] == "REJECTED"
    assert any("PARITY_FAIL" in r for r in verdict["reasons"])


def test_verify_replay_key_corrupt_rejected():
    chain = P.build_chain([P.make_record("runs/x/run.json", _demo_ops())], {})
    chain["records"][0]["recorded_report"]["key"]["private_pem"] = "-----BEGIN GARBAGE"
    chain["records"][0]["self_hash"] = P.record_id(chain["records"][0])
    verdict = P.verify_receipts(chain)
    assert verdict["decision"] == "REJECTED"
    assert any("REPLAY_FAILED" in r for r in verdict["reasons"])


# ---------------------------------------------------------------- synth fixtures


def test_synth_fixture_set_all():
    records, notes = P.synth({flag: True for flag in P.SYNTH_SPEC_FLAGS})
    assert len(records) == 6  # clean + refused + empty + mismatch + multi(2)
    assert len(notes) == 5


def test_synth_nothing_selected():
    records, notes = P.synth({})
    assert records == [] and notes == []


def test_synth_spec_unknown_refused():
    with _raises(P.ChainError) as caught:
        P.synth({"clean_run": True, "bogus_flag": True})
    assert "SYNTH:SPEC_UNKNOWN" in str(caught)


def test_synth_spec_not_bool_refused():
    with _raises(P.ChainError) as caught:
        P.synth({"clean_run": 1})
    assert "SYNTH:SPEC_MALFORMED" in str(caught)


def test_synth_records_verify():
    spec = {flag: True for flag in P.SYNTH_SPEC_FLAGS}
    records, _ = P.synth(spec)
    verdict = P.verify_receipts(P.build_chain(records, spec))
    assert verdict["decision"] == "VERIFIED"


def test_synth_refused_fixture_honest_refusal():
    records, _ = P.synth({"refused_run": True})
    assert records[0]["recorded_report"]["state"] == "RUN_REFUSED"


def test_synth_mismatch_fixture_honest_invalid():
    records, _ = P.synth({"mismatch_run": True})
    rep = records[0]["recorded_report"]
    assert rep["state"] == "MEASURED"
    assert rep["results"][2]["verified"] is False


def test_synth_clean_run_verified_envelope():
    records, _ = P.synth({"clean_run": True})
    rep = records[0]["recorded_report"]
    assert rep["state"] == "MEASURED"
    assert rep["results"][2]["verified"] is True


def test_build_synth_rundir_writes_files():
    with tempfile.TemporaryDirectory() as tmp:
        spec = {"clean_run": True, "multi_run": True}
        written, _notes = P.build_synth_rundir(tmp, spec)
        assert len(written) == 3
        for path in written:
            loaded = P.strict_loads(Path(path).read_text(encoding="utf-8"))
            assert "relpath" in loaded


# ---------------------------------------------------------------- probes


def test_probe_engines_all_ok():
    result = P.probe_engines()
    assert result["n_total"] == 10
    assert result["all_ok"] is True
    assert [p["ok"] for p in result["probes"]] == [True] * 10


def test_probe_machine_honest_unavailable():
    machine = P.probe_machine()
    assert machine["cpu"] == "UNAVAILABLE" or (isinstance(machine["cpu"], int) and machine["cpu"] > 0)
    assert machine["ram"] == "UNAVAILABLE"


# ---------------------------------------------------------------- kernel contract (disclosed: subject digest uses the kernel's own separators)


def test_kernel_media_type_constant():
    import receipt as R  # repo convention: tests path-insert tools/ via portability
    assert R.MEDIA_TYPE == "application/vnd.in-toto+json"


# ---------------------------------------------------------------- standalone runner


def _standalone_main():
    import traceback

    fns = [(name, fn) for name, fn in sorted(globals().items())
           if name.startswith("test_") and callable(fn)]
    passed = failed = 0
    for name, fn in fns:
        try:
            fn()
            passed += 1
            print("PASS", name)
        except Exception:  # noqa: BLE001 - standalone mode reports, never hides
            failed += 1
            last = traceback.format_exc(limit=3).strip().splitlines()[-1]
            print("FAIL", name + ":", last)
    print("PORTABILITY_DONE passed=%d failed=%d total=%d" % (passed, failed, len(fns)))
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(_standalone_main())
