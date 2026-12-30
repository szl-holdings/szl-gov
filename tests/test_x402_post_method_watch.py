"""Offline regression tests for the opt-in unsigned POST challenge witness."""
from __future__ import annotations

import base64
import copy
import json
import sys
from datetime import timedelta
from email.message import Message
from pathlib import Path

import pytest

TOOLS = Path(__file__).resolve().parents[1] / "tools"
sys.path.insert(0, str(TOOLS))
import x402_post_method_watch as watch  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
CATALOG = json.loads((ROOT / "pricing/generated/x402-pricing.json").read_text(encoding="utf-8"))
OBSERVED = (watch.witness._timestamp(CATALOG["as_of"]) + timedelta(days=1)).isoformat()


def reference_catalog(*, exact):
    catalog = copy.deepcopy(CATALOG)
    rule, = catalog["paid_surfaces"]
    for key in ("path_prefixes", "path_exact", "query_empty"):
        rule.pop(key, None)
    if exact:
        rule.update(path_exact="/v1/chat/completions", query_empty=True)
    else:
        rule["path_prefixes"] = ["/v1/completions", "/v1/responses", "/v1/chat/completions"]
    return catalog


EXACT = reference_catalog(exact=True)
LEGACY = reference_catalog(exact=False)


class Response:
    def __init__(self, url, status, headers=None, observed_url=None):
        self.url = url
        self.status = status
        self.headers = headers or {}
        self.observed_url = observed_url or url
        self.closed = False

    def geturl(self):
        return self.observed_url

    def read(self, *args, **kwargs):
        raise AssertionError("Production response bodies must never be consumed")

    def close(self):
        self.closed = True


def encoded_challenge(url, *, amount_delta=0, version=2):
    rule, = CATALOG["paid_surfaces"]
    payment = CATALOG["payment"]
    value = {
        "x402Version": version, "resource": {"url": url},
        "accepts": [{
            "scheme": rule["scheme"], "network": payment["network"],
            "asset": payment["asset"], "payTo": payment["pay_to"],
            "amount": str(int(rule["amount_atomic"]) + amount_delta),
            "maxTimeoutSeconds": payment["max_timeout_seconds"],
            "extra": {},
        }],
    }
    return base64.b64encode(json.dumps(value).encode()).decode()


class OfflineTransport:
    def __init__(self, cases):
        self.cases = cases
        self.requests = []

    def open(self, request, *, timeout):
        assert timeout <= 12
        assert request.get_method() == "POST"
        assert request.data == watch.INVALID_BODY
        assert b"model" not in request.data and b"prompt" not in request.data
        assert request.full_url in [url for _, url in watch.TARGETS]
        assert not {
            "authorization", "cookie", "payment-signature", "x-payment",
            "payment-context", "x-payment-verified",
        }.intersection({key.lower() for key in request.headers})
        self.requests.append(request.full_url)
        return self.cases[request.full_url]


def snapshot(changes=None, catalog=EXACT, when=OBSERVED):
    cases = {
        url: Response(url, 402, {"PAYMENT-REQUIRED": encoded_challenge(url)})
        if name == "chat" or catalog is LEGACY else Response(url, 404)
        for name, url in watch.TARGETS
    }
    cases.update(changes or {})
    transport = OfflineTransport(cases)
    report = watch.snapshot(
        opener=transport,
        catalog_bytes=json.dumps(catalog).encode(),
        observed_at=when,
        source_revision="a" * 40,
    )
    return report, transport


def test_historical_prefix_rule_keeps_three_post_challenges():
    result, transport = snapshot(catalog=LEGACY)
    assert result["status"] == "POST_CHALLENGES_OBSERVED"
    assert result["catalog_reference_method"] == "POST"
    assert len(result["requests"]) == len(transport.requests) == 3
    assert all(r["state"] == "PASS" and r["http_status"] == 402 for r in result["requests"])
    assert result["settlement"] == result["authorization"] == "UNVERIFIED"
    assert result["origin_fulfillment"] == "UNVERIFIED"
    assert result["revenue"] == "NO_CLAIM" and result["wallet_used"] is False
    assert "PAYMENT-REQUIRED" not in json.dumps(result)


def test_exact_post_policy_proves_one_challenge_and_two_denials_only():
    result, transport = snapshot()
    assert transport.requests == [url for _, url in watch.TARGETS]
    assert result["status"] == "POST_CHALLENGES_OBSERVED"
    assert [(row["http_status"], row["reason"]) for row in result["requests"]] == [
        (402, "CHALLENGE_CATALOG_MATCH"),
        (404, "NO_POST_ROUTE_OR_CHALLENGE"),
        (404, "NO_POST_ROUTE_OR_CHALLENGE"),
    ]
    assert result["settlement"] == result["authorization"] == result["origin_fulfillment"] == "UNVERIFIED"
    assert result["revenue"] == "NO_CLAIM" and result["wallet_used"] is False


