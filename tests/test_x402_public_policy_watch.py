"""Network-free contracts for public x402 surface observation."""
from __future__ import annotations

import base64
import pytest
import json
import sys
from datetime import timedelta
from email.message import Message
from pathlib import Path
from urllib.parse import urlsplit

# Match the repository's standalone pytest invocation on Linux runners.
TOOLS = Path(__file__).resolve().parents[1] / "tools"
sys.path.insert(0, str(TOOLS))
import x402_challenge_receipt as witness  # noqa: E402
import x402_public_policy_watch as watch  # noqa: E402
import pricing_catalog as pricing  # noqa: E402

# Historical GET challenges stay pinned to the corresponding four-rule snapshot.
HISTORICAL = pricing.ROOT / "pricing/snapshots/catalog-2026-11-13.yaml"
CATALOG = pricing.build_manifest(pricing.load_catalog(HISTORICAL), pricing.catalog_digest(HISTORICAL))


@pytest.fixture(autouse=True)
def historical_policy(monkeypatch, request):
    if request.node.name.startswith("test_current_"):
        return
    monkeypatch.setattr(watch, "TARGETS", (
        ("product", "https://a-11-oy.com/", "free"),
        ("proof", "https://a11oy.net/", "free"),
        ("inference", "https://inference.a-11-oy.com/v1/completions", "paid"),
        ("chat", "https://a-11-oy.com/v1/chat/", "paid"),
    ))


CATALOG_BYTES = json.dumps(CATALOG, sort_keys=True).encode()
OBSERVED_AT = (witness._timestamp(CATALOG["as_of"]) + timedelta(days=1)).isoformat()


class Response:
    def __init__(self, url, status, headers=None, observed_url=None):
        self.url = url
        self.status = status
        self.headers = headers or {}
        self.observed_url = observed_url or url
        self.closed = False

    def geturl(self):
        return self.observed_url

    def close(self):
        self.closed = True


def challenge(url):
    rule = witness._match_catalog_rule(CATALOG, urlsplit(url), "GET")
    payment = CATALOG["payment"]
    value = {
        "x402Version": 2, "resource": {"url": url},
        "accepts": [{
            "scheme": rule["scheme"], "network": payment["network"],
            "asset": payment["asset"], "payTo": payment["pay_to"],
            "amount": rule["amount_atomic"], "extra": {},
            "maxTimeoutSeconds": payment["max_timeout_seconds"],
        }],
    }
    return base64.b64encode(json.dumps(value).encode()).decode()


def scenarios(changes=None):
    expected = {
        url: Response(url, 200) if scope == "free"
        else Response(url, 402, {"PAYMENT-REQUIRED": challenge(url)})
        for _, url, scope in watch.TARGETS
    }
    expected.update(changes or {})
    return expected


class OfflineTransport:
    def __init__(self, cases):
        self.cases = cases
        self.request_log = []

    def open(self, request, *, timeout):
        assert request.get_method() == "GET"
        assert request.data is None
        assert timeout <= 12
        assert request.full_url in self.cases
        assert "authorization" not in {x.lower() for x in request.headers}
        assert "cookie" not in {x.lower() for x in request.headers}
        assert "payment-signature" not in {x.lower() for x in request.headers}
        self.request_log.append(request.full_url)
        result = self.cases[request.full_url]
        if isinstance(result, Exception):
            raise result
        return result


def run(overrides=None, catalog=CATALOG_BYTES):
    transport = OfflineTransport(scenarios(overrides))
    report = watch.snapshot(opener=transport, catalog_bytes=catalog,
                            observed_at=OBSERVED_AT,
                            source_revision="a" * 40)
    return report, transport


def test_exact_four_surface_positive_has_no_revenue_or_payment_authority():
    report, transport = run()
    assert report["status"] == "POLICY_CHALLENGES_OBSERVED"
    assert len(report["requests"]) == len(watch.TARGETS) == 4
    assert all(item["state"] == "PASS" for item in report["requests"])
    assert report["authorization"] == "UNVERIFIED"
    assert report["settlement"] == "UNVERIFIED"
    assert report["revenue"] == "NO_CLAIM"
    assert report["wallet_used"] is False
    assert transport.request_log == [url for _, url, _ in watch.TARGETS]
    assert "PAYMENT-REQUIRED" not in json.dumps(report)


def test_a_public_proof_paywall_is_not_accepted():
    url = watch.TARGETS[1][1]
    result, _ = run({url: Response(url, 402, {"PAYMENT-REQUIRED": challenge(watch.TARGETS[2][1])})})
    assert result["status"] == "FAIL_CLOSED"
    assert result["requests"][1]["reason"] == "FREE_ROUTE_UNAVAILABLE_OR_PAYWALLED"


def test_paid_route_silent_200_is_a_failure_not_revenue():
    url = watch.TARGETS[2][1]
    result, _ = run({url: Response(url, 200)})
    assert result["status"] == "FAIL_CLOSED"
    assert result["requests"][2]["reason"] == "PAID_CHALLENGE_UNAVAILABLE"


def test_paid_price_mismatch_is_blocked():
    url = watch.TARGETS[2][1]
    encoded = challenge(url)
    blob = json.loads(base64.b64decode(encoded))
    blob["accepts"][0]["amount"] = str(int(blob["accepts"][0]["amount"]) + 1)
    wrong = base64.b64encode(json.dumps(blob).encode()).decode()
    result, _ = run({url: Response(url, 402, {"PAYMENT-REQUIRED": wrong})})
    assert result["status"] == "FAIL_CLOSED"
    assert result["requests"][2]["reason"] == "PRICE_DRIFT"


def test_invalid_base64_is_sanitized():
    url = watch.TARGETS[2][1]
    result, _ = run({url: Response(url, 402, {"PAYMENT-REQUIRED": "SECRET_CANARY!"})})
    assert result["status"] == "FAIL_CLOSED"
    assert result["requests"][2]["reason"] == "HEADER_ENCODING"
    assert "SECRET_CANARY" not in json.dumps(result)


def test_no_redirect_or_credential_influence():
    url = watch.TARGETS[3][1]
    result, _ = run({url: Response(url, 302, {"Location": "https://evil.invalid/path"},
                                   observed_url="https://evil.invalid/path")})
    assert result["status"] == "FAIL_CLOSED"
    assert result["requests"][3]["reason"] == "REDIRECT_OR_TARGET_DRIFT"
    assert "evil.invalid" not in json.dumps(result)


def test_transport_failure_cannot_be_green():
    url = watch.TARGETS[2][1]
    result, _ = run({url: OSError("DO_NOT_LOG_SECRET")})
    assert result["requests"][2]["reason"] == "TRANSPORT_UNAVAILABLE"
    assert "DO_NOT_LOG_SECRET" not in json.dumps(result)


def test_stale_catalog_fails_closed_without_paid_claim():
    old = dict(CATALOG)
    old["as_of"] = "2025-01-01T00:00:00Z"
    result, _ = run(catalog=json.dumps(old).encode())
    assert result["status"] == "FAIL_CLOSED"
    assert all(row["state"] == "BLOCKED" for row in result["requests"] if row["expected"] == "paid")
    assert result["settlement"] == "UNVERIFIED"


def test_edge_challenge_does_not_count_as_free_public():
    url = watch.TARGETS[0][1]
    result, _ = run({url: Response(url, 200, {"cf-mitigated": "challenge"})})
    assert result["status"] == "FAIL_CLOSED"
    assert result["requests"][0]["reason"] == "EDGE_CHALLENGE_UNAVAILABLE"


def test_no_host_or_url_inputs_and_fixed_targets():
    assert set(watch.TARGETS) == {
        ("product", "https://a-11-oy.com/", "free"),
        ("proof", "https://a11oy.net/", "free"),
        ("inference", "https://inference.a-11-oy.com/v1/completions", "paid"),
        ("chat", "https://a-11-oy.com/v1/chat/", "paid"),
    }


def test_cli_reports_distinct_route_failures_and_preserves_exit_code(tmp_path, monkeypatch, capsys):
    stale = {**CATALOG, "as_of": "2000-01-01T00:00:00Z"}
    catalog = tmp_path / "catalog.json"
    catalog.write_text(json.dumps(stale), encoding="utf-8")
    chat = watch.TARGETS[3][1]
    cases = scenarios({chat: Response(chat, 404, {"PAYMENT-REQUIRED": "PRIVATE_HEADER_CANARY"})})
    transport = OfflineTransport(cases)
    monkeypatch.setattr(watch.urllib.request, "build_opener", lambda *args: transport)
    output = tmp_path / "receipt.json"

    assert watch.main(["--catalog", str(catalog), "--output", str(output)]) == 2
    report = json.loads(output.read_text(encoding="utf-8"))
    lines = capsys.readouterr().out.splitlines()
    routes = [json.loads(line.removeprefix("route ")) for line in lines if line.startswith("route ")]
    assert routes == [{key: row[key] for key in ("surface", "http_status", "state", "reason")}
                      for row in report["requests"]]
    assert [(row["http_status"], row["reason"]) for row in routes[2:]] == [
        (402, "CATALOG_STALE_OR_FUTURE"), (404, "PAID_CHALLENGE_UNAVAILABLE"),
    ]
    assert "FAIL_CLOSED: 2/4" in lines[-1]
    assert "PRIVATE_HEADER_CANARY" not in "\n".join(lines)