@pytest.mark.parametrize("index", [1, 2])
@pytest.mark.parametrize("status", [200, 302, 400, 402, 403, 405, 422, 503])
def test_excluded_posts_require_a_plain_404(index, status):
    url = watch.TARGETS[index][1]
    headers = {"PAYMENT-REQUIRED": encoded_challenge(url)} if status == 402 else {}
    report, _ = snapshot({url: Response(url, status, headers)})
    assert report["status"] == "FAIL_CLOSED"
    assert report["requests"][index]["state"] == "BLOCKED"


@pytest.mark.parametrize("key,header", [("PAYMENT-REQUIRED", ""), ("payment-required", "PRIVATE_HEADER_CANARY")])
def test_excluded_post_rejects_even_a_404_with_payment_header(key, header):
    url = watch.TARGETS[1][1]
    report, _ = snapshot({url: Response(url, 404, {key: header})})
    assert report["status"] == "FAIL_CLOSED"
    assert "PRIVATE_HEADER_CANARY" not in json.dumps(report)


@pytest.mark.parametrize("value", ["pay:missing", " PAY:PRIVATE_MARKER ", "other, pay:fallback"])
def test_worker_challenge_is_not_provider_evidence_even_with_the_expected_price(value):
    url = watch.TARGETS[0][1]
    report, _ = snapshot({url: Response(url, 402, {
        "PAYMENT-REQUIRED": encoded_challenge(url), "x-szl-guard": value,
    })})
    assert report["status"] == "FAIL_CLOSED"
    assert report["requests"][0]["reason"] == "WORKER_PAYMENT_CHALLENGE"
    assert "PRIVATE_MARKER" not in json.dumps(report)


def test_incomplete_policy_cannot_make_every_route_excluded():
    broken = copy.deepcopy(EXACT)
    broken["paid_surfaces"][0]["path_exact"] = "/v1/other"
    report, _ = snapshot(catalog=broken)
    assert report["status"] == "FAIL_CLOSED"
    assert all(row["state"] == "BLOCKED" for row in report["requests"])


def test_wrong_amount_refuses_post_even_when_status_is_402():
    url = watch.TARGETS[0][1]
    result, _ = snapshot({url: Response(url, 402, {
        "PAYMENT-REQUIRED": encoded_challenge(url, amount_delta=1)
    })})
    assert result["status"] == "FAIL_CLOSED"
    assert result["requests"][0]["reason"] == "PRICE_DRIFT"


def test_unpaid_post_reaching_origin_does_not_count_as_paid():
    url = watch.TARGETS[0][1]
    result, _ = snapshot({url: Response(url, 422)})
    assert result["status"] == "FAIL_CLOSED"
    assert result["requests"][0]["reason"] == "POST_PAYMENT_CHALLENGE_UNAVAILABLE"


def test_bad_base64_never_echoes_private_bytes():
    url = watch.TARGETS[0][1]
    result, _ = snapshot({url: Response(url, 402, {"PAYMENT-REQUIRED": "PRIVATE_TOKEN!"})})
    assert result["status"] == "FAIL_CLOSED"
    assert result["requests"][0]["reason"] == "CHALLENGE_INVALID"
    assert "PRIVATE_TOKEN" not in json.dumps(result)


def test_v1_header_refuses_without_exposing_payload():
    url = watch.TARGETS[0][1]
    result, _ = snapshot({url: Response(url, 402, {
        "PAYMENT-REQUIRED": encoded_challenge(url, version=1)
    })})
    assert result["status"] == "FAIL_CLOSED"
    assert result["requests"][0]["reason"] == "VERSION_DRIFT"


def test_redirect_is_never_followed():
    url = watch.TARGETS[1][1]
    result, _ = snapshot({url: Response(url, 302, observed_url="https://untrusted.invalid/")})
    assert result["status"] == "FAIL_CLOSED"
    assert result["requests"][1]["reason"] == "REDIRECT_OR_TARGET_DRIFT"
    assert "untrusted.invalid" not in json.dumps(result)


def test_catalog_expiration_fails_closed():
    too_old = (watch.witness._timestamp(CATALOG["as_of"]) + timedelta(days=8)).isoformat()
    result, _ = snapshot(when=too_old)
    assert result["status"] == "FAIL_CLOSED"
    assert all(row["reason"] == "CATALOG_STALE_OR_FUTURE" for row in result["requests"])


def test_cli_is_inert_without_explicit_execute(tmp_path, capsys):
    assert watch.main(["--output", str(tmp_path / "not-written.json")]) == 2
    assert not (tmp_path / "not-written.json").exists()
    assert "EXPLICIT_EXECUTE_REQUIRED" in capsys.readouterr().err


def test_exact_fixed_urls_and_no_generic_or_wallet_routes():
    assert watch.TARGETS == (
        ("chat", "https://inference.a-11-oy.com/v1/chat/completions"),
        ("inference", "https://inference.a-11-oy.com/v1/completions"),
        ("responses", "https://inference.a-11-oy.com/v1/responses"),
    )


def test_payment_header_absent():
    assert watch.witness._payment_header({}, 100) is None
    assert watch.witness._payment_header(Message(), 100) is None


def test_payment_header_single_valid():
    headers = {"PAYMENT-REQUIRED": "abc"}
    assert watch.witness._payment_header(headers, 100) == "abc"
    msg = Message()
    msg["PAYMENT-REQUIRED"] = "abc"
    assert watch.witness._payment_header(msg, 100) == "abc"


def test_payment_header_duplicate_mixed_case():
    headers = {"PAYMENT-REQUIRED": "abc", "payment-required": "abc"}
    with pytest.raises(watch.witness.InvalidEvidence) as exc:
        watch.witness._payment_header(headers, 100)
    assert exc.value.code == "CHALLENGE_HEADER_INVALID"


def test_payment_header_comma_joined():
    headers = {"PAYMENT-REQUIRED": "a,b"}
    with pytest.raises(watch.witness.InvalidEvidence) as exc:
        watch.witness._payment_header(headers, 100)
    assert exc.value.code == "CHALLENGE_HEADER_INVALID"


def test_payment_header_whitespace_only():
    headers = {"PAYMENT-REQUIRED": "   "}
    with pytest.raises(watch.witness.InvalidEvidence) as exc:
        watch.witness._payment_header(headers, 100)
    assert exc.value.code == "CHALLENGE_HEADER_INVALID"


def test_payment_header_line_break():
    msg = Message()
    msg["PAYMENT-REQUIRED"] = "a\nb"
    with pytest.raises(watch.witness.InvalidEvidence) as exc:
        watch.witness._payment_header(msg, 100)
    assert exc.value.code == "CHALLENGE_HEADER_INVALID"


def test_payment_header_exceeds_limit():
    headers = {"PAYMENT-REQUIRED": "a" * 101}
    with pytest.raises(watch.witness.InvalidEvidence) as exc:
        watch.witness._payment_header(headers, 100)
    assert exc.value.code == "CHALLENGE_HEADER_INVALID"


def test_valid_timeout_bad_input():
    assert watch.witness._valid_timeout("1", {"max_timeout_seconds": 100}) is False
    assert watch.witness._valid_timeout(True, {"max_timeout_seconds": 100}) is False
    assert watch.witness._valid_timeout(0, {"max_timeout_seconds": 100}) is False
    assert watch.witness._valid_timeout(101, {"max_timeout_seconds": 100}) is False
    assert watch.witness._valid_timeout(1, {}) is False
    assert watch.witness._valid_timeout(1, {"max_timeout_seconds": True}) is False
    assert watch.witness._valid_timeout(1, {"max_timeout_seconds": 0}) is False
    assert watch.witness._valid_timeout(1, {"max_timeout_seconds": 86401}) is False


def test_valid_timeout_boundary():
    assert watch.witness._valid_timeout(1, {"max_timeout_seconds": 1}) is True
    assert watch.witness._valid_timeout(86400, {"max_timeout_seconds": 86400}) is True
    assert watch.witness._valid_timeout(50, {"max_timeout_seconds": 100}) is True


@pytest.mark.parametrize("other", [None, "PRIVATE_HEADER_CANARY"])
def test_duplicate_post_challenge_never_passes_or_echoes(other):
    url = watch.TARGETS[0][1]
    headers = Message()
    headers["Payment-Required"] = encoded_challenge(url)
    headers["PAYMENT-REQUIRED"] = other or headers["Payment-Required"]
    response = Response(url, 402, headers)
    report, _ = snapshot({url: response})
    assert response.closed and report["status"] == "FAIL_CLOSED"
    assert report["requests"][0]["reason"] == "CHALLENGE_HEADER_INVALID"
    assert "PRIVATE_HEADER_CANARY" not in json.dumps(report)


@pytest.mark.parametrize("timeout", [3601, True, "3600", 86400])
def test_chat_rejects_offers_outside_catalog_timeout(timeout):
    url = watch.TARGETS[0][1]
    data = json.loads(base64.b64decode(encoded_challenge(url)))
    data["accepts"][0]["maxTimeoutSeconds"] = timeout
    header = base64.b64encode(json.dumps(data).encode()).decode()
    report, _ = snapshot({url: Response(url, 402, {"Payment-Required": header})})
    assert report["status"] == "FAIL_CLOSED"
    assert report["requests"][0]["reason"] == "TIMEOUT_INVALID"


def test_null_value_does_not_mean_no_field():
    with pytest.raises(watch.witness.InvalidEvidence):
        watch.witness._payment_header({"Payment-Required": None, "PAYMENT-REQUIRED": "x"}, 100)