@pytest.mark.parametrize("status,header,passed", [
    (405, {}, True), (200, {}, False), (404, {}, False), (402, {}, False),
    (405, {"PAYMENT-REQUIRED": "conflicting"}, False), (503, {}, False),
])
def test_current_post_only_get_policy(status, header, passed):
    active = (pricing.GENERATED / "x402-pricing.json").read_bytes()
    now = witness._timestamp(json.loads(active)["as_of"]) + timedelta(hours=1)
    assert len(watch.TARGETS) == 5
    transport = OfflineTransport({
        url: Response(url, 200) if scope == "free" else Response(url, status, header)
        for _, url, scope in watch.TARGETS
    })
    result = watch.snapshot(opener=transport, catalog_bytes=active, observed_at=now.isoformat(),
                            source_revision="a" * 40)
    assert result["scope"] == "GET_ONLY_NO_POST_EVIDENCE"
    assert result["status"] == ("GET_POLICY_OBSERVED" if passed else "FAIL_CLOSED")
    assert result["revenue"] == "NO_CLAIM"


def current_snapshot(*, exact, change=None, header=None):
    active = json.loads((pricing.GENERATED / "x402-pricing.json").read_bytes())
    rule, = active["paid_surfaces"]
    for key in ("path_prefixes", "path_exact", "query_empty"):
        rule.pop(key, None)
    if exact:
        rule.update(path_exact="/v1/chat/completions", query_empty=True)
    else:
        rule["path_prefixes"] = ["/v1/completions", "/v1/responses", "/v1/chat/completions"]
    rule.update(change or {})
    transport = OfflineTransport({
        url: Response(url, 200) if scope == "free" else Response(url, 405, header if name == "responses" else {})
        for name, url, scope in watch.TARGETS
    })
    return watch.snapshot(opener=transport, catalog_bytes=json.dumps(active).encode(),
                          observed_at=active["as_of"], source_revision="a" * 40)


def test_current_only_exact_chat_is_post_priced_while_all_gets_stay_unpaid():
    report = current_snapshot(exact=True)
    assert report["status"] == "GET_POLICY_OBSERVED"
    assert [(row["surface"], row["expected"], row["http_status"]) for row in report["requests"][2:]] == [
        ("inference", "excluded", 405), ("chat", "post_only", 405), ("responses", "excluded", 405),
    ]
    assert report["scope"] == "GET_ONLY_NO_POST_EVIDENCE"
    previous = current_snapshot(exact=False)
    assert previous["status"] == "GET_POLICY_OBSERVED"
    assert all(row["expected"] == "post_only" for row in previous["requests"][2:])


@pytest.mark.parametrize("change", [
    {"query_empty": False}, {"id": "different"}, {"path_exact": "/v1/responses"},
    {"path_prefixes": ["/v1/"]}, {"methods": ["POST", "GET"]},
])
def test_current_get_cannot_certify_a_malformed_chat_contract(change):
    report = current_snapshot(exact=True, change=change)
    assert report["status"] == "FAIL_CLOSED"
    assert all(row["state"] == "BLOCKED" for row in report["requests"][2:])


@pytest.mark.parametrize("value", ["", "PRIVATE_HEADER_CANARY"])
def test_current_get_denial_rejects_any_challenge_on_excluded_route(value):
    report = current_snapshot(exact=True, header={"PAYMENT-REQUIRED": value})
    assert report["status"] == "FAIL_CLOSED"
    assert "PRIVATE_HEADER_CANARY" not in json.dumps(report)


def test_free_page_with_empty_payment_field_is_not_verified():
    url = watch.TARGETS[0][1]
    result, _ = run({url: Response(url, 200, {"payment-required": ""})})
    assert result["status"] == "FAIL_CLOSED"
    assert result["requests"][0]["reason"] == "CHALLENGE_HEADER_INVALID"


def test_get_duplicate_payment_header_cannot_match():
    url = watch.TARGETS[2][1]
    headers = Message()
    headers["Payment-Required"] = challenge(url)
    headers["payment-required"] = "PRIVATE_HEADER_CANARY"
    result, _ = run({url: Response(url, 402, headers)})
    assert result["status"] == "FAIL_CLOSED"
    assert result["requests"][2]["reason"] == "CHALLENGE_HEADER_INVALID"
    assert "PRIVATE_HEADER_CANARY" not in json.dumps(result)
